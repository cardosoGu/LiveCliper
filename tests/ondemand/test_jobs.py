import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from liveclips.ai.evaluator import AIUnavailable
from liveclips.control.runtime import RuntimeSettings
from liveclips.core.config import load_settings
from liveclips.core.models import State
from liveclips.ondemand.ingest import VideoMeta
from liveclips.ondemand.jobs import OnDemandOps, OnDemandRunner
from liveclips.ondemand.topics import Topic
from liveclips.processing.transcribe import Transcript


class _Log(list):
    """Lista que também é chamável: o runner chama notifier.progress(...) e o teste lê a lista."""

    def __init__(self, shape):
        super().__init__()
        self.shape = shape

    async def __call__(self, job, *args):
        self.append((job["id"], *args))


class Notes:
    def __init__(self):
        self.progress, self.finished, self.cancelled = _Log("p"), _Log("f"), _Log("c")


def words(n=200):
    out, t = [], 0.0
    for i in range(n):
        out.append({"word": f"w{i}" + ("." if i % 5 == 4 else ""), "start": t, "end": t + 0.5})
        t += 0.6
    return out


def make(db, tmp_path, meta=None, topics_exc=None, calls=None, topic=None, ws=None,
         contexts=None):
    calls = calls if calls is not None else []
    contexts = contexts if contexts is not None else []

    async def probe(url):
        calls.append("probe")
        return meta or VideoMeta(url, "Podpah #1", "Podpah", "youtube", 600.0, False, None, "x",
                                  "Podpah")

    async def download_audio(url, dest, start=None, end=None, live=False, http=None):
        calls.append(("audio", start, end, live))
        dest.write_bytes(b"a")
        return dest

    async def download_section(url, s, e, dest, live=False, http=None):
        calls.append(("section", s, e, live))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"v")
        return dest

    async def fetch_chat(url, work):
        return []

    async def transcribe(audio, key, http, work):
        calls.append("transcribe")
        return Transcript([{"start": 0, "end": 120, "text": "x"}], "pt", ws or words())

    async def rms(audio, work):
        return np.full(120, -30.0)

    async def topics(cfg, title, ws, peaks, instr, db=None, context=""):
        contexts.append(context)
        calls.append("topics")
        if topics_exc:
            raise topics_exc
        return [topic or Topic(peak=40.0, start=30.0, end=60.0, why="boa")]

    async def probe_dims(path):
        return 1920, 1080

    ops = OnDemandOps(probe, download_audio, download_section, fetch_chat, transcribe, rms,
                      topics, probe_dims)
    notes = Notes()
    r = OnDemandRunner(db, load_settings({}), None, tmp_path / "jobs", tmp_path / "media",
                       notes, ops)
    return r, notes, calls


async def test_happy_path_creates_ready_candidates(db, tmp_path):
    r, notes, calls = make(db, tmp_path)
    jid = r.enqueue("https://youtu.be/x", "foca", 1, 2)
    await r.process(db.get_job(jid))
    job = db.get_job(jid)
    assert job["state"] == "evaluating" and job["title"] == "Podpah #1"
    [c] = db.job_candidates(jid)
    assert c.state is State.DETECTED and c.source == "ondemand" and c.rank == 1000.0
    assert c.platform == "youtube" and c.channel == "Podpah"
    assert c.start_s <= 34.0 and c.end_s >= 43.0
    assert (c.series_id, c.part, c.parts) == (None, None, None)
    raw = Path(c.raw_path)
    assert raw.parent.name == str(c.id) and raw.exists()
    assert (raw.parent / "subs.ass").exists() and c.transcript
    assert any("recortando" in t for _, t in notes.progress)


