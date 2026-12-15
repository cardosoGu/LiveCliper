from datetime import datetime, timedelta, timezone

from liveclips.control.discord_bot import ApproveModal
from liveclips.control.embeds import published_embed
from liveclips.core.models import State
from liveclips.publishing.platforms import PostResult
from tests.control.test_approval import V, awaiting, make_desk

AT = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)  # 18:00 em São Paulo


def zernio_desk(db, tmp_path, youtube=False):
    desk, t, rt = make_desk(db, tmp_path)
    desk.youtube_schedules = youtube
    desk.tiktok_zernio = True
    return desk, t


async def approved_with_schedule(db, tmp_path, youtube=False):
    desk, t = zernio_desk(db, tmp_path, youtube)
    c = awaiting(db)
    await desk.tick()
    msg = await desk.handle("approve", c.id, schedule=AT)
    return desk, t, c, msg


async def test_only_tiktok_schedules(db, tmp_path):
    desk, t, c, msg = await approved_with_schedule(db, tmp_path)
    assert msg == "✅ Aprovado: TikTok agendado para 12/12 18:00; as outras plataformas saem agora."
    assert "agendado para 12/12 18:00" in str(t.records[0][1].fields)
    assert "TikTok agendado para 12/12 18:00" in desk.status_line(db.get(c.id))


async def test_youtube_and_tiktok_schedule(db, tmp_path):
    *_, msg = await approved_with_schedule(db, tmp_path, youtube=True)
    assert msg == ("✅ Aprovado: YouTube e TikTok agendados para 12/12 18:00; "
                   "as outras plataformas saem agora.")


async def _sent(db, desk, c, published_at, url=""):
    got = db.get(c.id)
    got.state = State.PUBLISHED
    db.update(got)
    db.record_publication(c.id, "tiktok", "zernio:p1", url, published_at)
    await desk.on_status(got)
    return db.get(c.id)


async def test_record_shows_scheduled_then_sent(db, tmp_path):
    desk, t, c, _ = await approved_with_schedule(db, tmp_path)
    got = await _sent(db, desk, c, AT - timedelta(hours=3))
    assert "TikTok 🕒 agendado para 12/12 18:00" in str(t.record_edits[-1][2].fields)
    assert "TikTok 🕒 agendado para 12/12 18:00" in desk.status_line(got)
    db.conn.execute("UPDATE publications SET published_at=?", ((AT + timedelta(1)).isoformat(),))
    await desk.on_status(got)
    assert "TikTok ✅ enviado pelo Zernio" in str(t.record_edits[-1][2].fields)


async def test_series_has_no_manual_order_hint(db, tmp_path):
    desk, _ = zernio_desk(db, tmp_path)
    c = awaiting(db, series_id="s1", part=1, parts=2)
    got = await _sent(db, desk, c, AT, url="")
    assert "publique as partes" not in desk.status_line(got)
    assert "rascunho" not in desk.status_line(got)


def test_published_embed_for_zernio(db):
    c = awaiting(db)
    now = published_embed(c, V, [PostResult("tiktok", "zernio:p", "")], [], "cred")
    assert "enviado pelo Zernio" in str(now.fields)
    later = published_embed(c, V, [PostResult("tiktok", "zernio:p", "", scheduled_at=AT)], [], "c")
    assert "🕒 agendado para 12/12 18:00" in str(later.fields)


async def test_modal_names_who_will_be_scheduled(db, tmp_path):
    desk, _ = zernio_desk(db, tmp_path, youtube=True)
    assert ApproveModal(desk, 1).when.label == "Horário no YouTube e TikTok (vazio = agora)"
    desk.youtube_schedules = False
    assert ApproveModal(desk, 1).when.label == "Horário no TikTok (vazio = agora)"


async def test_private_youtube_is_not_shown_as_scheduled(db, tmp_path):
    desk, t, c, _ = await approved_with_schedule(db, tmp_path)
    got = db.get(c.id)
    got.state = State.PUBLISHED
    db.update(got)
    db.record_publication(c.id, "youtube", "yid", "https://youtu.be/y", AT - timedelta(hours=3))
    await desk.on_status(got)
    assert "Shorts ✅ https://youtu.be/y" in str(t.record_edits[-1][2].fields)
