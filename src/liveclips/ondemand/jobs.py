"""Fila do sob demanda: um vídeo por vez, em etapas que sobrevivem a um reinício."""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol

import numpy as np

from ..ai.evaluator import AIBadAnswer, AIUnavailable
from ..ai.streamers import streamer_block
from ..control.runtime import RuntimeSettings
from ..core.models import CUTTING_REASON, Candidate, State
from ..core.timeutil import parse_iso, utcnow
from ..processing.ffmpeg import probe_dimensions
from ..processing.subtitles import build_cues, cues_to_ass
from . import edit as edit_mod, ingest, longtranscribe, signals
from .source import Source, SourceError, resolve_source
from .peaks import pick_peaks
from .series import SERIES_MAX, SINGLE_MAX, split_parts
from .snap import MAX_LEN, snap_clip
from .topics import Topic, choose_topics

log = logging.getLogger(__name__)

RESERVE_DAYS = 7
FINAL_JOB_STATES = {"done", "failed", "cancelled", "cancelling"}
DONE_STATES = {State.AWAITING_APPROVAL, State.APPROVED, State.PUBLISHED, State.DISCARDED}


class JobNotifier(Protocol):
    async def progress(self, job: dict, text: str) -> None: ...
    async def finished(self, job: dict, ok: bool, text: str) -> None: ...
    async def cancelled(self, job: dict) -> None: ...


class LogJobNotifier:
    async def progress(self, job, text):
        log.info("[sob demanda #%s] %s", job["id"], text)

    async def finished(self, job, ok, text):
        log.info("[sob demanda #%s] %s %s", job["id"], "✅" if ok else "❌", text)

    async def cancelled(self, job):
        log.info("[sob demanda #%s] 🛑 cancelado", job["id"])


Op = Callable[..., Awaitable[Any]]


@dataclass
class OnDemandOps:
    probe: Op = ingest.probe
    download_audio: Op = ingest.download_audio
    download_section: Op = ingest.download_section
    fetch_chat: Op = ingest.fetch_youtube_chat
    transcribe: Op | None = None  # ligado no __init__ do runner (precisa da chave do Groq)
    rms: Op = signals.rms_db_per_second
    topics: Op = choose_topics
    probe_dims: Op = probe_dimensions
    edit: Op | None = None  # editor que ouve o áudio; ligado no runner padrão


class JobFailed(Exception):
    """Falha que vira ❌ com o motivo na thread."""


