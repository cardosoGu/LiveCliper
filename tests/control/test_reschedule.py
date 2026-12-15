from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from liveclips.control.approval import parse_custom_id
from liveclips.control.discord_bot import ApproveModal, RescheduleModal
from liveclips.control.schedule import ScheduleError, day_options, picked_schedule
from liveclips.core.models import State
from liveclips.publishing.scheduler import unscheduled_note
from tests.control.test_approval import awaiting, make_desk

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)  # 09:00 em São Paulo
AT = datetime(2026, 12, 16, 21, 0, tzinfo=timezone.utc)  # 16/12 18:00
NEW = datetime(2026, 12, 17, 23, 5, tzinfo=timezone.utc)  # 17/12 20:05


# --- listas de dia e hora ---------------------------------------------------
def test_day_options_start_with_now_today_and_tomorrow():
    options = day_options(NOW)
    assert len(options) == 25
    assert options[:3] == [("Agora", "now"), ("Hoje (15/12)", "15/12/2026"),
                           ("Amanhã (16/12)", "16/12/2026")]
    assert options[3] == ("Qui 17/12", "17/12/2026")


def test_picked_day_and_time_become_utc():
    assert picked_schedule("16/12/2026", "18", "00", NOW) == AT
    assert picked_schedule("16/12/2026", "18", "", NOW) == AT  # sem minuto: :00


def test_now_without_time_publishes_now():
    assert picked_schedule("now", "", "", NOW) is None


def test_now_with_a_chosen_time_is_refused_on_approval():
    with pytest.raises(ScheduleError, match="escolha o dia"):
        picked_schedule("now", "18", "", NOW)
    assert picked_schedule("now", "18", "00", NOW, now_wins=True) is None


def test_day_without_hour_and_past_time_are_refused():
    with pytest.raises(ScheduleError, match="Escolha a hora"):
        picked_schedule("16/12/2026", "", "", NOW)
    with pytest.raises(ScheduleError, match="já passou"):
        picked_schedule("15/12/2026", "08", "00", NOW)


# --- reagendar --------------------------------------------------------------
class Platforms:
    def __init__(self, fail=()):
        self.calls, self.fail = [], fail

    async def __call__(self, platform, post_id, at):
        if platform in self.fail:
            raise RuntimeError("recusado")
        self.calls.append((platform, post_id, at))


async def scheduled(db, tmp_path, fail=(), parts=None):
    desk, t, _ = make_desk(db, tmp_path)
    desk.youtube_schedules = desk.tiktok_zernio = True
    desk.now_fn = lambda: NOW
    desk.reschedule_post = platforms = Platforms(fail)
    extra = [dict(series_id="s1", part=n, parts=parts, clip_id=f"p{n}")
             for n in range(1, parts + 1)] if parts else [{}]
    cands = [awaiting(db, **kw) for kw in extra]
    await desk.tick()
    await desk.handle("approve", cands[0].id, schedule=AT)
    for c in cands:
        got = db.get(c.id)
        got.state = State.PUBLISHED
        db.update(got)
        db.record_publication(c.id, "youtube", f"y{c.id}", f"https://youtu.be/{c.id}", NOW)
        db.record_publication(c.id, "tiktok", f"zernio:t{c.id}", "", NOW)
        await desk.on_status(got)
    return desk, t, platforms, cands


def fields(t):
    return str(t.record_edits[-1][2].fields)


async def test_button_appears_only_while_something_is_scheduled(db, tmp_path):
    desk, t, _, [c] = await scheduled(db, tmp_path)
    assert t.reschedule_buttons[-1] is True
    desk.now_fn = lambda: AT + timedelta(minutes=1)
    await desk.on_status(db.get(c.id))
    assert t.reschedule_buttons[-1] is False


async def test_new_time_goes_to_both_platforms_and_to_the_record(db, tmp_path):
    desk, t, platforms, [c] = await scheduled(db, tmp_path)
    msg = await desk.reschedule(c.id, NEW)
    assert platforms.calls == [("youtube", f"y{c.id}", NEW), ("tiktok", f"zernio:t{c.id}", NEW)]
    assert msg == "🕒 Reagendado para 17/12 20:05: Shorts e TikTok."
    assert db.get(c.id).publish_at == NEW
    assert fields(t).count("agendado para 17/12 20:05") == 2
    assert t.reschedule_buttons[-1] is True
    assert desk.current_schedule(c.id) == NEW


async def test_publish_now(db, tmp_path):
    desk, t, platforms, [c] = await scheduled(db, tmp_path)
    msg = await desk.reschedule(c.id, None)
    assert [call[2] for call in platforms.calls] == [None, None]
    assert msg == "🚀 Publicando agora: Shorts e TikTok."
    assert db.get(c.id).publish_at is None
    assert "agendado" not in fields(t) and "enviado pelo Zernio" in fields(t)
    assert t.reschedule_buttons[-1] is False


