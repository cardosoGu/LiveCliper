from factories import make_candidate
from liveclips.core.config import load_settings
from liveclips.ai.verdict import Verdict
from liveclips.core.models import State
from liveclips.control.monitor import Monitor
from liveclips.publishing.platforms import PostResult

V = Verdict(score=8, safe=True, reason="caos", title="Explodiu", caption="c", hashtags=[])


class FakeTransport:
    def __init__(self):
        self.sent = []
        self.files = []
        self.embeds = []
        self.edits = []

    async def send(self, text, buttons=None):
        self.sent.append((text, buttons))

    async def send_embed(self, embed, channel="alertas", buttons=None):
        self.embeds.append((embed, channel, buttons))
        return 500 + len(self.embeds)

    async def edit_embed(self, channel, message_id, embed, buttons=None):
        self.edits.append((channel, message_id, embed, buttons))

    async def send_file(self, path, text):
        self.files.append((path, text))


class DeletablePub:
    name = "instagram"

    def __init__(self, ok=True):
        self.ok = ok
        self.deleted = []

    async def delete(self, post_id):
        self.deleted.append(post_id)
        return self.ok


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def make_monitor(db, pubs=None):
    t = FakeTransport()
    clock = Clock()
    m = Monitor(db, t, pubs or {}, load_settings({}), clock=clock)
    return m, t, clock


def test_pause_resume_and_status(db):
    m, _, _ = make_monitor(db)
    assert "pausadas" in m.handle_command("pause")
    assert db.kv_get("paused") == "1"
    assert "pausado" in m.handle_command("/status")
    status = m.handle_command("status")
    assert "Lives monitoradas" not in status and "bloqueados" not in status
    m.handle_command("resume")
    assert db.kv_get("paused") == "0"


def test_min_score_and_help(db):
    m, _, _ = make_monitor(db)
    assert "8.5" in m.handle_command("min_score", "8,5")
    assert db.kv_get("min_score") == "8.5"
    assert "entre 0 e 10" in m.handle_command("min_score", "11")
    assert "Uso" in m.handle_command("min_score", "abc")
    assert "Comandos" in m.handle_command("xyz")
    assert "/testar" not in m.handle_command("xyz") and "/block" not in m.handle_command("xyz")


async def test_delete_action_uses_publisher_and_marks_deleted(db):
    pub = DeletablePub()
    m, _, _ = make_monitor(db, {"instagram": pub})
    c = make_candidate(state=State.PUBLISHED)
    db.insert_candidate(c)
    db.record_publication(c.id, "instagram", "m1", "https://ig/m1", c.created_at)
    db.record_publication(c.id, "tiktok", "p1", "", c.created_at)
    msg = await m.handle_action(f"del:{c.id}")
    assert pub.deleted == ["m1"]
    assert "instagram: apagado" in msg and "tiktok: apague manualmente" in msg
    assert db.get(c.id).state is State.DELETED


async def test_delete_action_covers_every_part_of_a_series(db):
    pub = DeletablePub()
    m, _, _ = make_monitor(db, {"instagram": pub})
    ids = []
    for n in (1, 2):
        c = make_candidate(state=State.PUBLISHED, clip_id=f"p{n}", series_id="s1", part=n, parts=2)
        db.insert_candidate(c)
        db.record_publication(c.id, "instagram", f"m{n}", f"https://ig/m{n}", c.created_at)
        ids.append(c.id)
    msg = await m.handle_action(f"del:{ids[0]}")
    assert pub.deleted == ["m1", "m2"]
    assert "Parte 1: instagram: apagado" in msg and "Parte 2: instagram: apagado" in msg
    assert all(db.get(i).state is State.DELETED for i in ids)


async def test_alert_is_a_red_embed_and_dedups_for_10_minutes(db):
    m, t, clock = make_monitor(db)
    await m.alert("token caiu")
    await m.alert("token caiu")
    clock.t = 601
    await m.alert("token caiu")
    await m.flush()
    assert len(t.embeds) == 2 and t.sent == []
    embed, channel, _ = t.embeds[0]
    assert embed.color == 0xE74C3C and "token caiu" in embed.description and channel == "alertas"


async def test_notice_goes_to_the_given_channel_with_buttons(db):
    m, t, _ = make_monitor(db)
    await m.notice("warn", "título", "texto", channel="jobs", buttons=[("ok", "x:1")])
    await m.flush()
    embed, channel, buttons = t.embeds[0]
    assert channel == "jobs" and embed.color == 0xF1C40F and buttons == [("ok", "x:1")]


async def test_notice_dedup_is_per_channel_title_and_text(db):
    m, t, _ = make_monitor(db)
    await m.notice("warn", "a", "b")
    await m.notice("warn", "a", "b")
    await m.notice("warn", "a", "b", channel="jobs")
    await m.notice("warn", "a", "outro")
    await m.flush()
    assert len(t.embeds) == 3


async def test_post_published_is_an_embed_with_delete_button(db):
    m, t, _ = make_monitor(db)
    c = make_candidate(ai_score=8.0)
    db.insert_candidate(c)
    await m.post_published(c, V, [PostResult("instagram", "m1", "https://ig/m1")], [])
    await m.flush()
    embed, channel, buttons = t.embeds[0]
    assert embed.title == "✅ Publicado" and "https://ig/m1" in str(embed.fields)
    assert embed.footer == "twitch.tv/gaules" and buttons == [("🗑️ Apagar post", f"del:{c.id}")]