class OnDemandRunner:
    def __init__(self, db, cfg, http, jobs_dir: Path, media_dir: Path, notifier,
                 ops: OnDemandOps | None = None, now_fn=utcnow, ai_retry_s: float = 300, twitch=None, notice=None):
        self.db = db
        self.cfg = cfg
        self.http = http
        self.jobs_dir = jobs_dir
        self.media_dir = media_dir
        self.notifier = notifier
        self._edit_announced: set[int] = set()
        self.notice = notice
        self._edit_stats: dict[int, list[int]] = {}  # job -> [falhou, total]
        self.ops = ops or OnDemandOps(edit=edit_mod.refine_cut)
        if self.ops.transcribe is None:
            async def _transcribe(audio, key, http, work):
                return await longtranscribe.transcribe_long(
                    audio, key, http, work, transcribe_fn=longtranscribe.groq_piece)
            self.ops.transcribe = _transcribe
        self.twitch = twitch
        self.now_fn = now_fn
        self.ai_retry_s = ai_retry_s

    # --- fila ---------------------------------------------------------------
    def enqueue(self, url: str, instructions: str, channel_id, message_id) -> int:
        return self.db.create_job(url, instructions[:500], channel_id, message_id)

    def queue_position(self, job_id: int) -> int:
        queued = [j["id"] for j in self.db.jobs_in(["queued"])]
        return queued.index(job_id) + 1 if job_id in queued else 0

    def status_line(self) -> str:
        running = self.db.jobs_in(["running"])
        waiting = len(self.db.jobs_in(["queued"]))
        if not running:
            held = len(self.db.jobs_in(["evaluating", "waiting_ai"]))
            if held and not waiting:
                return f"🔗 Sob demanda: {held} aguardando a IA"
            return "🔗 Sob demanda: livre" + (f" · {waiting} na fila" if waiting else "")
        j = running[0]
        return (f'🔗 Sob demanda: processando "{j["title"] or j["url"]}" '
                f'({j["progress"] or "começando"}) · {waiting} na fila')

    def request_cancel(self, job_id: int) -> str:
        """Pede o cancelamento (vale para qualquer etapa); o `run` mata o que estiver
        rodando e `sweep_cancelled` limpa. Só grava no banco, então sobrevive a reinício."""
        job = self.db.get_job(job_id)
        if job is None:
            return "Job não encontrado."
        if job["state"] in FINAL_JOB_STATES:
            return f"Esse job já terminou ({job['state']})."
        self.db.update_job(job_id, state="cancelling", progress="🛑 cancelando…")
        return "🛑 Cancelando…"

    async def sweep_cancelled(self) -> None:
        for job in self.db.jobs_in(["cancelling"]):
            for c in self.db.job_candidates(job["id"]):
                if c.state in (State.DETECTED, State.PROCESSING, State.FAILED, State.RESERVE):
                    c.state, c.reason = State.DISCARDED, "job cancelado"
                    shutil.rmtree(self.media_dir / str(c.id), ignore_errors=True)
                    c.raw_path = c.vertical_path = None
                    self.db.update(c)
            shutil.rmtree(self.jobs_dir / str(job["id"]), ignore_errors=True)
            self.db.update_job(job["id"], state="cancelled", progress="🛑 cancelado", error=None)
            try:
                await self.notifier.cancelled(self.db.get_job(job["id"]))
            except Exception as e:
                log.warning("aviso de cancelamento do job %s não enviado: %s", job["id"], e)

    async def _run_job(self, job: dict) -> None:
        """Roda o job como tarefa e a mata se o admin pedir o cancelamento."""
        task = asyncio.create_task(self.process(job))
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=2)
                if done:
                    task.result()
                    return
                current = self.db.get_job(job["id"])
                if current is None or current["state"] == "cancelling":
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    return
        except asyncio.CancelledError:  # o runner todo parou (reinício)
            task.cancel()
            raise

    def requeue_waiting(self) -> None:
        limit = self.now_fn() - timedelta(seconds=self.ai_retry_s)
        for j in self.db.jobs_in(["waiting_ai"]):
            if parse_iso(j["updated_at"]) <= limit:
                self.db.update_job(j["id"], state="queued")

    # --- etapas -------------------------------------------------------------
    def _live_http(self, source) -> dict:
        """Live do YouTube baixa fragmentos por HTTP: passa o cliente compartilhado."""
        return {"http": self.http} if source.live else {}

    async def _progress(self, job: dict, step: str, text: str) -> None:
        self.db.update_job(job["id"], step=step, progress=text)
        job = self.db.get_job(job["id"])
        try:
            await self.notifier.progress(job, text)
        except Exception as e:
            log.warning("progresso do job %s não enviado: %s", job["id"], e)

    async def _finish(self, job: dict, ok: bool, text: str, state: str) -> None:
        self.db.update_job(job["id"], state=state, progress=text,
                           error=None if ok else text[:500])
        shutil.rmtree(self.jobs_dir / str(job["id"]), ignore_errors=True)
        try:
            await self.notifier.finished(self.db.get_job(job["id"]), ok, text)
        except Exception as e:
            log.warning("fim do job %s não enviado: %s", job["id"], e)

    async def process(self, job: dict) -> None:
        jid = job["id"]
        work = self.jobs_dir / str(jid)
        work.mkdir(parents=True, exist_ok=True)
        self.db.update_job(jid, state="running")
        try:
            meta, source = await self._meta(job, work)
            audio = await self._audio(job, work, meta, source)
            transcript = await self._transcript(job, work, audio)
            if not transcript.words:
                await self._finish(job, True, "nenhuma fala encontrada no vídeo", "done")
                return
            score, rms = await self._signals(job, work, meta, source, audio)
            topics = await self._topics(job, work, meta, transcript, score)
            made = await self._cuts(job, work, meta, source, transcript, topics, rms, audio)
        except AIUnavailable:
            self.db.update_job(jid, state="waiting_ai", progress="aguardando a IA voltar…")
            await self._progress(self.db.get_job(jid), "topics", "⏸️ aguardando a IA voltar…")
            return
        except longtranscribe.TranscriptionBusy:
            self.db.update_job(jid, state="waiting_ai", progress="aguardando o Groq…")
            await self._progress(self.db.get_job(jid), "transcript",
                                 "⏸️ limite do Groq atingido, tento de novo em alguns minutos…")
            return
        except JobFailed as e:
            await self._finish(job, False, str(e), "failed")
            return
        except AIBadAnswer as e:  # esperar não adianta: a IA responderia igual
            log.warning("job %s: resposta inválida da IA: %s", jid, e)
            await self._finish(job, False, "a IA devolveu uma resposta que não consegui "
                               "entender; envie o link de novo para tentar outra vez", "failed")
            return
        except Exception as e:
            log.exception("job %s falhou", jid)
            msg = ingest.friendly_error(str(e)) or f"erro: {str(e)[:300]}"
            await self._finish(job, False, msg, "failed")
            return
        if made == 0:
            await self._finish(job, True, "nenhum momento forte encontrado neste vídeo", "done")
            return
        self.db.update_job(jid, state="evaluating")
        await self._progress(self.db.get_job(jid), "evaluating",
                             f"🧠 a IA está avaliando {made} corte(s)…")

    async def _meta(self, job, work):
        path = work / "meta.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if "meta" in data:
                return ingest.VideoMeta(**data["meta"]), Source(**data["source"])
            meta = ingest.VideoMeta(**data)  # formato antigo: vídeo gravado
            return meta, Source(meta.url, False, 0.0, meta.duration)
        await self._progress(job, "meta", "🔎 lendo o vídeo…")
        meta = await self.ops.probe(job["url"])
        max_s = self.cfg.ondemand_max_hours * 3600
        score = None
        if not meta.is_live and meta.duration > max_s:
            score = await self._long_video_score(job, work, meta)
        try:
            source = await resolve_source(meta, self.now_fn().timestamp(), max_s, self.twitch,
                                          score=score)
        except SourceError as e:
            raise JobFailed(str(e)) from e
        path.write_text(json.dumps({"meta": asdict(meta), "source": asdict(source)},
                                   ensure_ascii=False), encoding="utf-8")
        self.db.update_job(job["id"], title=meta.title[:200])
        if source.note:
            await self._progress(job, "meta", source.note)
        return meta, source

    async def _long_video_score(self, job, work, meta):
        """Pontuação por segundo (mais repetidos + chat) para escolher a janela de um vídeo longo."""
        await self._progress(job, "meta", "🔎 vídeo longo: procurando o trecho com mais picos…")
        n = int(meta.duration)
        chat = (await self.ops.fetch_chat(job["url"], work) if meta.platform == "youtube" else [])
        score = signals.combine({"heatmap": signals.heatmap_signal(meta.heatmap, n),
                                 "chat": signals.chat_signal(chat, n)})
        return score if score.size else None

    async def _audio(self, job, work, meta, source):
        path = work / "audio.mp3"
        if not path.exists():
            await self._progress(job, "audio", "⬇️ baixando o áudio…")
            windowed = meta.is_live or source.start > 0
            path = await self.ops.download_audio(
                source.url, path, start=source.start if windowed else None,
                end=source.end if windowed else None, live=source.live,
                **self._live_http(source))
        return path

    async def _transcript(self, job, work, audio):
        path = work / "transcript.json"
        if path.exists():
            return longtranscribe.load_transcript(path)
        await self._progress(job, "transcript", "📝 transcrevendo…")
        t = await self.ops.transcribe(audio, self.cfg.groq_api_key, self.http, work)
        longtranscribe.dump_transcript(t, path)
        return t

    async def _signals(self, job, work, meta, source, audio):
        score_path, rms_path = work / "score.npy", work / "rms.npy"
        if score_path.exists() and rms_path.exists():
            return np.load(score_path), np.load(rms_path)
        await self._progress(job, "signals",
                             "📈 procurando os picos (volume, mais repetidos, chat)…")
        rms = await self.ops.rms(audio, work)
        n = max(rms.size, int(source.end - source.start))
        # chat e heatmap são do vídeo inteiro e só existem em gravações
        chat = (await self.ops.fetch_chat(job["url"], work)
                if meta.platform == "youtube" and not meta.is_live else [])
        # vídeo gravado: heatmap e chat são do vídeo inteiro; recorta a janela processada
        recorded = not source.live and not meta.is_live
        off, span = int(source.start), int(source.end - source.start)
        heat = signals.heatmap_signal(meta.heatmap, int(meta.duration)) if recorded else None
        if heat is not None:
            heat = heat[off:off + span]
        chat = [t - off for t in chat if off <= t < off + span] if recorded else chat
        score = signals.combine({
            "loudness": signals.loudness_signal(rms) if rms.size else None,
            "heatmap": heat,
            "chat": signals.chat_signal(chat, n),
        })
        np.save(score_path, score)
        np.save(rms_path, rms)
        return score, rms

    async def _topics(self, job, work, meta, transcript, score) -> list[Topic]:
        path = work / "topics.json"
        if path.exists():
            return [Topic(**t) for t in json.loads(path.read_text(encoding="utf-8"))]
        await self._progress(job, "topics", "🤖 a IA está escolhendo os momentos…")
        peaks = pick_peaks(score)
        context = streamer_block(self.db, meta.credit_hint, meta.channel)
        topics = await self.ops.topics(self.cfg, meta.title, transcript.words, peaks,
                                       job["instructions"], db=self.db, context=context)
        path.write_text(json.dumps([asdict(t) for t in topics]), encoding="utf-8")
        return topics

    async def _edited(self, job, work, meta, audio, transcript, t, whole, rms):
        """O Gemini ouve o trecho com folga e acerta início e fim; falhou, fica `whole`."""
        if self.ops.edit is None:
            return whole
        path = work / "edits.json"
        try:
            cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            if not isinstance(cache, dict):
                cache = {}
        except (ValueError, OSError):
            cache = {}
        key = f"{t.start:.1f}-{t.end:.1f}"
        if key in cache:
            return tuple(cache[key])
        if job["id"] not in self._edit_announced:
            self._edit_announced.add(job["id"])
            await self._progress(job, "edit",
                                 "🎧 a IA está ouvindo os momentos para acertar o corte…")
        context = streamer_block(self.db, meta.credit_hint, meta.channel)
        got = await self.ops.edit(self.cfg, audio, transcript.words, min(whole[0], t.start),
                                  max(whole[1], t.end), t.why, rms, work, db=self.db,
                                  context=context)
        stats = self._edit_stats.setdefault(job["id"], [0, 0])
        stats[1] += 1
        if got is None:
            stats[0] += 1
        if got is None:  # plano B: grava o corte de texto para o reinício dar o mesmo corte
            got = whole
        cache[key] = list(got)
        path.write_text(json.dumps(cache), encoding="utf-8")
        return tuple(got)

    async def _edit_summary(self, job: dict) -> None:
        failed, total = self._edit_stats.pop(job["id"], (0, 0))
        if not failed or self.notice is None:
            return
        try:
            await self.notice("warn", f"🎧 Job #{job['id']}: editor de áudio",
                              f"não ajustou {failed} de {total} corte(s), usei o corte de texto")
        except Exception as e:
            log.warning("resumo do editor do job %s não enviado: %s", job["id"], e)

    async def _cuts(self, job, work, meta, source, transcript, topics, rms, audio) -> int:
        existing = {c.clip_id: c for c in self.db.job_candidates(job["id"])}
        clips = []  # (início, fim, series_id, parte, partes), tempos relativos à fonte
        for t in topics:
            whole = snap_clip(transcript.words, t.peak, t.start, t.end, rms,
                              max_len=SERIES_MAX if t.story else MAX_LEN, tight=not t.story)
            if whole is None and not t.story:  # busca curta sem borda (pausa na fala): tenta a larga
                whole = snap_clip(transcript.words, t.peak, t.start, t.end, rms,
                                  max_len=MAX_LEN, tight=False)
            if whole is None:
                log.info("tópico descartado no snap: %s", t)
                continue
            if not t.story:
                whole = await self._edited(job, work, meta, audio, transcript, t, whole, rms)
            parts = split_parts(transcript.words, *whole) if whole[1] - whole[0] > SINGLE_MAX else None
            if parts is None and whole[1] - whole[0] > SINGLE_MAX:
                single = snap_clip(transcript.words, t.peak, t.start, t.end, rms, tight=False)
                if single is None:
                    continue
                parts = [single]
            parts = parts or [whole]
            if len(parts) == 1:
                clips.append((*parts[0], None, None, None))
            else:
                sid = f"{job['id']}:{int((source.start + whole[0]) * 10)}"
                clips.extend((a, b, sid, n, len(parts)) for n, (a, b) in enumerate(parts, 1))
        await self._edit_summary(job)
        # 1) cria TODAS as linhas antes de cortar (o pipeline nunca vê meia série)
        todo = []  # (i, cand, s, e, sid) ainda por cortar
        made = 0
        blocked = set()  # séries com linha que não deu para criar
        for i, (s, e, sid, part, parts) in enumerate(clips, 1):
            clip_id = f"ondemand:{job['id']}:{int((source.start + s) * 10)}"
            cand = existing.get(clip_id)
            if cand is not None and not (cand.state is State.FAILED
                                         and cand.reason == CUTTING_REASON):
                made += 1  # já cortado (pronto ou além)
                continue
            if cand is None:
                cand = self._new_candidate(job, meta, source, clip_id, s, e)
                cand.series_id, cand.part, cand.parts = sid, part, parts
                if self.db.insert_candidate(cand) is None:
                    if sid:
                        blocked.add(sid)
                    continue  # já existia
            todo.append((i, cand, s, e, sid))
        # 2) corta; clipe avulso é liberado na hora, série só quando todas as partes cortaram
        series_ok: dict[str, list[Candidate]] = {}
        for i, cand, s, e, sid in todo:
            if sid and sid in blocked:
                continue
            await self._progress(job, "cuts", f"✂️ recortando {i}/{len(clips)}…")
            try:
                await self._finish_cut(job, source, transcript, cand, s, e,
                                       release=sid is None)
                if sid is None:
                    made += 1
                else:
                    series_ok.setdefault(sid, []).append(cand)
            except Exception as ex:
                log.warning("corte %s do job %s falhou: %s", i, job["id"], ex)
                if sid:
                    blocked.add(sid)
        for sid, cands in series_ok.items():
            if sid in blocked:
                continue  # série incompleta: fica FAILED/recortando e um novo run tenta de novo
            for cand in cands:
                cand.state, cand.reason = State.DETECTED, None
                self.db.update(cand)
            made += len(cands)
        if made == 0 and clips:
            raise JobFailed("não consegui recortar nenhum trecho (erro no download)")
        return made

    def _new_candidate(self, job, meta, source, clip_id, s, e) -> Candidate:
        platform, channel = meta.platform, meta.credit_hint or meta.channel
        if platform == "youtube" and not meta.credit_hint:
            platform, channel = "outro", "youtube.com"  # sem handle: o crédito não inventa um
        return Candidate(platform=platform,
                         source="ondemand", clip_id=clip_id, clip_url=job["url"],
                         channel=channel, created_at=self.now_fn(), duration=e - s,
                         title=meta.title, rank=1000.0, state=State.FAILED,
                         reason=CUTTING_REASON, job_id=job["id"], start_s=source.start + s,
                         end_s=source.start + e, channel_name=meta.channel or None)

    async def _finish_cut(self, job, source, transcript, c, s, e, release: bool = True) -> None:
        """Baixa o trecho, gera legenda/transcrição e (se `release`) libera para o pipeline."""
        folder = self.media_dir / str(c.id)
        raw = await self.ops.download_section(
            source.url, source.start + s, source.start + e, folder / "raw.mp4", live=source.live,
            **self._live_http(source))
        words = [{**w, "start": w["start"] - s, "end": w["end"] - s}
                 for w in transcript.words if w["start"] >= s and w["end"] <= e]
        cues = build_cues(words)
        if cues:
            w, h = await self.ops.probe_dims(raw)
            (folder / "subs.ass").write_text(cues_to_ass(cues, w, h), encoding="utf-8")
        c.raw_path = str(raw)
        c.transcript = " ".join(x["word"].strip() for x in words)
        if release:
            c.state, c.reason = State.DETECTED, None
        self.db.update(c)

    def promote(self, job_id: int, n: int) -> int:
        """Manda para a aprovação os n melhores da reserva do job (série = um clipe)."""
        units: dict = {}
        for c in self.db.job_candidates(job_id):
            if c.state is State.RESERVE:
                units.setdefault(c.series_id or c.id, []).append(c)
        best = sorted(units.values(), key=lambda g: max(x.ai_score or 0 for x in g),
                      reverse=True)[:max(0, n)]
        for group in best:
            for c in group:
                c.state = State.AWAITING_APPROVAL
                self.db.update(c)
        return len(best)

    def _reserve_units(self, job_id: int) -> int:
        return len({c.series_id or c.id for c in self.db.job_candidates(job_id)
                    if c.state is State.RESERVE})

    def release_reserve(self, job_id: int) -> str:
        n = self.promote(job_id, RuntimeSettings(self.db, self.cfg).top_n())
        if n == 0:
            return "📦 A reserva deste job está vazia."
        left = self._reserve_units(job_id)
        return (f"📦 {n} corte(s) da reserva indo para o #para-aprovar"
                + (f" ({left} ainda na reserva)." if left else "."))

    async def check_evaluating(self) -> None:
        for job in self.db.jobs_in(["evaluating"]):
            cands = self.db.job_candidates(job["id"])
            if any(c.state in (State.DETECTED, State.PROCESSING) for c in cands):
                continue
            self.promote(job["id"], RuntimeSettings(self.db, self.cfg).top_n())
            cands = self.db.job_candidates(job["id"])
            reserve = self._reserve_units(job["id"])
            sent = [c for c in cands if c.state in DONE_STATES]
            failed = [c for c in cands if c.state is State.FAILED]
            rejected = sorted((c for c in cands if c.state is State.REJECTED_AI),
                              key=lambda c: c.ai_score or 0, reverse=True)
            n_sent = len({c.series_id or c.id for c in sent})  # série conta como um corte
            em_serie = sum(1 for c in sent if c.series_id)
            detail = f" ({em_serie} em série)" if em_serie else ""
            text = f"{n_sent} corte(s){detail} indo para o #para-aprovar (renderizando, ~3 min cada)"
            if reserve:
                text += f", {reserve} na reserva (botão 📦 Ver reserva)"
            text += f", {len(rejected)} descartado(s) pela IA"
            if failed:
                text += f", {len(failed)} falharam"
            if not sent and not rejected:
                await self._finish(job, False,
                                   f"nenhum corte ficou pronto ({len(failed)} falharam)", "failed")
                continue
            if not sent and rejected:
                text = "nenhum corte passou da nota mínima. Os melhores descartados:\n" + \
                    "\n".join(f"• {c.reason}" for c in rejected[:3])
                if failed:
                    text += f"\n({len(failed)} falharam)"
            await self._finish(job, True, text, "done")

    async def run(self) -> None:
        self.db.reset_running_jobs()
        while True:
            try:
                self.requeue_waiting()
                self.db.expire_reserve(self.now_fn() - timedelta(days=RESERVE_DAYS))
                await self.check_evaluating()
                await self.sweep_cancelled()
                job = self.db.next_job()
                if job is not None:
                    await self._run_job(job)
                    continue
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("fila do sob demanda")
            await asyncio.sleep(5)