async def test_refused_platform_keeps_the_old_time(db, tmp_path):
    desk, t, _, [c] = await scheduled(db, tmp_path, fail=("tiktok",))
    msg = await desk.reschedule(c.id, NEW)
    assert msg == ("🕒 Reagendado para 17/12 20:05: Shorts.\n"
                   "❌ Continua no horário antigo: TikTok (recusado)")
    assert "Shorts 🕒 agendado para 17/12 20:05" in fields(t)
    assert "TikTok 🕒 agendado para 16/12 18:00" in fields(t)


async def test_refused_platform_keeps_the_old_time_when_publishing_now(db, tmp_path):
    desk, t, _, [c] = await scheduled(db, tmp_path, fail=("youtube",))
    await desk.reschedule(c.id, None)
    assert "Shorts 🕒 agendado para 16/12 18:00" in fields(t)
    assert "TikTok ✅ enviado pelo Zernio" in fields(t)
    assert t.reschedule_buttons[-1] is True


async def test_nothing_changes_when_every_platform_refuses(db, tmp_path):
    desk, _, _, [c] = await scheduled(db, tmp_path, fail=("youtube", "tiktok"))
    msg = await desk.reschedule(c.id, NEW)
    assert msg.startswith("❌ Continua no horário antigo") and db.get(c.id).publish_at == AT


async def test_series_keeps_the_tiktok_order(db, tmp_path):
    desk, _, platforms, [p1, p2] = await scheduled(db, tmp_path, parts=2)
    await desk.reschedule(p1.id, NEW)
    times = {post: at for _, post, at in platforms.calls}
    assert times[f"zernio:t{p2.id}"] == NEW
    assert times[f"zernio:t{p1.id}"] == NEW + timedelta(minutes=2)
    assert times[f"y{p1.id}"] == times[f"y{p2.id}"] == NEW
    platforms.calls.clear()
    await desk.reschedule(p1.id, None)
    times = {post: at for _, post, at in platforms.calls}
    assert times[f"zernio:t{p2.id}"] is None
    assert times[f"zernio:t{p1.id}"] == NOW + timedelta(minutes=2)


async def test_already_aired_or_still_in_queue_is_refused(db, tmp_path):
    desk, _, platforms, [c] = await scheduled(db, tmp_path)
    desk.now_fn = lambda: AT + timedelta(minutes=1)
    assert "já saiu" in await desk.reschedule(c.id, NEW + timedelta(days=1))
    desk.now_fn = lambda: NOW
    got = db.get(c.id)
    got.state = State.APPROVED
    db.update(got)
    assert "ainda está sendo enviado" in await desk.reschedule(c.id, NEW)
    assert platforms.calls == []


def test_reschedule_button_id_is_recognised():
    assert parse_custom_id("appr:resched:7") == ("resched", 7)


# --- formulários ------------------------------------------------------------
class FakeDesk:
    def __init__(self):
        self.calls = []

    def schedule_label(self):
        return "YouTube e TikTok"

    def current_schedule(self, cid):
        return datetime(2026, 12, 16, 21, 5, tzinfo=timezone.utc)

    async def reschedule(self, cid, at):
        self.calls.append((cid, at))
        return "ok"


def interaction():
    sent = []

    async def defer(**kw):
        pass

    async def followup(text, **kw):
        sent.append(text)

    return (SimpleNamespace(response=SimpleNamespace(defer=defer),
                            followup=SimpleNamespace(send=followup)), sent)


def chosen(select):
    return [o.value for o in select.options if o.default]


def test_approve_modal_has_three_lists_with_five_minute_steps():
    modal = ApproveModal(FakeDesk(), 1, now=NOW)
    assert modal.day_label.text == "Dia no YouTube e TikTok"
    assert [o.value for o in modal.minute.options][:3] == ["00", "05", "10"]
    assert len(modal.minute.options) == 12 and len(modal.hour.options) == 24
    assert chosen(modal.day) == ["now"] and chosen(modal.hour) == chosen(modal.minute) == []
    modal.to_components()


def test_reschedule_modal_starts_on_the_current_time():
    modal = RescheduleModal(FakeDesk(), 1, now=NOW)
    assert chosen(modal.day) == ["16/12/2026"]
    assert chosen(modal.hour) == ["18"] and chosen(modal.minute) == ["05"]
    assert modal.day.options[0].label == "Agora (publicar já)"


async def test_reschedule_modal_now_publishes_now():
    desk = FakeDesk()
    modal = RescheduleModal(desk, 7, now=NOW)
    modal.day._values = ["now"]
    modal.hour._values, modal.minute._values = ["18"], ["05"]
    inter, sent = interaction()
    await modal.on_submit(inter)
    assert desk.calls == [(7, None)] and sent == ["ok"]


async def test_video_that_went_out_without_scheduling_cannot_be_moved(db, tmp_path):
    """Enviado em cima da hora, saiu na hora: reagendar o esconderia de novo."""
    desk, t, platforms, [c] = await scheduled(db, tmp_path)
    got = db.get(c.id)
    got.reason = "; ".join(unscheduled_note(n) for n in ("youtube", "tiktok"))
    db.update(got)
    await desk.on_status(got)
    assert t.reschedule_buttons[-1] is False and desk.current_schedule(c.id) is None
    assert "já saiu" in await desk.reschedule(c.id, NEW)
    assert platforms.calls == []
