from liveclips.control.discord_bot import build_panel_view, build_platforms_view
from liveclips.control.embeds import EmbedData
from liveclips.control.panel import PanelState


def state(**kw):
    base = dict(text="t", embed=EmbedData(title="t"), paused=False, min_score=6.0, top_n=5,
                platforms=[("instagram", True, True), ("youtube", True, False),
                           ("tiktok", False, True)])
    base.update(kw)
    return PanelState(**base)


def test_panel_view_has_controls_with_current_values():
    view = build_panel_view(state())
    ids = [c.custom_id for c in view.children]
    assert ids == ["panel:pause", "panel:score", "panel:topn"]
    score = view.children[1]
    assert next(o for o in score.options if o.default).value == "6"


def test_platforms_view_marks_state_and_disables_unconfigured():
    view = build_platforms_view(state())
    by_id = {c.custom_id: c for c in view.children}
    assert by_id["panel:plat-instagram"].label == "Reels ✅"
    assert by_id["panel:plat-tiktok"].label == "TikTok ⚪"
    assert by_id["panel:plat-youtube"].disabled is True


def test_topn_select_marks_current_value():
    view = build_panel_view(state(top_n=8))
    topn = next(c for c in view.children if c.custom_id == "panel:topn")
    assert next(o for o in topn.options if o.default).value == "8"


async def test_panel_message_sends_an_embed_and_saves_its_id(db):
    from types import SimpleNamespace
    from liveclips.control.discord_bot import DiscordBot

    sent = []

    class Chan:
        async def send(self, content=None, **kw):
            sent.append((content, kw))
            return SimpleNamespace(id=42)

    bot = DiscordBot("t", 1, 2, db)
    bot.channels = {"painel": Chan()}
    await bot._panel_message("panel:message_id", "", object(), embed=EmbedData(title="Painel"))
    assert sent[0][0] is None and sent[0][1]["embed"].title == "Painel"
    assert db.kv_get("panel:message_id") == "42"


async def test_thread_is_deleted_when_the_job_finishes():
    from types import SimpleNamespace
    from liveclips.control.discord_bot import DiscordJobNotifier

    deleted = []

    class Thread:
        archived = False

        async def delete(self):
            deleted.append(1)

    class Msg:
        async def remove_reaction(self, *a):
            pass

        async def add_reaction(self, e):
            deleted.append(e)

    class Chan:
        async def fetch_message(self, i):
            return Msg()

    class Client:
        user = object()

        def get_channel(self, cid):
            return Thread() if cid == 5 else Chan()

    async def _done():
        return True

    bot = SimpleNamespace(client=Client(), _ready=SimpleNamespace(wait=lambda: _done()))
    n = DiscordJobNotifier(bot)
    await n.finished({"id": 3, "thread_id": 5, "channel_id": 1, "message_id": 2}, True, "pronto")
    assert deleted == [1, "✅"]


async def test_thread_status_is_an_embed_with_cancel_button():
    from types import SimpleNamespace
    from liveclips.control.discord_bot import DiscordJobNotifier

    edits = []

    class Msg:
        async def edit(self, **kw):
            edits.append(kw)

    class Thread:
        async def fetch_message(self, i):
            return Msg()

    async def _done():
        return True

    bot = SimpleNamespace(client=SimpleNamespace(get_channel=lambda cid: Thread()),
                          _ready=SimpleNamespace(wait=lambda: _done()))
    n = DiscordJobNotifier(bot)
    await n.progress({"id": 3, "thread_id": 5, "status_message_id": 6}, "✂️ recortando 1/3…")
    [kw] = edits
    assert kw["content"] is None and kw["embed"].description == "✂️ recortando 1/3…"
    assert [c.custom_id for c in kw["view"].children] == ["job:cancel:3"]