async def test_candidate_credit_uses_handle_or_honest_fallback(db, tmp_path):
    named = VideoMeta("u", "Ep", "Inteligência Ltda", "youtube", 600.0, False, None, "x", "Podpah")
    r, _, _ = make(db, tmp_path, meta=named)
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    assert (c.platform, c.channel) == ("youtube", "Podpah")
    unknown = VideoMeta("u", "Ep", "Inteligência Ltda", "youtube", 600.0, False, None, "x")
    r2, _, _ = make(db, tmp_path / "b", meta=unknown)
    jid2 = r2.enqueue("u", "", None, None)
    await r2.process(db.get_job(jid2))
    [c2] = db.job_candidates(jid2)
    assert (c2.platform, c2.channel) == ("outro", "youtube.com")
    other = VideoMeta("u", "Ep", "X", "outro", 600.0, False, None, "x", "vimeo.com")
    r3, _, _ = make(db, tmp_path / "c", meta=other)
    jid3 = r3.enqueue("u", "", None, None)
    await r3.process(db.get_job(jid3))
    [c3] = db.job_candidates(jid3)
    assert (c3.platform, c3.channel) == ("outro", "vimeo.com")


async def test_candidate_keeps_channel_display_name_even_without_credit_hint(db, tmp_path):
    nohandle = VideoMeta("u", "Ep", "El Gato", "youtube", 600.0, False, None, "x", "")
    r, _, _ = make(db, tmp_path, meta=nohandle)
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    assert c.channel == "youtube.com"  # o crédito não inventa um handle
    assert c.channel_name == "El Gato"  # mas o nome fica para achar o streamer cadastrado


async def test_bad_ai_answer_fails_the_job_instead_of_waiting(db, tmp_path):
    from liveclips.ai.evaluator import AIBadAnswer
    r, notes, calls = make(db, tmp_path, topics_exc=AIBadAnswer("json quebrado"))
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    job = db.get_job(jid)
    assert job["state"] == "failed"  # não vai para waiting_ai: repetir daria o mesmo erro
    assert not db.jobs_in(["waiting_ai"])
    assert notes.finished[-1][1] is False and "resposta" in notes.finished[-1][2]


async def test_steps_are_cached_between_runs(db, tmp_path):
    r, notes, calls = make(db, tmp_path, topics_exc=AIUnavailable("429"))
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert db.get_job(jid)["state"] == "waiting_ai"
    calls.clear()
    r.ops.topics = make(db, tmp_path)[0].ops.topics  # a IA voltou
    db.update_job(jid, state="queued")
    await r.process(db.get_job(jid))
    assert "probe" not in calls and "transcribe" not in calls
    assert not any(isinstance(c, tuple) and c[0] == "audio" for c in calls)
    assert db.get_job(jid)["state"] == "evaluating"


async def test_groq_busy_waits_and_keeps_files(db, tmp_path):
    from liveclips.ondemand.longtranscribe import TranscriptionBusy
    r, notes, _ = make(db, tmp_path)

    async def busy(audio, key, http, work):
        raise TranscriptionBusy("429")

    r.ops.transcribe = busy
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert db.get_job(jid)["state"] == "waiting_ai"
    assert (tmp_path / "jobs" / str(jid) / "audio.mp3").exists()
    assert "Groq" in notes.progress[-1][1]


async def test_too_long_recorded_video_is_cut_to_a_window(db, tmp_path):
    long = VideoMeta("u", "Longo", "c", "youtube", 5 * 3600.0, False, None, "x")
    r2, notes2, _ = make(db, tmp_path, meta=long)
    jid2 = r2.enqueue("u", "", None, None)
    await r2.process(db.get_job(jid2))
    assert db.get_job(jid2)["state"] != "failed"
    assert any("só 4 h" in p[1] for p in notes2.progress)


async def test_youtube_live_is_cut_from_start_until_now(db, tmp_path):
    live = VideoMeta("u", "Live", "c", "youtube", 0.0, True, None, "x", "c", live_start=1000.0)
    r, notes, calls = make(db, tmp_path, meta=live)
    r.now_fn = lambda: datetime.fromtimestamp(1000.0 + 120.0, tz=timezone.utc)
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert db.get_job(jid)["state"] == "evaluating"
    assert any("do início até agora" in t for _, t in notes.progress)
    audio_call = next(c for c in calls if isinstance(c, tuple) and c[0] == "audio")
    assert audio_call[1:] == (0, 120.0, True)  # start, end, live
    [c] = db.job_candidates(jid)
    section = next(x for x in calls if isinstance(x, tuple) and x[0] == "section")
    assert section[3] is True  # o trecho também usa --live-from-start


