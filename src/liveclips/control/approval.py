"""#para-aprovar: cada clipe aprovado pela IA vira um card com botões; só o que o admin
aprova vai para a fila de publicação. Independente do Discord (o transporte é injetado)."""
from __future__ import annotations

import asyncio
import logging
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable, Protocol

from ..ai.verdict import Verdict
from ..core.db import DB
from ..core.models import Candidate, State
from ..core.timeutil import parse_iso, utcnow
from ..ondemand.topics import fmt_time
from ..publishing.scheduler import SERIES_GAP_S, unscheduled_note
from .embeds import approved_record, rejected_record
from .runtime import RuntimeSettings
from .schedule import fmt_local

log = logging.getLogger(__name__)

ACTIONS = ("approve", "edit", "discard", "resched",
           "retry-instagram", "retry-youtube", "retry-tiktok")
PLATFORM_LABEL = {"instagram": "Reels", "youtube": "Shorts", "tiktok": "TikTok"}


def approval_custom_id(action: str, candidate_id: int) -> str:
    return f"appr:{action}:{candidate_id}"


def parse_custom_id(custom_id: str) -> tuple[str, int] | None:
    parts = custom_id.split(":")
    if (len(parts) != 3 or parts[0] != "appr" or parts[1] not in ACTIONS
            or not parts[2].isdigit()):
        return None
    return parts[1], int(parts[2])


class ApprovalTransport(Protocol):
    async def post(self, text: str, video: Path | None, link: str | None,
                   candidate_id: int, buttons: bool) -> int: ...

    async def edit(self, message_id: int, candidate_id: int, text: str,
                   buttons: bool, retry: tuple[str, ...] = ()) -> None: ...

    async def delete_card(self, message_id: int) -> None: ...

    async def post_record(self, channel: str, embed, candidate_id: int,
                          retry: tuple[str, ...] = (), delete_button: bool = False) -> int: ...

    async def edit_record(self, channel: str, message_id: int, embed, candidate_id: int,
                          retry: tuple[str, ...] = (), delete_button: bool = False,
                          reschedule_button: bool = False) -> None: ...


class LogApprovalTransport:
    """Sem Discord configurado: os cards só aparecem no log."""

    async def post(self, text, video, link, candidate_id, buttons):
        log.info("[aprovação #%s] %s", candidate_id, text)
        return 0

    async def edit(self, message_id, candidate_id, text, buttons, retry=()):
        log.info("[aprovação #%s] %s", candidate_id, text)

    async def delete_card(self, message_id):
        log.info("[aprovação] card %s removido", message_id)

    async def post_record(self, channel, embed, candidate_id, retry=(), delete_button=False):
        log.info("[#%s #%s] %s", channel, candidate_id, embed.title)
        return 0

    async def edit_record(self, channel, message_id, embed, candidate_id, retry=(),
                          delete_button=False, reschedule_button=False):
        log.info("[#%s #%s] %s", channel, candidate_id, embed.title)


