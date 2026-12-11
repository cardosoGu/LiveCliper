from liveclips.control.channel_spec import CHANNEL_KEYS, LAYOUT, SECTIONS
from liveclips.control.channels import ensure_channels


class FakeChannel:
    def __init__(self, cid, name, category=None):
        self.id, self.name, self.category, self.topic = cid, name, category, None
        self.edits = []

    @property
    def category_id(self):
        return self.category.id if self.category is not None else None

    async def edit(self, **kw):
        self.edits.append(kw)
        for k, v in kw.items():
            setattr(self, k, v)


class FakeGuild:
    def __init__(self):
        self.channels, self.categories, self.next_id = {}, [], 100

    @property
    def text_channels(self):
        return list(self.channels.values())

    def get_channel(self, cid):
        return self.channels.get(cid)

    async def create_category(self, name):
        cat = FakeChannel(self.next_id, name)
        self.next_id += 1
        self.categories.append(cat)
        return cat

    async def create_text_channel(self, name, category=None, topic=None):
        ch = FakeChannel(self.next_id, name, category)
        ch.topic = topic
        self.next_id += 1
        self.channels[ch.id] = ch
        return ch


async def test_creates_sections_and_channels_once(db):
    g = FakeGuild()
    first = await ensure_channels(g, db)
    assert list(first) == list(CHANNEL_KEYS)
    assert [c.name for c in g.categories] == [s.name for s in SECTIONS]
    by_section = {s.key: next(c for c in g.categories if c.name == s.name) for s in SECTIONS}
    for spec in LAYOUT:
        assert first[spec.key].category is by_section[spec.section]
        assert first[spec.key].name == spec.name
    again = await ensure_channels(g, db)
    assert {k: v.id for k, v in again.items()} == {k: v.id for k, v in first.items()}
    assert len(g.channels) == len(LAYOUT) and len(g.categories) == len(SECTIONS)


async def test_recreates_a_deleted_channel(db):
    g = FakeGuild()
    first = await ensure_channels(g, db)
    del g.channels[first["alertas"].id]
    again = await ensure_channels(g, db)
    assert again["alertas"].id != first["alertas"].id and len(g.categories) == len(SECTIONS)


async def test_existing_channel_keeps_its_id_and_is_renamed_and_moved(db):
    g = FakeGuild()
    g.channels[11] = FakeChannel(11, "aprovacao-clipes")
    found = await ensure_channels(g, db, {"para-aprovar": 11})
    ch = found["para-aprovar"]
    assert ch.id == 11 and ch.name == "para-aprovar"
    assert ch.category.name == "🎬 CLIPES"


async def test_legacy_keys_migrate(db):
    g = FakeGuild()
    g.channels[14] = FakeChannel(14, "logs")
    g.channels[15] = FakeChannel(15, "aprovação")
    db.kv_set("discord_channel:logs", "14")
    db.kv_set("discord_channel:aprovação", "15")
    found = await ensure_channels(g, db)
    assert found["alertas"].id == 14 and found["para-aprovar"].id == 15
    assert found["alertas"].name == "alertas" and found["para-aprovar"].name == "para-aprovar"
    assert db.kv_get("discord_channel:alertas") == "14"


async def test_channel_found_by_name_when_nothing_is_saved(db):
    g = FakeGuild()
    g.channels[20] = FakeChannel(20, "painel")
    found = await ensure_channels(g, db)
    assert found["painel"].id == 20 and len(g.channels) == len(LAYOUT)


async def test_no_edit_when_already_correct(db):
    g = FakeGuild()
    first = await ensure_channels(g, db)
    await ensure_channels(g, db)
    assert all(c.edits == [] for c in first.values())


async def test_without_permission_keeps_channels_and_goes_on(db):
    class NoPerm(FakeChannel):
        async def edit(self, **kw):
            raise PermissionError("sem permissão")

    class NoCreate(FakeGuild):
        async def create_category(self, name):
            raise PermissionError("sem permissão")

    g = NoCreate()
    g.channels[11] = NoPerm(11, "aprovacao-clipes")
    g.channels[12] = NoPerm(12, "painel")
    found = await ensure_channels(g, db, {"para-aprovar": 11, "painel": 12})
    assert found["para-aprovar"].id == 11 and found["painel"].id == 12
    assert "jobs" not in found  # sem permissão para criar


async def test_section_with_variant_name_is_reused(db):
    g = FakeGuild()
    first = await ensure_channels(g, db)
    for cat in g.categories:  # o Discord tirou o U+FE0F e mudou a caixa
        cat.name = cat.name.replace("\ufe0f", "").lower()
    db.conn.execute("DELETE FROM kv WHERE key LIKE 'discord_section:%'")
    db.conn.commit()
    again = await ensure_channels(g, db)
    assert len(g.categories) == len(SECTIONS)
    assert {k: v.id for k, v in again.items()} == {k: v.id for k, v in first.items()}


async def test_channel_already_in_section_is_not_edited(db):
    g = FakeGuild()
    first = await ensure_channels(g, db)
    for ch in first.values():
        ch.edits.clear()
    await ensure_channels(g, db)
    assert all(ch.edits == [] for ch in first.values())


async def test_section_found_by_saved_id_even_if_renamed(db):
    g = FakeGuild()
    await ensure_channels(g, db)
    for cat in g.categories:
        cat.name = "nome totalmente diferente " + str(cat.id)
    again = await ensure_channels(g, db)
    assert len(g.categories) == len(SECTIONS) and len(again) == len(LAYOUT)


async def test_topic_of_existing_channel_is_adjusted(db):
    g = FakeGuild()
    first = await ensure_channels(g, db)
    ch = first["alertas"]
    ch.topic = "velho"
    ch.edits.clear()
    await ensure_channels(g, db)
    assert ch.edits == [{"topic": next(s.topic for s in LAYOUT if s.key == "alertas")}]