async def test_live_window_offsets_cuts_to_absolute_time(db, tmp_path):
    live = VideoMeta("u", "Live", "c", "youtube", 0.0, True, None, "x", "c", live_start=0.0)
    r, notes, calls = make(db, tmp_path, meta=live)
    r.cfg = load_settings({"ONDEMAND_MAX_HOURS": "0.02"})  # 72 s: janela [48, 120]
    r.now_fn = lambda: datetime.fromtimestamp(120.0, tz=timezone.utc)
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    assert c.start_s >= 48.0  # o tempo relativo da janela voltou a ser absoluto
    section = next(x for x in calls if isinstance(x, tuple) and x[0] == "section")
    assert section[1] == c.start_s and section[2] == c.end_s  # download usa tempo absoluto
    assert c.clip_id == f"ondemand:{jid}:{int(c.start_s * 10)}"


async def test_twitch_live_from_zero_still_bounds_the_download(db, tmp_path):
    live = VideoMeta("u", "Live", "gaules", "twitch", 0.0, True, None, "x", "gaules")

    class FakeTwitch:
        async def get_user(self, login):
            return {"id": "1"}

        async def get_live_vod(self, uid):
            return {"id": "9", "duration": "0h2m0s", "created_at": "2026-11-19T00:00:00Z"}

    r, notes, calls = make(db, tmp_path, meta=live)
    r.twitch = FakeTwitch()
    r.now_fn = lambda: datetime.fromtimestamp(1000.0, tz=timezone.utc)
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    audio_call = next(c for c in calls if isinstance(c, tuple) and c[0] == "audio")
    assert audio_call[1:3] == (0, 120.0)


async def test_check_evaluating_closes_job_with_summary(db, tmp_path):
    r, notes, _ = make(db, tmp_path)
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    await r.check_evaluating()
    assert db.get_job(jid)["state"] == "evaluating"  # ainda não avaliado
    c.state = State.AWAITING_APPROVAL
    db.update(c)
    await r.check_evaluating()
    assert db.get_job(jid)["state"] == "done"
    assert notes.finished[-1][1] is True and "1 corte" in notes.finished[-1][2]


async def test_status_line_and_queue_position(db, tmp_path):
    r, _, _ = make(db, tmp_path)
    assert r.status_line() == "🔗 Sob demanda: livre"
    a = r.enqueue("u1", "", None, None)
    b = r.enqueue("u2", "", None, None)
    assert (r.queue_position(a), r.queue_position(b)) == (1, 2)
    db.update_job(a, state="running", title="Podpah", progress="transcrevendo…")
    assert r.status_line() == '🔗 Sob demanda: processando "Podpah" (transcrevendo…) · 1 na fila'


async def test_orphan_cut_is_retried_and_reused(db, tmp_path):
    r, notes, calls = make(db, tmp_path)
    good = r.ops.download_section

    async def boom(url, s, e, dest, live=False, http=None):
        raise RuntimeError("download caiu")

    r.ops.download_section = boom
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    job = db.get_job(jid)
    assert job["state"] == "failed" and "não consegui recortar" in notes.finished[-1][2]
    [orphan] = db.job_candidates(jid)
    assert orphan.state is State.FAILED and orphan.reason == "recortando (sob demanda)"

    r.ops.download_section = good
    db.update_job(jid, state="queued")
    await r.process(db.get_job(jid))
    assert db.get_job(jid)["state"] == "evaluating"
    [c] = db.job_candidates(jid)
    assert c.id == orphan.id and c.state is State.DETECTED
    assert Path(c.raw_path).exists() and (Path(c.raw_path).parent / "subs.ass").exists()