class ApprovalDesk:
    def __init__(self, db: DB, runtime: RuntimeSettings, transport: ApprovalTransport,
                 render: Callable[[Candidate, Verdict], Awaitable[bool]],
                 shrink: Callable[[Path, Path], Awaitable[Path]],
                 expose: Callable[[str], Awaitable[str]],
                 platform_names: list[str], upload_limit_mb: float = 10.0,
                 now_fn: Callable = utcnow,
                 retry: Callable[[Candidate, str], Awaitable[str]] | None = None,
                 on_job_ready: Callable[[int, int], Awaitable[None]] | None = None,
                 youtube_schedules: bool = True, tiktok_zernio: bool = False,
                 reschedule_post: Callable[[str, str, datetime | None],
                                           Awaitable[None]] | None = None):
        self.db = db
        self.runtime = runtime
        self.transport = transport
        self.render = render
        self.shrink = shrink
        self.expose = expose
        self.platform_names = platform_names
        self.limit_bytes = int(upload_limit_mb * 1024 * 1024)
        self.now_fn = now_fn
        self.retry = retry
        self.on_job_ready = on_job_ready
        self._retrying: set[tuple[int, str]] = set()
        self.reschedule_post = reschedule_post
        self._rescheduling: set[int] = set()
        self._deciding: set[int] = set()  # aprovando/descartando (o estado só muda após o post)
        # o YouTube só agenda ligado e em modo public (main.py informa; sem publicador, não agenda)
        self.youtube_schedules = youtube_schedules
        self.tiktok_zernio = tiktok_zernio  # TikTok pelo Zernio também agenda

    # --- cards ------------------------------------------------------------
    async def tick(self) -> int:
        posted = 0
        jobs: set[int] = set()
        for c in self.db.awaiting_cards(posted=False, limit=100):
            if c.job_id is not None:
                jobs.add(c.job_id)
            try:
                if c.series_id:
                    posted += await self._post_series(c)
                elif await self._post(c):
                    posted += 1
            except Exception as e:  # um card quebrado não trava a fila inteira
                log.warning("card do clipe %s falhou: %s", c.id, e)
        for job_id in sorted(jobs):
            await self._announce_job_ready(job_id)
        return posted

    async def _announce_job_ready(self, job_id: int) -> None:
        """Avisa uma vez, quando todo corte promovido do job já tem card."""
        if self.on_job_ready is None or self.db.kv_get(f"job_ready:{job_id}"):
            return
        try:
            cands = self.db.job_candidates(job_id)
            carded = [c for c in cands if c.approval_message_id is not None]
            if any(c.state is State.AWAITING_APPROVAL and c.approval_message_id is None
                   for c in cands):
                return
            n = len({c.series_id or c.id for c in carded})
            if n == 0:
                return
            self.db.kv_set(f"job_ready:{job_id}", "1")
            await self.on_job_ready(job_id, n)
        except Exception as e:
            log.warning("aviso de cards do job %s não enviado: %s", job_id, e)

    async def _post(self, c: Candidate) -> bool:
        verdict = Verdict.model_validate_json(c.ai_json)
        if not await self.render(c, verdict):
            return False  # o render marcou o clipe como failed e avisou no #alertas
        video, link = await self._attachment(Path(c.vertical_path))
        no_video = video is None and link is None
        c.approval_message_id = await self.transport.post(
            self.card_text(c, verdict, no_video), video, link, c.id, True)
        self.db.update(c)
        return True

    async def _post_series(self, c: Candidate) -> int:
        """Série = um card só: botões na Parte 1, as demais logo abaixo sem botões."""
        c = self.db.get(c.id) or c  # a lista do tick pode estar velha (a série acabou de ser postada)
        if c.approval_message_id is not None or c.state is not State.AWAITING_APPROVAL:
            return 0
        parts = self.db.series_parts(c.series_id)
        first = parts[0] if parts else c
        if c.part != 1:
            # parte órfã (o post falhou depois do card da Parte 1): só repõe ela mesma
            if first.approval_message_id is None or first.state is not State.AWAITING_APPROVAL:
                return 0
            return int(await self._post_part(c, False))
        if c.id != first.id or len(parts) < (c.parts or 1):
            return 0
        if any(p.state is not State.AWAITING_APPROVAL or p.approval_message_id is not None
               for p in parts):
            return 0
        for p in parts:
            if not await self.render(p, Verdict.model_validate_json(p.ai_json)):
                for q in self.db.series_parts(c.series_id):  # a série toda falha junto
                    if q.state is not State.FAILED:
                        q.state, q.reason = State.FAILED, "parte da série falhou ao renderizar"
                        self.db.update(q)
                return 0
        n = 0
        for p in parts:
            n += int(await self._post_part(p, p.part == 1, render=False))
        return n

    async def _post_part(self, c: Candidate, buttons: bool, render: bool = True) -> bool:
        verdict = Verdict.model_validate_json(c.ai_json)
        if render and not await self.render(c, verdict):
            return False
        video, link = await self._attachment(Path(c.vertical_path))
        no_video = video is None and link is None
        c.approval_message_id = await self.transport.post(
            self.card_text(c, verdict, no_video), video, link, c.id, buttons)
        self.db.update(c)
        return True

    async def _attachment(self, path: Path) -> tuple[Path | None, str | None]:
        """Arquivo se couber no limite do Discord; senão uma versão leve; senão um link."""
        if path.stat().st_size <= self.limit_bytes:
            return path, None
        small = path.with_name("discord.mp4")
        try:
            await self.shrink(path, small)
            if small.stat().st_size <= self.limit_bytes:
                return small, None
        except Exception as e:
            log.warning("recompressão para o Discord falhou: %s", e)
        try:
            return None, await self.expose(str(path))
        except Exception as e:
            log.warning("link público falhou: %s", e)
            return None, None

    def failed_platforms(self, c: Candidate) -> list[str]:
        if c.state is not State.PUBLISHED or not c.reason:
            return []
        return [n for n in self.platform_names if f"{n}:" in c.reason]

    def card_text(self, c: Candidate, verdict: Verdict, no_video: bool = False) -> str:
        if c.series_id and c.part != 1:
            return f"🎞️ Parte {c.part}/{c.parts} — {verdict.title}"
        targets = ", ".join(PLATFORM_LABEL.get(n, n) for n in self.platform_names
                            if self.runtime.platform_enabled(n)) or "nenhuma (todas desligadas)"
        origin = f"🔗 {c.title[:80]} · {fmt_time(c.start_s or 0)}"
        lines = [f"🎬 **{verdict.title}** — nota {verdict.score:.1f}",
                 f"_{verdict.reason}_", origin, "",
                 verdict.caption, " ".join(verdict.hashtags), "",
                 f"Vai para: {targets}"]
        if c.series_id:
            lines.append(f"🎞️ Série em {c.parts} partes — os botões valem para todas")
        if no_video:
            lines.append("⚠️ vídeo indisponível no Discord")
        return "\n".join(lines)

    # --- ações ------------------------------------------------------------
    async def handle(self, action: str, candidate_id: int, note: str = "",
                     schedule: datetime | None = None) -> str:
        c = self.db.get(candidate_id)
        if c is None:
            return "Clipe não encontrado."
        if action.startswith("retry-"):
            platform = action.removeprefix("retry-")
            if c.state is not State.PUBLISHED or self.retry is None:
                return "Esse clipe não foi publicado ainda."
            if platform not in self.failed_platforms(c):
                return "Essa plataforma não está com falha."
            key = (c.id, platform)
            if any(p.id in self._rescheduling for p in self._parts(c)):
                return "Mudança de horário em andamento; tente de novo em instantes."
            if key in self._retrying:
                return "Reenvio já em andamento."
            self._retrying.add(key)
            try:
                return await self.retry(c, platform)
            finally:
                self._retrying.discard(key)
        if c.state is not State.AWAITING_APPROVAL:
            return f"Esse clipe já foi decidido ({c.state.value})."
        group = self._group(c)
        if any(p.id in self._deciding for p in group):
            return "Esse clipe já foi decidido (em andamento)."  # clique duplo
        note = " ".join((note or "").split())[:500]
        if action not in ("approve", "discard"):
            return "Ação desconhecida."
        self._deciding.update(p.id for p in group)
        try:
            self._learn(group[0], "descartado" if action == "discard" else "aprovado", note)
            if action == "approve":
                for p in group:
                    p.state = State.APPROVED
                    p.reason = None  # daqui em diante, reason guarda falhas de publicação
                    p.publish_at = schedule  # a série inteira leva o mesmo horário
                await self._move_to_record(group, "aprovados")
                if schedule is not None and (names := self._scheduling()):
                    agreed = "agendados" if len(names) > 1 else "agendado"
                    return (f"✅ Aprovado: {' e '.join(names)} {agreed} para "
                            f"{fmt_local(schedule)}; as outras plataformas saem agora.")
                return "✅ Aprovado: entrou na fila."
            for p in group:
                p.state = State.DISCARDED
                p.reason = "descartado no Discord" + (f": {note}" if note else "")
                self._delete_media(p)
                p.raw_path = p.vertical_path = None
            await self._move_to_record(group, "reprovados", note)
            return "❌ Descartado."
        finally:
            self._deciding.difference_update(p.id for p in group)

    def _learn(self, c: Candidate, decision: str, note: str) -> None:
        """Guarda a decisão como exemplo para a IA (a série conta uma vez, pela Parte 1)."""
        try:
            v = Verdict.model_validate_json(c.ai_json)
            parts = self._group(c) if c.series_id else [c]
            transcript = " … ".join(p.transcript or "" for p in parts)
            self.db.record_feedback(c.id, decision, v.title, c.ai_score, v.reason,
                                    transcript, note)
        except Exception as e:  # aprender nunca pode travar a decisão
            log.warning("guardar a decisão do clipe %s falhou: %s", c.id, e)

    def _group(self, c: Candidate) -> list[Candidate]:
        """O clipe sozinho, ou todas as partes da série que ainda aguardam aprovação."""
        if not c.series_id:
            return [c]
        return [p for p in self.db.series_parts(c.series_id)
                if p.state is State.AWAITING_APPROVAL] or [c]

    async def edit(self, candidate_id: int, title: str, caption: str) -> str:
        c = self.db.get(candidate_id)
        if c is None or c.state is not State.AWAITING_APPROVAL:
            return "Esse clipe não está mais aguardando aprovação."
        title, caption = title.strip().upper(), caption.strip()
        if not title:
            return "O título não pode ficar vazio."
        olds: list[tuple[int, int]] = []
        for p in self._group(c):
            update = {"caption": caption}
            if p.part in (None, 1):
                update["title"] = title  # o título-gancho é só da Parte 1
            verdict = Verdict.model_validate_json(p.ai_json).model_copy(update=update)
            p.ai_json = verdict.model_dump_json()
            if p.vertical_path and Path(p.vertical_path).name == "final.mp4":
                Path(p.vertical_path).unlink(missing_ok=True)  # o título está queimado no vídeo
            p.vertical_path = None
            old_message = p.approval_message_id
            p.approval_message_id = None  # o próximo tick refaz o vídeo e posta um card novo
            self.db.update(p)
            if old_message is not None:
                olds.append((old_message, p.id))
        for message_id, pid in olds:  # só depois de gravar tudo: falha do Discord não trava a série
            try:
                await self.transport.edit(message_id, pid,
                                          "✏️ Editado — a nova versão chega em seguida.", False)
            except Exception as e:
                log.warning("marcar o card do clipe %s como editado falhou: %s", pid, e)
        return "✏️ Salvo. Refazendo o vídeo com o novo título."

    def _delete_media(self, c: Candidate) -> None:
        for p in (c.vertical_path, c.raw_path):
            if p and Path(p).parent.name == str(c.id):  # só a pasta do próprio clipe
                shutil.rmtree(Path(p).parent, ignore_errors=True)
                return

    # --- status depois da decisão -----------------------------------------
    def _origin(self, c: Candidate) -> str:
        return f"🔗 {c.title[:80]} · {fmt_time(c.start_s or 0)}"

    def _publication_lines(self, c: Candidate) -> list[str]:
        lines = []
        for p in self.db.publications_for(c.id):
            label = PLATFORM_LABEL.get(p["platform"], p["platform"])
            due = self._due(c, p)
            if (p["url"] and p["platform"] == "youtube" and due
                    and self.youtube_schedules
                    and parse_iso(p["published_at"]) < due):  # horário ainda no futuro
                lines.append(f"{label} 🕒 agendado para {fmt_local(due)} · {p['url']}")
            elif p["url"]:
                lines.append(f"{label} ✅ {p['url']}")
            elif self._via_zernio(p):
                lines.append(f"{label} {self._zernio_status(c, p)}")
            elif p["platform"] == "tiktok":
                lines.append(f"{label} 📥 caixa de entrada do app (finalize lá)")
            else:
                lines.append(f"{label} 🔒 enviado (privado)")
        return lines

    def _scheduling(self) -> list[str]:
        """Plataformas que seguram o vídeo até o horário informado na aprovação."""
        names = (("YouTube", self.youtube_schedules), ("TikTok", self.tiktok_zernio))
        return [label for label, on in names if on]

    def schedule_label(self) -> str:
        """Nome(s) para o campo de horário da aprovação."""
        return " e ".join(self._scheduling()) or "YouTube"

    def _scheduled(self, c: Candidate) -> str:
        return fmt_local(c.publish_at) if c.publish_at and self._scheduling() else ""

    @staticmethod
    def _via_zernio(publication: dict) -> bool:
        return (publication["post_id"] or "").startswith("zernio:")

    def _zernio_status(self, c: Candidate, publication: dict) -> str:
        at = self._due(c, publication)
        if at and parse_iso(publication["published_at"]) < at:
            return f"🕒 agendado para {fmt_local(at)}"
        return "✅ enviado pelo Zernio"

    def _offset(self, c: Candidate, publication: dict) -> timedelta:
        """No TikTok a série sai escalonada (mesmo deslocamento do agendador)."""
        if self._via_zernio(publication) and c.series_id and c.part and c.parts:
            return timedelta(seconds=SERIES_GAP_S * (c.parts - c.part))
        return timedelta(0)

    def _due(self, c: Candidate, publication: dict) -> datetime | None:
        """Horário em que este post sai. Um reagendamento grava o de cada post no kv,
        porque uma plataforma pode aceitar a mudança e outra não."""
        saved = self.db.kv_get(f"due:{publication['id']}")
        if saved is not None:
            return parse_iso(saved) if saved else None
        return c.publish_at + self._offset(c, publication) if c.publish_at else None

    # --- reagendar ----------------------------------------------------------
    def _parts(self, c: Candidate) -> list[Candidate]:
        return (self.db.series_parts(c.series_id) if c.series_id else []) or [c]

    def _pending(self, c: Candidate) -> list[tuple[Candidate, dict, datetime]]:
        """Posts que ainda dá para mudar. Com parte na fila não há nenhum: o envio em
        andamento gravaria o horário antigo por cima."""
        parts = self._parts(c)
        if self.reschedule_post is None or any(p.state is State.APPROVED for p in parts):
            return []
        now, pending = self.now_fn(), []
        for part in parts:
            if part.state is not State.PUBLISHED:
                continue
            for p in self.db.publications_for(part.id):
                movable = (self.tiktok_zernio if self._via_zernio(p)
                           else p["platform"] == "youtube" and self.youtube_schedules)
                if unscheduled_note(p["platform"]) in (part.reason or ""):
                    continue  # já saiu sem agendar: mudar o horário esconderia o vídeo
                due = self._due(part, p)
                if movable and due and due > now and parse_iso(p["published_at"]) < due:
                    pending.append((part, p, due))
        return pending

    def current_schedule(self, candidate_id: int) -> datetime | None:
        """Horário atual do clipe agendado; None se não há o que reagendar."""
        c = self.db.get(candidate_id)
        return min((due for *_, due in self._pending(c)), default=None) if c else None

    async def reschedule(self, candidate_id: int, at: datetime | None) -> str:
        """Muda o horário dos posts agendados do clipe (ou da série); `at` None = agora."""
        c = self.db.get(candidate_id)
        if c is None:
            return "Clipe não encontrado."
        parts = self._parts(c)
        ids = {p.id for p in parts}
        if ids & self._rescheduling or any(pid in ids for pid, _ in self._retrying):
            return "Já há um envio ou mudança em andamento para esse clipe."
        if any(p.state is State.APPROVED for p in parts):
            return "Esse clipe ainda está sendo enviado; tente de novo em alguns minutos."
        pending = self._pending(c)
        if not pending:
            return "Esse vídeo já saiu: não há mais horário para mudar."
        self._rescheduling.update(ids)
        try:
            return await self._move(c, pending, at)
        finally:
            self._rescheduling.difference_update(ids)

    async def _move(self, c: Candidate, pending: list, at: datetime | None) -> str:
        now = self.now_fn()
        moved: list[str] = []
        failed: dict[str, str] = {}
        for part, p, old in pending:
            offset = self._offset(part, p)
            new = at + offset if at else (now + offset if offset else None)
            label = PLATFORM_LABEL.get(p["platform"], p["platform"])
            try:
                await self.reschedule_post(p["platform"], p["post_id"], new)
            except Exception as e:
                log.warning("mudar o horário do clipe %s no %s falhou: %s", part.id, label, e)
                failed[label] = str(e)[:200]
                new = old
            else:
                if label not in moved:
                    moved.append(label)
            self.db.kv_set(f"due:{p['id']}", new.isoformat() if new else "")
        if moved:
            for part in self._parts(c):  # relê: o banco pode ter mudado durante os awaits
                fresh = self.db.get(part.id)
                fresh.publish_at = at
                self.db.update(fresh)
        first = self._parts(c)[0]
        first = self.db.get(first.id)
        if first.record_message_id:
            await self._edit_record(first)
        lines = []
        if moved:
            names = " e ".join(moved)
            lines.append(f"🕒 Reagendado para {fmt_local(at)}: {names}." if at
                         else f"🚀 Publicando agora: {names}.")
        if failed:
            lines.append("❌ Continua no horário antigo: "
                         + "; ".join(f"{n} ({why})" for n, why in failed.items()))
        return "\n".join(lines)

    def _failures(self, c: Candidate) -> str:
        names = self.failed_platforms(c)
        if not names:  # ainda não publicado: mostra a última falha, se houver
            return c.reason or ""
        parts = []
        for name in names:
            err = next((e for e in (c.reason or "").split("; ") if e.startswith(f"{name}:")), "")
            parts.append(f"{PLATFORM_LABEL.get(name, name)}: {err.removeprefix(f'{name}:').strip()}")
        return "; ".join(parts)

    async def _move_to_record(self, group: list[Candidate], channel: str, note: str = "") -> None:
        """Posta o registro no canal de destino e só então apaga o(s) card(s) do
        #para-aprovar (nunca perde o clipe se o Discord falhar). Falha de Discord nunca
        desfaz a decisão: vira aviso no log e o card antigo fica."""
        first = group[0]
        old = [p.approval_message_id for p in group if p.approval_message_id]
        record_id = 0
        try:
            verdict = Verdict.model_validate_json(first.ai_json)
            origin = self._origin(first)
            if channel == "aprovados":
                embed = approved_record(first, verdict, [], origin,
                                         scheduled=self._scheduled(first))
            else:
                embed = rejected_record(first, verdict, note, origin)
            # o clipe ainda está AWAITING_APPROVAL no banco: o scheduler não o enxerga
            # (e não grava um snapshot velho por cima) enquanto o Discord responde
            record_id = await self.transport.post_record(channel, embed, first.id)
            if not record_id:
                log.warning("registro do clipe %s não postado em #%s: card mantido",
                            first.id, channel)
        except Exception as e:
            record_id = 0
            log.warning("registro do clipe %s não postado: %s", first.id, e)
        for p in group:  # UM update por parte: estado novo + id do registro juntos
            if record_id:
                p.record_message_id = record_id
                p.approval_message_id = None
            self.db.update(p)
        if not record_id:
            return
        for mid in old:
            try:
                await self.transport.delete_card(mid)
            except Exception as e:
                log.warning("card %s não apagado: %s", mid, e)

    async def _edit_record(self, c: Candidate) -> None:
        """O registro da série agrega todas as partes: linhas, falhas e 🔁 por parte."""
        parts = (self.db.series_parts(c.series_id) if c.series_id else []) or [c]
        multi = len(parts) > 1
        lines: list[str] = []
        failures: list[str] = []
        retry: list = []
        for p in parts:
            tag = f"Parte {p.part}: " if multi else ""
            if p.state is State.PUBLISHED:
                lines += [tag + ln for ln in self._publication_lines(p)]
            if (f := self._failures(p)):
                failures.append(tag + f)
            for name in self.failed_platforms(p):
                retry.append((p.id, name, p.part) if multi else name)
        first = parts[0]
        verdict = Verdict.model_validate_json(first.ai_json)
        embed = approved_record(first, verdict, lines, self._origin(first), "; ".join(failures),
                                scheduled=self._scheduled(first))
        movable = bool(self._pending(first))
        await self.transport.edit_record(
            "aprovados", c.record_message_id, embed, first.id,
            tuple(retry[:23]), delete_button=bool(lines),  # 25 botões no máximo
            reschedule_button=movable)

    async def on_status(self, c: Candidate) -> None:
        c = self.db.get(c.id) or c
        if c.record_message_id:
            if c.state is State.DISCARDED:
                return
            await self._edit_record(c)
            return
        if not c.approval_message_id:
            return
        verdict = Verdict.model_validate_json(c.ai_json)
        text = self.card_text(c, verdict) + "\n\n" + self.status_line(c)
        await self.transport.edit(c.approval_message_id, c.id, text,
                                  c.state is State.AWAITING_APPROVAL and c.part in (None, 1),
                                  tuple(self.failed_platforms(c)))

    def status_line(self, c: Candidate) -> str:
        if c.state is State.APPROVED:
            line = "✅ aprovado — na fila de publicação"
            if c.publish_at and (names := self._scheduling()):
                agreed = "agendados" if len(names) > 1 else "agendado"
                line += f" · 🕒 {' e '.join(names)} {agreed} para {fmt_local(c.publish_at)}"
            if c.reason:
                line += f" · última tentativa falhou: {c.reason}"
            return line
        if c.state is State.PUBLISHED:
            parts = []
            for p in self.db.publications_for(c.id):
                label = PLATFORM_LABEL.get(p["platform"], p["platform"])
                if p["url"]:
                    parts.append(f"{label} ✅ {p['url']}")
                elif self._via_zernio(p):
                    parts.append(f"{label} {self._zernio_status(c, p)}")
                elif p["platform"] == "tiktok":
                    parts.append(f"{label} 📥 rascunho/privado (abra o app do TikTok)")
                else:
                    parts.append(f"{label} 🔒 enviado (privado)")
            for name in self.failed_platforms(c):
                err = next((e for e in c.reason.split("; ") if e.startswith(f"{name}:")), "")
                parts.append(f"{PLATFORM_LABEL.get(name, name)} ❌ {err.removeprefix(f'{name}:').strip()}")
            line = "📤 publicado — " + " · ".join(parts)
            if c.series_id and c.part == 1 and any(
                    p["platform"] == "tiktok" and not p["url"] and not self._via_zernio(p)
                    for p in self.db.publications_for(c.id)):
                line += f"\n📌 TikTok: publique as partes do app na ordem {c.parts} → 1"
            return line
        if c.state is State.DISCARDED:
            why = (c.reason or "").removeprefix("descartado no Discord").removeprefix(": ")
            return "❌ descartado" + (f" — {why}" if why else "")
        if c.state is State.FAILED:
            return f"💥 falhou: {c.reason}"
        return ""

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.exception("aprovação: %s", e)
            await asyncio.sleep(15)
