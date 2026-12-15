from datetime import datetime, timedelta, timezone

from liveclips.ai.verdict import Verdict
from liveclips.control.runtime import RuntimeSettings
from liveclips.core.config import load_settings
from liveclips.core.models import State
from liveclips.publishing.platforms import PostResult
from liveclips.publishing.scheduler import Scheduler
from tests.factories import make_candidate

V = Verdict(score=8, safe=True, reason="r", title="T", caption="c", hashtags=["#a"])
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
AT = NOW + timedelta(hours=3)


class Pub:
    name = "tiktok"
    needs_public_url = False

    def __init__(self, schedules=True, confirms=True):
        if schedules:
            self.schedules = True
        self.confirms = confirms
        self.jobs = []

    async def publish(self, job):
        self.jobs.append(job)
        return PostResult("tiktok", "zernio:p", "",
                          scheduled_at=job.publish_at if self.confirms else None)


class Notes:
    def __init__(self):
        self.errors = []

    async def post_published(self, c, verdict, results, errors):
        self.errors.append(errors)

    async def alert(self, text):
        pass


def scheduler(db, pub):
    cfg = load_settings({})

    async def render(*a, **k):
        raise AssertionError("o vídeo já está renderizado")

    async def nosleep(_):
        return None

    return Scheduler(db, cfg, [pub], None, Notes(), RuntimeSettings(db, cfg),
                     now_fn=lambda: NOW, render_fn=render, sleep=nosleep)


def approved(db, tmp_path, **kw):
    final = tmp_path / kw.get("clip_id", "x") / "final.mp4"
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_bytes(b"v")
    c = make_candidate(state=State.APPROVED, ai_json=V.model_dump_json(),
                       vertical_path=str(final), publish_at=AT, **kw)
    db.insert_candidate(c)
    return c


async def test_unconfirmed_tiktok_schedule_is_reported(db, tmp_path):
    s = scheduler(db, Pub(confirms=False))
    c = approved(db, tmp_path)
    await s.tick()
    assert db.get(c.id).reason == ("o TikTok publicou na hora "
                                   "(o horário agendado já tinha passado)")


async def test_draft_tiktok_does_not_report_a_schedule(db, tmp_path):
    s = scheduler(db, Pub(schedules=False, confirms=False))
    c = approved(db, tmp_path)
    await s.tick()
    assert db.get(c.id).reason is None


async def test_scheduled_series_keeps_the_order_on_the_profile(db, tmp_path):
    pub = Pub()
    s = scheduler(db, pub)
    for n in (1, 2):
        approved(db, tmp_path, clip_id=f"p{n}", series_id="s1", part=n, parts=2)
    await s.tick()
    assert [j.publish_at for j in pub.jobs] == [AT, AT + timedelta(seconds=120)]  # 2, depois 1


async def test_series_on_other_platforms_keeps_the_same_time(db, tmp_path):
    pub = Pub(schedules=False)
    s = scheduler(db, pub)
    for n in (1, 2):
        approved(db, tmp_path, clip_id=f"p{n}", series_id="s1", part=n, parts=2)
    await s.tick()
    assert [j.publish_at for j in pub.jobs] == [AT, AT]


async def test_retry_of_a_scheduled_post_says_when_it_goes_out(db, tmp_path):
    s = scheduler(db, Pub())
    c = approved(db, tmp_path)
    c.state = State.PUBLISHED
    db.update(c)
    msg = await s.publish_to(db.get(c.id), "tiktok")
    assert msg == "🔁 tiktok: agendado para 15/12 12:00"  # 15:00 UTC em São Paulo