async def test_summary_counts_failed_cuts(db, tmp_path):
    from liveclips.core.models import Candidate
    from liveclips.core.timeutil import utcnow

    r, notes, _ = make(db, tmp_path)
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    c.state = State.AWAITING_APPROVAL
    db.update(c)
    db.insert_candidate(Candidate(platform="youtube", source="ondemand", clip_id="ondemand:x:1",
                                  clip_url="u", channel="c", created_at=utcnow(), duration=10,
                                  title="t", rank=1000.0, state=State.FAILED, reason="x",
                                  job_id=jid, start_s=1.0, end_s=11.0))
    await r.check_evaluating()
    assert db.get_job(jid)["state"] == "done"
    text = notes.finished[-1][2]
    assert "1 corte" in text and "1 falharam" in text


async def test_status_line_shows_jobs_waiting_for_ai(db, tmp_path):
    r, _, _ = make(db, tmp_path)
    a = r.enqueue("u1", "", None, None)
    db.update_job(a, state="waiting_ai")
    assert r.status_line() == "🔗 Sob demanda: 1 aguardando a IA"


async def test_unknown_duration_is_refused(db, tmp_path):
    zero = VideoMeta("u", "Sem duração", "c", "youtube", 0.0, False, None, "x", "c")
    r, notes, _ = make(db, tmp_path, meta=zero)
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert db.get_job(jid)["state"] == "failed"
    assert "duração" in notes.finished[-1][2]


async def test_age_restricted_video_gets_a_clear_message(db, tmp_path):
    from liveclips.processing.ffmpeg import MediaError

    r, notes, _ = make(db, tmp_path)

    async def probe(url):
        raise MediaError("yt-dlp falhou (1): ERROR: [youtube] x: Sign in to confirm your age.")

    r.ops.probe = probe
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert db.get_job(jid)["state"] == "failed"
    assert "restrição de idade" in notes.finished[-1][2]


async def test_long_topic_becomes_a_series_of_parts(db, tmp_path):
    # as palavras falsas só vão até ~120 s: o assunto de ~105 s cabe nelas
    r, notes, _ = make(db, tmp_path, topic=Topic(peak=60.0, start=10.0, end=115.0, why="longo", story=True))
    jid = r.enqueue("https://youtu.be/x", "", 1, 2)
    await r.process(db.get_job(jid))
    cands = sorted(db.job_candidates(jid), key=lambda c: c.part)
    assert len(cands) == 2
    assert cands[0].series_id and cands[0].series_id == cands[1].series_id
    assert [c.part for c in cands] == [1, 2] and all(c.parts == 2 for c in cands)
    assert all(c.state is State.DETECTED for c in cands)
    assert cands[0].end_s <= cands[1].start_s
    assert any("recortando 2/2" in t for _, t in notes.progress)


async def test_series_parts_are_released_together_only_when_all_cut(db, tmp_path):
    r, notes, calls = make(db, tmp_path,
                           topic=Topic(peak=60.0, start=10.0, end=115.0, why="longo", story=True))
    states_at_cut = []
    orig = r.ops.download_section

    async def spy(*a, **k):
        states_at_cut.append(sorted(c.state.value for c in db.job_candidates(1)))
        return await orig(*a, **k)

    r.ops.download_section = spy
    jid = r.enqueue("https://youtu.be/x", "", 1, 2)
    await r.process(db.get_job(jid))
    # durante os dois downloads nenhuma parte estava liberada
    assert len(states_at_cut) == 2
    assert all(s == ["failed", "failed"] for s in states_at_cut)
    assert all(c.state is State.DETECTED for c in db.job_candidates(jid))


async def test_series_with_failed_part_is_not_released(db, tmp_path):
    from liveclips.ondemand.jobs import CUTTING_REASON
    r, notes, calls = make(db, tmp_path,
                           topic=Topic(peak=60.0, start=10.0, end=115.0, why="longo", story=True))
    orig = r.ops.download_section
    n = {"i": 0}

    async def flaky(*a, **k):
        n["i"] += 1
        if n["i"] == 2:
            raise RuntimeError("erro de download")
        return await orig(*a, **k)

    r.ops.download_section = flaky
    jid = r.enqueue("https://youtu.be/x", "", 1, 2)
    await r.process(db.get_job(jid))
    cands = db.job_candidates(jid)
    assert len(cands) == 2
    assert all(c.state is State.FAILED and c.reason == CUTTING_REASON for c in cands)
    job = db.get_job(jid)
    assert job["state"] == "failed" and "não consegui recortar" in notes.finished[-1][2]