async def test_post_published_failure_has_no_button(db):
    m, t, _ = make_monitor(db)
    c = make_candidate(ai_score=8.0)
    db.insert_candidate(c)
    await m.post_published(c, V, [], ["instagram: erro"])
    await m.flush()
    embed, _, buttons = t.embeds[0]
    assert embed.color == 0xE74C3C and buttons is None


async def test_published_with_a_record_does_not_repeat_in_alertas(db):
    m, t, _ = make_monitor(db)
    c = make_candidate(ai_score=8.0, record_message_id=2001)
    db.insert_candidate(c)
    await m.post_published(c, V, [PostResult("instagram", "m1", "https://ig/m1")], [])
    await m.flush()
    assert t.embeds == []


async def test_partial_publish_and_total_failure_still_alert_with_a_record(db):
    m, t, _ = make_monitor(db)
    c = make_candidate(ai_score=8.0, record_message_id=2001)
    db.insert_candidate(c)
    await m.post_published(c, V, [PostResult("instagram", "m1", "https://ig/m1")],
                           ["youtube: cota"])
    await m.post_published(c, V, [], ["instagram: erro"])
    await m.flush()
    assert [e.color for e, _, _ in t.embeds] == [0xF1C40F, 0xE74C3C]


async def test_post_embed_returns_the_message_id(db):
    from liveclips.control.embeds import notice

    m, t, _ = make_monitor(db)
    assert await m.post_embed("jobs", notice("info", "t", "d")) == 501
    assert await m.edit_embed("jobs", 501, notice("ok", "t", "d2")) is True
    assert t.edits[0][0:2] == ("jobs", 501)


async def test_post_and_edit_embed_never_raise(db):
    from liveclips.control.embeds import notice

    class Broken(FakeTransport):
        async def send_embed(self, *a, **k):
            raise RuntimeError("Discord fora")

        async def edit_embed(self, *a, **k):
            raise RuntimeError("mensagem apagada")

    m = Monitor(db, Broken(), {}, load_settings({}))
    assert await m.post_embed("jobs", notice("info", "t", "d")) is None
    assert await m.edit_embed("jobs", 1, notice("info", "t", "d")) is False


async def test_post_embed_times_out(db, monkeypatch):
    import asyncio
    from liveclips.control import monitor as mon
    from liveclips.control.embeds import notice

    class Hanging(FakeTransport):
        async def send_embed(self, *a, **k):
            await asyncio.sleep(3600)

    monkeypatch.setattr(mon, "EMBED_TIMEOUT", 0.05)
    m = Monitor(db, Hanging(), {}, load_settings({}))
    assert await m.post_embed("jobs", notice("info", "t", "d")) is None


async def test_log_transport_accepts_embeds():
    from liveclips.control.embeds import notice
    from liveclips.control.monitor import LogTransport

    t = LogTransport()
    assert await t.send_embed(notice("info", "t", "d"), "jobs") is None
    await t.edit_embed("jobs", 1, notice("info", "t", "d"))


async def test_sending_never_blocks_the_caller(db):
    import asyncio

    class HangingTransport(FakeTransport):
        async def send(self, text, buttons=None):
            await asyncio.sleep(3600)  # Discord fora do ar

    m = Monitor(db, HangingTransport(), {}, load_settings({}))
    await asyncio.wait_for(m.alert("x"), timeout=0.5)  # só enfileira
    await asyncio.wait_for(m.info("y"), timeout=0.5)


async def test_file_failure_falls_back_to_text(db, tmp_path):
    class NoFiles(FakeTransport):
        async def send_file(self, path, text):
            raise RuntimeError("arquivo grande demais")

    t = NoFiles()
    m = Monitor(db, t, {}, load_settings({}))
    m._enqueue(("file", str(tmp_path / "p.mp4"), "leg"))
    await m.flush()
    assert "prévia não enviada" in t.sent[0][0]


async def test_outbox_drops_oldest_when_full(db):
    from liveclips.control import monitor as mon

    m, t, _ = make_monitor(db)
    for i in range(mon.OUTBOX_MAX + 5):
        await m.info(f"msg {i}")
    await m.flush()
    assert len(t.sent) == mon.OUTBOX_MAX and t.sent[0][0] == "msg 5"


def test_platform_command_turns_platforms_on_and_off(db):
    from liveclips.control.runtime import RuntimeSettings

    cfg = load_settings({"DRY_RUN": "1"})
    rt = RuntimeSettings(db, cfg)
    m = Monitor(db, FakeTransport(), {}, cfg, runtime=rt)
    assert "ligado" in m.handle_command("plataforma", "tiktok on")
    assert rt.platform_enabled("tiktok")
    assert "desligado" in m.handle_command("plataforma", "TikTok OFF")
    assert not rt.platform_enabled("tiktok")
    assert "Uso:" in m.handle_command("plataforma", "orkut on")
    status = m.status_text()
    assert "Plataformas: nenhuma ligada" in status and "ensaio" not in status
