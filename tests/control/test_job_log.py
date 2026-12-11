from datetime import datetime, timezone

from factories import make_candidate
from liveclips.control.job_log import (RESERVE_JOB_PREFIX, CompositeJobNotifier,
                                       JobLogNotifier, reserve_units)
from liveclips.core.models import State

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


class FakeMonitor:
    def __init__(self):
        self.posts, self.edits, self.notices = [], [], []
        self.fail_edit = False
        self.next_id = 900

    async def post_embed(self, channel, embed, buttons=None):
        self.next_id += 1
        self.posts.append((channel, embed, buttons))
        return self.next_id

    async def edit_embed(self, channel, message_id, embed, buttons=None):
        if self.fail_edit:
            return False
        self.edits.append((channel, message_id, embed, buttons))
        return True

    async def notice(self, level, title, text, channel="alertas", buttons=None):
        self.notices.append((level, title, text, channel))


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def make(db):
    mon, clock = FakeMonitor(), Clock()
    n = JobLogNotifier(db, mon, now_fn=lambda: NOW, clock=clock)
    jid = db.create_job("https://youtu.be/x", "", 1, 2)
    db.update_job(jid, title="Live do Fulano")
    return n, mon, clock, jid


async def test_first_progress_posts_the_card_and_saves_its_id(db):
    n, mon, clock, jid = make(db)
    await n.progress(db.get_job(jid), "📥 baixando…")
    [(channel, embed, buttons)] = mon.posts
    assert channel == "jobs" and embed.color == 0x3498DB and buttons is None
    assert db.get_job(jid)["log_message_id"] == 901


async def test_next_progress_edits_the_same_card(db):
    n, mon, clock, jid = make(db)
    await n.progress(db.get_job(jid), "📥 baixando…")
    clock.t = 10
    await n.progress(db.get_job(jid), "✂️ recortando 1/3…")
    assert len(mon.posts) == 1 and mon.edits[0][1] == 901
    assert "recortando" in str(mon.edits[0][2].fields)


async def test_progress_is_throttled_and_deduped(db):
    n, mon, clock, jid = make(db)
    db.update_job(jid, step="topics", state="running")
    await n.progress(db.get_job(jid), "a")
    clock.t = 1
    await n.progress(db.get_job(jid), "b")  # mesma step, menos de 3 s depois: pula
    clock.t = 10
    await n.progress(db.get_job(jid), "b")
    await n.progress(db.get_job(jid), "b")  # mesmo texto: pula
    assert len(mon.edits) == 1


async def test_step_change_or_waiting_state_bypasses_the_throttle(db):
    n, mon, clock, jid = make(db)
    db.update_job(jid, step="topics", state="running")
    await n.progress(db.get_job(jid), "a IA está escolhendo os momentos")
    clock.t = 1
    db.update_job(jid, step="ai", state="waiting_ai")
    await n.progress(db.get_job(jid), "⏸️ aguardando a IA")
    assert len(mon.edits) == 1 and "aguardando" in str(mon.edits[0][2].fields)


async def test_card_failure_does_not_block_the_final_notices(db):
    n, mon, clock, jid = make(db)

    def boom(job_id):
        raise RuntimeError("banco fora")

    db.get_job = boom
    await n.finished({"id": jid, "url": "u", "title": "T"}, False, "falhou")
    assert [x[3] for x in mon.notices] == ["jobs", "alertas"]
    mon.notices.clear()
    await n.cancelled({"id": jid, "url": "u", "title": "T"})
    assert [x[3] for x in mon.notices] == ["jobs"]


async def test_edit_failure_posts_a_new_card(db):
    n, mon, clock, jid = make(db)
    await n.progress(db.get_job(jid), "a")
    mon.fail_edit = True
    clock.t = 10
    await n.progress(db.get_job(jid), "b")
    assert len(mon.posts) == 2 and db.get_job(jid)["log_message_id"] == 902


async def test_finished_ok_makes_the_card_green_with_reserve_button_and_new_message(db):
    n, mon, clock, jid = make(db)
    for i in range(2):
        db.insert_candidate(make_candidate(clip_id=f"c{i}", job_id=jid, state=State.RESERVE))
    await n.progress(db.get_job(jid), "a")
    clock.t = 0.5  # o fim nunca é cortado pelo limite de frequência
    await n.finished(db.get_job(jid), True, "5 corte(s) indo para o #para-aprovar")
    channel, mid, embed, buttons = mon.edits[-1]
    assert embed.color == 0x2ECC71 and "5 corte(s)" in str(embed.fields)
    assert buttons == [("📦 Ver reserva (2)", f"{RESERVE_JOB_PREFIX}{jid}")]
    level, title, text, ch = mon.notices[-1]
    assert (level, ch) == ("ok", "jobs") and "Live do Fulano" in title and "5 corte(s)" in text


async def test_finished_failure_is_red_and_also_alerts(db):
    n, mon, clock, jid = make(db)
    await n.finished(db.get_job(jid), False, "nenhum corte ficou pronto (2 falharam)")
    assert mon.posts[-1][1].color == 0xE74C3C
    assert [x[3] for x in mon.notices] == ["jobs", "alertas"]
    assert mon.notices[0][0] == "error" and mon.notices[1][0] == "error"


async def test_cancelled_is_gray_with_a_message(db):
    n, mon, clock, jid = make(db)
    await n.cancelled(db.get_job(jid))
    assert mon.posts[-1][1].color == 0x95A5A6
    assert mon.notices[-1][0] == "off" and mon.notices[-1][3] == "jobs"


async def test_reserve_count_failure_does_not_drop_the_final_card(db):
    n, mon, clock, jid = make(db)

    def boom(job_id):
        raise RuntimeError("banco fora")

    db.job_candidates = boom
    await n.finished(db.get_job(jid), True, "pronto")
    assert mon.posts[-1][2] is None and mon.notices


def test_reserve_units_counts_series_once(db):
    jid = db.create_job("u", "", None, None)
    for i, sid in enumerate(("s1", "s1", None)):
        db.insert_candidate(make_candidate(clip_id=f"c{i}", job_id=jid, series_id=sid,
                                           state=State.RESERVE))
    assert reserve_units(db, jid) == 2


async def test_composite_isolates_failures():
    calls = []

    class Bad:
        async def progress(self, job, text):
            raise RuntimeError("x")

    class Good:
        async def progress(self, job, text):
            calls.append(text)

    await CompositeJobNotifier(Bad(), Good()).progress({"id": 1}, "oi")
    assert calls == ["oi"]