async def test_cancel_kills_the_running_job(db, tmp_path):
    import asyncio

    r, notes, calls = make(db, tmp_path)
    started = asyncio.Event()

    async def stuck_audio(url, dest, start=None, end=None, live=False, http=None):
        started.set()
        await asyncio.sleep(3600)  # download que nunca termina

    r.ops.download_audio = stuck_audio
    jid = r.enqueue("u", "", None, None)
    job = db.next_job()
    run = asyncio.create_task(r._run_job(job))
    await asyncio.wait_for(started.wait(), 5)
    assert db.get_job(jid)["state"] == "running"
    assert "Cancelando" in r.request_cancel(jid)
    await asyncio.wait_for(run, 10)  # a tarefa foi morta, não esperou o download
    await r.sweep_cancelled()
    assert db.get_job(jid)["state"] == "cancelled"
    assert [n[0] for n in notes.cancelled] == [jid]
    assert not (tmp_path / "jobs" / str(jid)).exists()


async def test_cancel_queued_job_and_discard_its_cuts(db, tmp_path):
    r, notes, calls = make(db, tmp_path)
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))  # deixa um corte DETECTED
    db.update_job(jid, state="evaluating")
    r.request_cancel(jid)
    await r.sweep_cancelled()
    [c] = db.job_candidates(jid)
    assert c.state is State.DISCARDED and c.raw_path is None
    assert db.next_job() is None
    assert "terminou" in r.request_cancel(jid) or "já" in r.request_cancel(jid)


def _words_with_gap(*ranges):
    out = []
    for a, b in ranges:
        t, i = a, 0
        while t < b:
            out.append({"word": f"w{len(out)}" + ("." if i % 5 == 4 else ""),
                        "start": t, "end": t + 0.5})
            t, i = t + 0.6, i + 1
    return out


