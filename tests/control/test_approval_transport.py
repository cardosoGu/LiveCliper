from types import SimpleNamespace

from liveclips.control.approval import LogApprovalTransport
from liveclips.control.discord_bot import DiscordApprovalTransport
from liveclips.control.embeds import EmbedData


class Msg:
    def __init__(self, mid):
        self.id, self.deleted, self.edits = mid, False, []

    async def delete(self):
        self.deleted = True

    async def edit(self, **kw):
        self.edits.append(kw)


class Chan:
    def __init__(self):
        self.sent, self.msgs, self.contents = [], {}, []

    async def send(self, content=None, **kw):
        m = Msg(500 + len(self.sent))
        self.sent.append(kw)
        self.contents.append(content)
        self.msgs[m.id] = m
        return m

    async def fetch_message(self, mid):
        return self.msgs[mid]


def make_transport():
    chans = {"para-aprovar": Chan(), "aprovados": Chan(), "reprovados": Chan()}

    async def _named(name):
        return chans[name]

    bot = SimpleNamespace(approval_channel=lambda: _named("para-aprovar"),
                          _channel_named=_named)
    return DiscordApprovalTransport(bot), chans


async def test_post_record_sends_an_embed_with_retry_and_delete_buttons():
    t, chans = make_transport()
    mid = await t.post_record("aprovados", EmbedData(title="x"), 7, retry=("youtube",),
                              delete_button=True)
    assert mid == 500
    kw = chans["aprovados"].sent[0]
    assert kw["embed"].title == "x"
    assert [b.custom_id for b in kw["view"].children] == ["appr:retry-youtube:7", "del:7"]


async def test_record_without_buttons_has_no_view():
    t, chans = make_transport()
    await t.post_record("reprovados", EmbedData(title="x"), 7)
    assert chans["reprovados"].sent[0].get("view") is None


async def test_record_embed_with_empty_field_value_becomes_a_dash():
    t, chans = make_transport()
    await t.post_record("aprovados", EmbedData(title="x", fields=[("Origem", "", True)]), 7)
    assert chans["aprovados"].sent[0]["embed"].fields[0].value == "—"


async def test_edit_record_replaces_embed_and_buttons():
    t, chans = make_transport()
    mid = await t.post_record("aprovados", EmbedData(title="x"), 7)
    await t.edit_record("aprovados", mid, EmbedData(title="y"), 7, retry=("tiktok",))
    edit = chans["aprovados"].msgs[mid].edits[0]
    assert edit["content"] is None and edit["embed"].title == "y"
    assert [b.custom_id for b in edit["view"].children] == ["appr:retry-tiktok:7"]


async def test_delete_card_removes_the_message():
    t, chans = make_transport()
    m = Msg(9)
    chans["para-aprovar"].msgs[9] = m
    await t.delete_card(9)
    assert m.deleted is True


async def test_delete_card_ignores_a_message_already_gone():
    import discord

    t, chans = make_transport()

    class Gone(Chan):
        async def fetch_message(self, mid):
            raise discord.NotFound(SimpleNamespace(status=404, reason="x"), "sumiu")

    chans["para-aprovar"] = Gone()
    await t.delete_card(9)  # não lança


async def test_record_transport_never_raises():
    t, chans = make_transport()

    class Broken(Chan):
        async def send(self, content=None, **kw):
            raise RuntimeError("fora do ar")

        async def fetch_message(self, mid):
            raise RuntimeError("fora do ar")

    chans["aprovados"] = Broken()
    chans["para-aprovar"] = Broken()
    assert await t.post_record("aprovados", EmbedData(title="x"), 7) == 0
    await t.edit_record("aprovados", 1, EmbedData(title="x"), 7)
    await t.delete_card(1)


async def test_log_transport_implements_record_methods():
    t = LogApprovalTransport()
    await t.delete_card(1)
    assert await t.post_record("aprovados", EmbedData(title="x"), 7) == 0
    await t.edit_record("aprovados", 1, EmbedData(title="x"), 7)


async def test_card_with_buttons_mentions_the_approval_role():
    t, chans = make_transport()
    t.role_id = 99
    await t.post("Clipe @everyone <@&1>", None, None, 7, True)
    chan = chans["para-aprovar"]
    assert chan.contents[0] == "<@&99>\nClipe @everyone <@&1>"
    allowed = chan.sent[0]["allowed_mentions"]  # só o cargo notifica, nada vindo do título
    assert [r.id for r in allowed.roles] == [99]
    assert allowed.everyone is False and allowed.users is False


async def test_series_parts_without_buttons_do_not_mention():
    t, chans = make_transport()
    t.role_id = 99
    await t.post("Parte 2", None, None, 8, False)
    chan = chans["para-aprovar"]
    assert chan.contents[0] == "Parte 2"
    assert not chan.sent[0]["allowed_mentions"].roles


async def test_card_without_configured_role_mentions_nobody():
    t, chans = make_transport()
    await t.post("Clipe", None, None, 7, True)
    chan = chans["para-aprovar"]
    assert chan.contents[0] == "Clipe"
    assert chan.sent[0]["allowed_mentions"].everyone is False