async def test_topic_with_speech_gap_at_start_falls_back_to_loose_snap(db, tmp_path):
    ws = _words_with_gap((0, 25), (36, 120))  # silêncio logo onde o tópico começa
    r, _, _ = make(db, tmp_path, ws=ws, topic=Topic(peak=40.0, start=30.0, end=50.0, why="boa"))
    jid = r.enqueue("https://youtu.be/x", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    assert c.start_s < 30.0 and c.end_s > 45.0


async def test_topic_dropped_when_both_snaps_fail_is_logged(db, tmp_path, caplog):
    import logging
    ws = _words_with_gap((0, 3))  # quase sem fala: nenhuma borda possível
    r, _, _ = make(db, tmp_path, ws=ws, topic=Topic(peak=40.0, start=30.0, end=50.0, why="boa"))
    jid = r.enqueue("https://youtu.be/x", "", None, None)
    with caplog.at_level(logging.INFO, logger="liveclips.ondemand.jobs"):
        await r.process(db.get_job(jid))
    assert db.job_candidates(jid) == []
    assert any("descartado no snap" in rec.getMessage() for rec in caplog.records)


async def test_topics_receive_channel_context_for_registered_streamer(db, tmp_path):
    db.add_streamer(name="Podpah", handles="podpah", humor="o chat zoa o convidado")
    contexts = []
    r, _, _ = make(db, tmp_path, contexts=contexts)
    jid = r.enqueue("https://youtu.be/x", "", None, None)
    await r.process(db.get_job(jid))
    assert contexts and any("CONTEXTO DO CANAL" in c for c in contexts)


async def test_topics_without_registered_streamer_get_empty_context(db, tmp_path):
    contexts = []
    r, _, _ = make(db, tmp_path, contexts=contexts)
    jid = r.enqueue("https://youtu.be/x", "", None, None)
    await r.process(db.get_job(jid))
    assert contexts and all(c == "" for c in contexts)


async def test_editor_moves_the_cut_and_is_cached(db, tmp_path):
    r, notes, calls = make(db, tmp_path)
    seen = []

    async def fake_edit(cfg, audio, words, start, end, why, rms, work, db=None, context=""):
        seen.append((start, end, why))
        return 31.2, 50.3

    r.ops.edit = fake_edit
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    assert (c.start_s, c.end_s) == (31.2, 50.3)
    assert seen and seen[0][2] == "boa" and seen[0][0] <= 30.0 and seen[0][1] >= 60.0
    assert any("ouvindo" in t for _, t in notes.progress)
    # rodar de novo (reinício) não chama o editor outra vez
    db.update_job(jid, state="queued")
    await r.process(db.get_job(jid))
    assert len(seen) == 1


async def test_editor_failure_keeps_the_text_cut(db, tmp_path):
    r, _, _ = make(db, tmp_path)

    async def fails(*a, **k):
        return None

    r.ops.edit = fails
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    assert c.start_s <= 34.0 and c.end_s >= 43.0  # o mesmo corte de sempre


async def test_editor_failure_is_cached_so_restart_is_deterministic(db, tmp_path):
    r, _, _ = make(db, tmp_path)
    calls = []

    async def fails(*a, **k):
        calls.append(1)
        return None

    r.ops.edit = fails
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c1] = db.job_candidates(jid)

    async def other(*a, **k):
        calls.append(2)
        return 10.0, 20.0

    r.ops.edit = other
    db.update_job(jid, state="queued")
    await r.process(db.get_job(jid))
    assert calls == [1]  # o editor não é chamado de novo
    [c2] = db.job_candidates(jid)
    assert (c2.clip_id, c2.start_s, c2.end_s) == (c1.clip_id, c1.start_s, c1.end_s)


async def test_corrupt_edits_json_is_treated_as_empty(db, tmp_path):
    r, _, _ = make(db, tmp_path)

    async def fake_edit(*a, **k):
        return 31.2, 50.3

    r.ops.edit = fake_edit
    jid = r.enqueue("u", "", None, None)
    work = tmp_path / "jobs" / str(jid)
    work.mkdir(parents=True)
    (work / "edits.json").write_text("{nao eh json", encoding="utf-8")
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    assert (c.start_s, c.end_s) == (31.2, 50.3)


async def test_editor_progress_message_is_sent_once_per_job(db, tmp_path):
    r, notes, _ = make(db, tmp_path)
    inner = r.ops.topics

    async def two(cfg, title, ws, peaks, instr, db=None, context=""):
        return [Topic(peak=40.0, start=30.0, end=60.0, why="a"),
                Topic(peak=90.0, start=80.0, end=110.0, why="b")]

    r.ops.topics = two

    async def fake_edit(*a, **k):
        return None

    r.ops.edit = fake_edit
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert sum("ouvindo" in t for _, t in notes.progress) == 1


async def test_cancel_discards_reserve_cuts_too(db, tmp_path):
    r, notes, calls = make(db, tmp_path)
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    c.state = State.RESERVE
    db.update(c)
    db.update_job(jid, state="cancelling")
    await r.sweep_cancelled()
    [c] = db.job_candidates(jid)
    assert c.state is State.DISCARDED


async def test_story_topics_skip_the_editor(db, tmp_path):
    r, _, _ = make(db, tmp_path,
                   topic=Topic(peak=60.0, start=10.0, end=115.0, why="longo", story=True))
    called = []

    async def fake_edit(*a, **k):
        called.append(1)
        return 0.0, 30.0

    r.ops.edit = fake_edit
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert not called


def test_default_runner_turns_the_editor_on(db, tmp_path):
    from liveclips.ondemand import edit
    r = OnDemandRunner(db, load_settings({}), None, tmp_path / "j", tmp_path / "m", Notes())
    assert r.ops.edit is edit.refine_cut


def _reserve(db, jid, n_clips, series=None):
    from liveclips.core.models import Candidate
    from liveclips.core.timeutil import utcnow
    ids = []
    for k, score in enumerate(n_clips):
        c = Candidate(platform="youtube", source="ondemand", clip_id=f"ondemand:{jid}:{k}",
                      clip_url="u", channel="c", created_at=utcnow(), duration=20, title="t",
                      rank=1000.0, state=State.RESERVE, job_id=jid, start_s=k * 100.0,
                      end_s=k * 100.0 + 20, ai_score=score,
                      series_id=series if k in (0, 1) and series else None)
        ids.append(db.insert_candidate(c))
    return ids


async def test_check_evaluating_sends_only_the_best_and_keeps_a_reserve(db, tmp_path):
    r, notes, _ = make(db, tmp_path)
    jid = r.enqueue("u", "", None, None)
    db.update_job(jid, state="evaluating")
    _reserve(db, jid, [7.1, 9.3, 8.0, 7.5, 8.8, 7.3, 8.5])
    await r.check_evaluating()
    by_state = {}
    for c in db.job_candidates(jid):
        by_state.setdefault(c.state, []).append(c.ai_score)
    assert sorted(by_state[State.AWAITING_APPROVAL]) == [7.5, 8.0, 8.5, 8.8, 9.3]
    assert sorted(by_state[State.RESERVE]) == [7.1, 7.3]
    assert db.get_job(jid)["state"] == "done"
    text = notes.finished[-1][2]
    assert "5 corte(s)" in text and "2 na reserva" in text
    assert "indo para o #para-aprovar (renderizando, ~3 min cada)" in text
    assert "#aprovação" not in text
    assert "enviado(s)" not in text


async def test_series_counts_as_one_clip_in_the_ranking(db, tmp_path):
    r, _, _ = make(db, tmp_path)
    jid = r.enqueue("u", "", None, None)
    _reserve(db, jid, [9.0, 9.0, 8.0], series="s1")
    assert r.promote(jid, 1) == 1
    states = sorted((c.series_id or "", c.state.value) for c in db.job_candidates(jid))
    assert states == [("", "reserve"), ("s1", "awaiting_approval"), ("s1", "awaiting_approval")]


async def test_release_reserve_sends_the_next_best(db, tmp_path):
    r, _, _ = make(db, tmp_path)
    jid = r.enqueue("u", "", None, None)
    _reserve(db, jid, [7.0, 8.0])
    RuntimeSettings(db, r.cfg).set_top_n(1)
    assert "1 corte(s) da reserva" in r.release_reserve(jid)
    assert [c.ai_score for c in db.job_candidates(jid)
            if c.state is State.AWAITING_APPROVAL] == [8.0]
    r.release_reserve(jid)
    assert "vazia" in r.release_reserve(jid)


async def test_editor_summary_is_sent_once_per_job(db, tmp_path):
    r, notes, calls = make(db, tmp_path)
    sent = []

    async def notice(level, title, text):
        sent.append((level, title, text))

    r.notice = notice

    async def fails(*a, **k):
        return None

    r.ops.edit = fails
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert len(sent) == 1
    level, title, text = sent[0]
    assert level == "warn" and f"Job #{jid}" in title
    assert "não ajustou 1 de 1 corte(s)" in text and "corte de texto" in text


async def test_no_summary_when_the_editor_worked(db, tmp_path):
    r, notes, calls = make(db, tmp_path)
    sent = []

    async def notice(level, title, text):
        sent.append(text)

    r.notice = notice

    async def fine(cfg, audio, words, start, end, why, rms, work, db=None, context=""):
        return 31.2, 50.3

    r.ops.edit = fine
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert sent == []


async def test_summary_failure_does_not_fail_the_job(db, tmp_path):
    r, notes, calls = make(db, tmp_path)

    async def boom(level, title, text):
        raise RuntimeError("Discord fora")

    r.notice = boom

    async def fails(*a, **k):
        return None

    r.ops.edit = fails
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert db.get_job(jid)["state"] == "evaluating"
