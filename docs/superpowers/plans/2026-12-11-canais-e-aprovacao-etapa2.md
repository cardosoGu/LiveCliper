# Canais declarativos e fluxo aprovados/reprovados (etapa 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O servidor do Discord fica em seções (🎛️ CONTROLE, 🎬 CLIPES, 📋 REGISTROS) criadas por código a partir de uma lista declarativa, e o clipe decidido sai do `#para-aprovar` e vira um registro em embed no `#aprovados` ou `#reprovados`.

**Architecture:** `control/channel_spec.py` guarda a lista declarativa (seções e canais, com chaves antigas para migração); `ensure_channels` a aplica (acha, cria, renomeia, move). O `ApprovalDesk` ganha três operações de transporte (`delete_card`, `post_record`, `edit_record`) e usa o novo `candidates.record_message_id`. Os registros são embeds sem vídeo.

**Tech Stack:** Python 3.12, discord.py, sqlite3, pytest.

Spec: `docs/superpowers/specs/2026-12-11-logs-e-embeds-design.md`. **Pré-requisito:** a etapa 1 (`2026-12-11-logs-e-embeds-etapa1.md`) já está mesclada: existem `control/embeds.py` (`EmbedData`, `notice`, `LABEL`), `Monitor.notice/post_embed/edit_embed`, `to_discord_embed`, `buttons_view` e os canais `jobs`/`alertas`.

## Global Constraints

- Tudo em português. Commits terminam com `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Testes: `.venv/Scripts/python -m pytest <alvo> -q`.
- Canal existente mantém o id: só é renomeado e movido. Sem permissão, o canal fica onde está e o bot segue.
- Chaves internas dos canais: `painel`, `streamers`, `gerar-clipes`, `para-aprovar`, `aprovados`, `reprovados`, `jobs`, `alertas`. A chave antiga `aprovação` migra para `para-aprovar`. O `kv` guarda `discord_channel:<chave>`.
- `.env`: `DISCORD_APPROVAL_CHANNEL_ID` passa a valer para `para-aprovar`; novos opcionais `DISCORD_APPROVED_CHANNEL_ID`, `DISCORD_REJECTED_CHANNEL_ID`, `DISCORD_JOBS_CHANNEL_ID`.
- Só reprovação manual vai para `#reprovados`. Cortes descartados pela IA não vão.
- Registros não têm vídeo; o motivo do admin aparece como veio, cortado em 1000 caracteres.
- Nenhum envio ao Discord pode travar a decisão do admin: falha vira `log.warning`.
- Nunca imprimir segredos.

## File Structure

- Create `src/liveclips/control/channel_spec.py` — `Section`, `ChannelSpec`, `LAYOUT`.
- Modify `src/liveclips/control/channels.py` — `ensure_channels` declarativo.
- Modify `src/liveclips/core/config.py`, `.env.example` — ids novos.
- Modify `src/liveclips/core/db.py`, `src/liveclips/core/models.py` — `record_message_id`.
- Modify `src/liveclips/control/embeds.py` — `approved_record`, `rejected_record`.
- Modify `src/liveclips/control/approval.py` — fluxo de registros.
- Modify `src/liveclips/control/discord_bot.py` — transporte, canais por chave, textos.
- Modify `src/liveclips/control/monitor.py` e `src/liveclips/control/embeds.py` — o aviso "Publicado" deixa de ir para o `#alertas` quando há registro (ver Task 5).
- Modify `src/liveclips/ondemand/jobs.py`, `src/liveclips/control/job_log.py`, `src/liveclips/main.py` — textos `#para-aprovar`.

---

### Task 1: Lista declarativa de canais e `ensure_channels` com seções

**Files:**
- Create: `src/liveclips/control/channel_spec.py`
- Modify: `src/liveclips/control/channels.py`, `src/liveclips/core/config.py:55-61`, `.env.example`
- Test: `tests/control/test_channels.py` (reescrever), `tests/core/test_config.py`

**Interfaces:**
- Produces:
  - `Section(key, name)`; `ChannelSpec(key, name, section, topic="", legacy=())`; `LAYOUT: tuple[ChannelSpec, ...]` e `SECTIONS: tuple[Section, ...]`; `CHANNEL_KEYS = tuple(c.key for c in LAYOUT)`.
  - `ensure_channels(guild, db, preset=None) -> dict[str, channel]` (mesma assinatura da etapa 1). Para cada canal da lista: acha por id do preset, id salvo no `kv`, chave antiga no `kv` ou nome; cria se não existe; depois garante nome, tópico e seção. Seções são criadas por nome.
  - Cada canal fake do teste tem `edit(name=..., category=..., topic=...)`.

Layout:

| Seção | Canais (chave → nome no Discord) |
|---|---|
| `controle` "🎛️ CONTROLE" | `painel`→`painel`, `streamers`→`streamers` |
| `clipes` "🎬 CLIPES" | `gerar-clipes`→`gerar-clipes`, `para-aprovar`→`para-aprovar` (legacy `aprovação`), `aprovados`→`aprovados`, `reprovados`→`reprovados` |
| `registros` "📋 REGISTROS" | `jobs`→`jobs`, `alertas`→`alertas` (legacy `logs`) |

- [ ] **Step 1: Testes** (substitui o conteúdo de `tests/control/test_channels.py`)

```python
from liveclips.control.channel_spec import CHANNEL_KEYS, LAYOUT, SECTIONS
from liveclips.control.channels import ensure_channels


class FakeChannel:
    def __init__(self, cid, name, category=None):
        self.id, self.name, self.category, self.topic = cid, name, category, None
        self.edits = []

    async def edit(self, **kw):
        self.edits.append(kw)
        for k, v in kw.items():
            setattr(self, k, v)


class FakeGuild:
    def __init__(self):
        self.channels, self.categories, self.next_id = {}, [], 100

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
```

Em `tests/core/test_config.py`, ajuste a expectativa da linha 53 para `{"alertas": 1, "para-aprovar": 2, "gerar-clipes": 3}` e acrescente:

```python
def test_new_channel_ids_are_read():
    s = load_settings({"DISCORD_APPROVED_CHANNEL_ID": "5", "DISCORD_REJECTED_CHANNEL_ID": "6",
                       "DISCORD_JOBS_CHANNEL_ID": "7"})
    assert s.discord_channel_ids == {"aprovados": 5, "reprovados": 6, "jobs": 7}
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/control/test_channels.py tests/core/test_config.py -q`
Expected: FAIL.

- [ ] **Step 3: `channel_spec.py`**

```python
"""Layout do servidor, declarativo: para ter um canal novo basta acrescentar uma linha."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Section:
    key: str
    name: str


@dataclass(frozen=True)
class ChannelSpec:
    key: str  # chave interna (kv, config, código)
    name: str  # nome no Discord
    section: str
    topic: str = ""
    legacy: tuple[str, ...] = ()  # chaves antigas no kv


SECTIONS = (Section("controle", "🎛️ CONTROLE"), Section("clipes", "🎬 CLIPES"),
            Section("registros", "📋 REGISTROS"))

LAYOUT = (
    ChannelSpec("painel", "painel", "controle", "Controle do Live Clips"),
    ChannelSpec("streamers", "streamers", "controle", "Streamers cadastrados"),
    ChannelSpec("gerar-clipes", "gerar-clipes", "clipes", "Cole aqui o link de uma live"),
    ChannelSpec("para-aprovar", "para-aprovar", "clipes", "Clipes esperando sua decisão",
                legacy=("aprovação",)),
    ChannelSpec("aprovados", "aprovados", "clipes", "Histórico dos clipes aprovados"),
    ChannelSpec("reprovados", "reprovados", "clipes", "Clipes reprovados, com o motivo"),
    ChannelSpec("jobs", "jobs", "registros", "Um cartão por job"),
    ChannelSpec("alertas", "alertas", "registros", "Problemas e avisos do sistema",
                legacy=("logs",)),
)
CHANNEL_KEYS = tuple(c.key for c in LAYOUT)
```

- [ ] **Step 4: `channels.py`**

```python
"""Canais do bot: criados, renomeados e movidos para as seções da lista declarativa.

Os IDs ficam lembrados na tabela kv."""
from __future__ import annotations

import logging

from ..core.db import DB
from .channel_spec import LAYOUT, SECTIONS

log = logging.getLogger(__name__)


def _find(guild, db: DB, spec, preset) -> object | None:
    wanted = (preset or {}).get(spec.key)
    if wanted and guild.get_channel(wanted) is not None:
        return guild.get_channel(wanted)
    for key in (spec.key, *spec.legacy):
        saved = db.kv_get(f"discord_channel:{key}")
        channel = guild.get_channel(int(saved)) if saved else None
        if channel is not None:
            return channel
    names = {spec.name, spec.key, *spec.legacy}
    return next((c for c in getattr(guild, "channels", {}).values()
                 if getattr(c, "name", None) in names), None) \
        if isinstance(getattr(guild, "channels", None), dict) else None


async def ensure_channels(guild, db: DB, preset: dict[str, int] | None = None) -> dict:
    """Devolve {chave: canal}. Acha cada canal da lista (id do .env, id salvo, chave antiga
    ou nome), cria o que falta e garante nome, tópico e seção. O que não puder ser criado
    ou editado (sem permissão) é pulado sem perder os outros."""
    categories: dict[str, object] = {}

    async def category(section) -> object | None:
        if section.key in categories:
            return categories[section.key]
        cat = next((c for c in guild.categories if c.name == section.name), None)
        if cat is None:
            try:
                cat = await guild.create_category(section.name)
            except Exception as e:
                log.warning("não consegui criar a seção %s (%s)", section.name, e)
        categories[section.key] = cat
        return cat

    sections = {s.key: s for s in SECTIONS}
    found: dict = {}
    for spec in LAYOUT:
        channel = _find(guild, db, spec, preset)
        cat = await category(sections[spec.section])
        if channel is None:
            try:
                channel = await guild.create_text_channel(spec.name, category=cat,
                                                          topic=spec.topic or None)
            except Exception as e:
                log.warning("não consegui criar o canal #%s (%s); informe o ID no .env ou dê a "
                            "permissão 'Gerenciar canais' ao bot", spec.name, e)
                continue
        else:
            changes = {}
            if channel.name != spec.name:
                changes["name"] = spec.name
            if cat is not None and getattr(channel, "category", None) is not cat:
                changes["category"] = cat
            if changes:
                try:
                    await channel.edit(**changes)
                except Exception as e:
                    log.warning("canal #%s não ajustado (%s)", channel.name, e)
        db.kv_set(f"discord_channel:{spec.key}", str(channel.id))
        found[spec.key] = channel
    return found
```

O `_find` por nome: simplifique para não depender do formato interno do guild real. No discord.py, use `getattr(guild, "text_channels", None)`; no fake, o teste usa `guild.channels` (dict). Implemente a busca por nome assim: `pool = getattr(guild, "text_channels", None); pool = pool if pool is not None else list(getattr(guild, "channels", {}).values() if isinstance(getattr(guild, "channels", None), dict) else [])`; e adicione `text_channels` ao `FakeGuild` do teste como propriedade `list(self.channels.values())` para exercitar o caminho real (`@property def text_channels(self): return list(self.channels.values())`). Remova o ternário duplo e deixe só o caminho de `text_channels`.

`config.py`: o mapa passa a ser

```python
        ids = {"alertas": self.discord_channel_id,
               "para-aprovar": self.discord_approval_channel_id,
               "painel": self.discord_panel_channel_id,
               "gerar-clipes": self.discord_links_channel_id,
               "streamers": self.discord_streamers_channel_id,
               "aprovados": self.discord_approved_channel_id,
               "reprovados": self.discord_rejected_channel_id,
               "jobs": self.discord_jobs_channel_id}
```

acrescente os três campos `discord_approved_channel_id`, `discord_rejected_channel_id`, `discord_jobs_channel_id` (int, padrão 0) ao dataclass `Settings` e a `load_settings` (siga o padrão de `discord_streamers_channel_id`: `i("DISCORD_APPROVED_CHANNEL_ID", 0)` etc.). No `.env.example` acrescente `DISCORD_APPROVED_CHANNEL_ID=`, `DISCORD_REJECTED_CHANNEL_ID=`, `DISCORD_JOBS_CHANNEL_ID=` e troque os comentários que citam `#aprovação` por `#para-aprovar` e a categoria "Live Clips" por "as seções do servidor".

Em `discord_bot.py`, `approval_channel()` passa a `self.channels.get("para-aprovar") or self._channel`; e o `on_message` e o `_panel_message` continuam usando as chaves `gerar-clipes`, `painel`, `streamers`. O `LEGACY_KEYS` da etapa 1 sai de `channels.py` (agora vive na lista declarativa).

- [ ] **Step 5: Rodar tudo e commitar**

Run: `.venv/Scripts/python -m pytest tests -q`
Expected: PASS (ajuste qualquer teste que cite `"aprovação"` como chave de canal para `"para-aprovar"`).

```bash
git add src/liveclips tests .env.example
git commit -m "feat: seções e canais do Discord criados a partir de uma lista declarativa" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Coluna `record_message_id` e embeds dos registros

**Files:**
- Modify: `src/liveclips/core/models.py`, `src/liveclips/core/db.py`, `src/liveclips/control/embeds.py`
- Test: `tests/core/test_db.py`, `tests/control/test_embeds.py`

**Interfaces:**
- Produces:
  - `Candidate.record_message_id: int | None = None`, persistido em `candidates.record_message_id`.
  - `approved_record(c, verdict, lines: list[str], origin: str, failures: str = "") -> EmbedData` e `rejected_record(c, verdict, reason: str, origin: str) -> EmbedData`.

- [ ] **Step 1: Testes**

`tests/core/test_db.py`:

```python
def test_record_message_id_roundtrip(db):
    from factories import make_candidate
    c = make_candidate()
    db.insert_candidate(c)
    assert db.get(c.id).record_message_id is None
    c.record_message_id = 99
    db.update(c)
    assert db.get(c.id).record_message_id == 99
```

`tests/control/test_embeds.py`:

```python
def test_approved_record_shows_status_and_links():
    c = make_candidate(ai_score=8.5, title="Podcast", start_s=125.0)
    e = E.approved_record(c, V, ["Reels ✅ https://ig/m1"], "🔗 Podcast · 02:05")
    assert e.color == E.GREEN and e.title == "✅ Explodiu" and e.footer.startswith("nota 8.5")
    assert "Reels ✅" in fields(e)["Publicação"] and fields(e)["Origem"] == "🔗 Podcast · 02:05"
    waiting = E.approved_record(c, V, [], "o")
    assert waiting.color == E.BLUE and fields(waiting)["Publicação"] == "na fila de publicação"
    failed = E.approved_record(c, V, ["Reels ✅ x"], "o", failures="Shorts: cota")
    assert failed.color == E.YELLOW and fields(failed)["Falhas"] == "Shorts: cota"


def test_rejected_record_shows_the_reason():
    c = make_candidate(ai_score=6.0)
    e = E.rejected_record(c, V, "sem contexto", "🔗 Podcast · 02:05")
    assert e.color == E.RED and e.title == "❌ Explodiu"
    assert fields(e)["Motivo"] == "sem contexto" and fields(e)["Origem"] == "🔗 Podcast · 02:05"
    assert fields(E.rejected_record(c, V, "", "o"))["Motivo"] == "sem motivo informado"
    assert len(fields(E.rejected_record(c, V, "x" * 2000, "o"))["Motivo"]) == 1000
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/core/test_db.py tests/control/test_embeds.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar**

`models.py`: acrescente ao dataclass `record_message_id: int | None = None  # registro no #aprovados/#reprovados`.

`db.py`: acrescente `"record_message_id": "INTEGER"` em `_NEW_COLUMNS`, e a coluna entra em `_COLS`/`_to_row`/`_from_row` do mesmo jeito que `approval_message_id` (copie o tratamento dela em cada ponto onde `approval_message_id` aparece).

`embeds.py`:

```python
def _record_footer(c, verdict) -> str:
    score = f"nota {c.ai_score:.1f}" if c.ai_score is not None else f"nota {verdict.score:.1f}"
    return f"{score} · clipe #{c.id}"


def approved_record(c, verdict, lines: list[str], origin: str, failures: str = "") -> EmbedData:
    color = YELLOW if failures else GREEN if lines else BLUE
    fields: list[Field] = [
        ("Publicação", "\n".join(lines)[:1000] if lines else "na fila de publicação", False),
        ("Legenda", (verdict.caption or "—")[:1000], False),
        ("Origem", origin[:1000], False),
    ]
    if failures:
        fields.append(("Falhas", failures[:1000], False))
    return EmbedData(title=f"✅ {verdict.title}"[:256], color=color, fields=tuple(fields),
                     footer=_record_footer(c, verdict), url=c.clip_url or "")


def rejected_record(c, verdict, reason: str, origin: str) -> EmbedData:
    return EmbedData(title=f"❌ {verdict.title}"[:256], color=RED, fields=(
        ("Motivo", (reason or "sem motivo informado")[:1000], False),
        ("Origem", origin[:1000], False)), footer=_record_footer(c, verdict),
        url=c.clip_url or "")
```

- [ ] **Step 4: Rodar e commitar**

Run: `.venv/Scripts/python -m pytest tests/core tests/control/test_embeds.py -q`
Expected: PASS.

```bash
git add src/liveclips tests
git commit -m "feat: registros em embed de clipe aprovado e reprovado e coluna record_message_id" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Transporte de registros (`delete_card`, `post_record`, `edit_record`)

**Files:**
- Modify: `src/liveclips/control/approval.py` (Protocol e `LogApprovalTransport`), `src/liveclips/control/discord_bot.py` (`DiscordApprovalTransport`)
- Test: `tests/control/test_approval_transport.py`

**Interfaces:**
- Produces, no `ApprovalTransport`:
  - `async delete_card(message_id: int) -> None` — apaga o card do `#para-aprovar`.
  - `async post_record(channel: str, embed: EmbedData, candidate_id: int, retry: tuple[str, ...] = (), delete_button: bool = False) -> int` — posta no canal `aprovados` ou `reprovados` e devolve o id.
  - `async edit_record(channel: str, message_id: int, embed: EmbedData, candidate_id: int, retry: tuple[str, ...] = (), delete_button: bool = False) -> None`.
  - Botões do registro: `🔁 <plataforma>` com `approval_custom_id(f"retry-{nome}", id)` para cada plataforma em `retry`; `🗑️ Apagar post` com `f"del:{id}"` quando `delete_button`.
- `LogApprovalTransport` implementa os três só com `log.info` (`post_record` devolve 0).

- [ ] **Step 1: Testes** (usa o mesmo estilo de fake do bot da etapa 1)

```python
from types import SimpleNamespace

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
        self.sent, self.msgs = [], {}

    async def send(self, content=None, **kw):
        m = Msg(500 + len(self.sent))
        self.sent.append(kw)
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
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/control/test_approval_transport.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar**

`approval.py`: acrescente ao `ApprovalTransport` (Protocol) e à `LogApprovalTransport`:

```python
    async def delete_card(self, message_id: int) -> None: ...

    async def post_record(self, channel: str, embed, candidate_id: int,
                          retry: tuple[str, ...] = (), delete_button: bool = False) -> int: ...

    async def edit_record(self, channel: str, message_id: int, embed, candidate_id: int,
                          retry: tuple[str, ...] = (), delete_button: bool = False) -> None: ...
```

e, na classe de log:

```python
    async def delete_card(self, message_id):
        log.info("[aprovação] card %s removido", message_id)

    async def post_record(self, channel, embed, candidate_id, retry=(), delete_button=False):
        log.info("[#%s #%s] %s", channel, candidate_id, embed.title)
        return 0

    async def edit_record(self, channel, message_id, embed, candidate_id, retry=(),
                          delete_button=False):
        log.info("[#%s #%s] %s", channel, candidate_id, embed.title)
```

`discord_bot.py`, na `DiscordApprovalTransport`:

```python
    @staticmethod
    def _record_view(candidate_id: int, retry, delete_button: bool):
        buttons = [(f"🔁 {PANEL_LABEL.get(n, n)}", approval_custom_id(f"retry-{n}", candidate_id))
                   for n in retry]
        if delete_button:
            buttons.append(("🗑️ Apagar post", f"del:{candidate_id}"))
        return buttons_view(buttons)

    async def delete_card(self, message_id):
        channel = await self.bot.approval_channel()
        try:
            msg = await channel.fetch_message(message_id)
            await msg.delete()
        except discord.NotFound:
            pass

    async def post_record(self, channel, embed, candidate_id, retry=(), delete_button=False):
        target = await self.bot._channel_named(channel)
        msg = await target.send(embed=to_discord_embed(embed),
                                view=self._record_view(candidate_id, retry, delete_button))
        return msg.id

    async def edit_record(self, channel, message_id, embed, candidate_id, retry=(),
                          delete_button=False):
        target = await self.bot._channel_named(channel)
        msg = await target.fetch_message(message_id)
        await msg.edit(content=None, embed=to_discord_embed(embed),
                       view=self._record_view(candidate_id, retry, delete_button))
```

Observação: `buttons_view` coloca todos os botões em estilo secundário; é o mesmo visual dos botões de reenvio de hoje.

- [ ] **Step 4: Rodar e commitar**

Run: `.venv/Scripts/python -m pytest tests/control -q`
Expected: PASS.

```bash
git add src/liveclips tests
git commit -m "feat: transporte de registros (apagar card, postar e editar registro)" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Aprovar vira registro em `#aprovados`, reprovar vira registro em `#reprovados`

**Files:**
- Modify: `src/liveclips/control/approval.py` (`handle`, `on_status`, novo `_record_for`)
- Test: `tests/control/test_approval.py` (o `FakeTransport` ganha os três métodos; testes antigos que olhavam `edits` após aprovar/descartar mudam)

**Interfaces:**
- Consumes: `approved_record`, `rejected_record` (Task 2), `delete_card/post_record/edit_record` (Task 3).
- Comportamento:
  - **Aprovar** (clipe ou série): para cada parte com card, `delete_card`; depois **um** registro em `aprovados` (da Parte 1 / clipe único), com `record_message_id` gravado em todas as partes do grupo; `approval_message_id` fica `None` nas partes (o card não existe mais).
  - **Descartar:** igual, mas o registro vai para `reprovados` com o motivo (`note`).
  - **`on_status`** (chamado pelo scheduler após publicar, ou quando algo muda): se o clipe tem `record_message_id`, edita o registro (`edit_record`) com o status de publicação, links, falhas e os botões `🔁` (plataformas que falharam) e `🗑️ Apagar post` (quando publicado em algum lugar). Sem `record_message_id`, mantém o comportamento antigo de editar o card (clipes antigos que já estavam no `#para-aprovar`).
  - Falha de Discord em qualquer passo é `log.warning`; a decisão do admin (estado no banco) sempre vale.

- [ ] **Step 1: Atualizar o fake e escrever testes**

No `FakeTransport` de `tests/control/test_approval.py` acrescente:

```python
        self.deleted = []
        self.records = []
        self.record_edits = []

    async def delete_card(self, message_id):
        self.deleted.append(message_id)

    async def post_record(self, channel, embed, candidate_id, retry=(), delete_button=False):
        self.records.append((channel, embed, candidate_id, retry, delete_button))
        return 2000 + len(self.records)

    async def edit_record(self, channel, message_id, embed, candidate_id, retry=(),
                          delete_button=False):
        self.record_edits.append((channel, message_id, embed, candidate_id, retry, delete_button))
```

(as duas primeiras linhas dentro do `__init__`). Teste novos:

```python
async def test_approve_removes_the_card_and_posts_a_record(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    card = db.get(c.id).approval_message_id
    assert await desk.handle("approve", c.id) == "✅ Aprovado: entrou na fila."
    assert t.deleted == [card]
    [(channel, embed, cid, retry, delete)] = t.records
    assert channel == "aprovados" and cid == c.id and embed.title.startswith("✅")
    got = db.get(c.id)
    assert got.record_message_id == 2001 and got.approval_message_id is None


async def test_discard_posts_a_record_with_the_reason(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("discard", c.id, note="precisa de contexto")
    [(channel, embed, *_)] = t.records
    assert channel == "reprovados"
    assert "precisa de contexto" in str(embed.fields)
    assert t.deleted and db.get(c.id).record_message_id == 2001


async def test_discard_without_reason_says_so(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("discard", c.id)
    assert "sem motivo informado" in str(t.records[0][1].fields)


async def test_series_approve_makes_one_record_and_deletes_every_card(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    sid = "s1"
    for n in (1, 2):
        awaiting(db, clip_id=f"p{n}", series_id=sid, part=n, parts=2)
    await desk.tick()
    ids = [p.approval_message_id for p in db.series_parts(sid)]
    await desk.handle("approve", db.series_parts(sid)[0].id)
    assert sorted(t.deleted) == sorted(ids) and len(t.records) == 1
    assert {p.record_message_id for p in db.series_parts(sid)} == {2001}


async def test_publication_status_edits_the_record(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    got.state = State.PUBLISHED
    db.update(got)
    db.record_publication(c.id, "instagram", "m1", "https://ig/m1", got.created_at)
    await desk.on_status(got)
    [(channel, mid, embed, cid, retry, delete)] = t.record_edits
    assert channel == "aprovados" and mid == 2001 and delete is True
    assert "https://ig/m1" in str(embed.fields) and retry == ()


async def test_failed_platform_gets_retry_button_on_the_record(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    got.state, got.reason = State.PUBLISHED, "tiktok: erro"
    db.update(got)
    db.record_publication(c.id, "instagram", "m1", "https://ig/m1", got.created_at)
    await desk.on_status(got)
    assert t.record_edits[-1][4] == ("tiktok",)
    assert "tiktok" in str(t.record_edits[-1][2].fields).lower() or "TikTok" in str(t.record_edits[-1][2].fields)


async def test_discord_failure_does_not_undo_the_decision(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()

    async def boom(*a, **k):
        raise RuntimeError("Discord fora")

    t.post_record = boom
    assert "Aprovado" in await desk.handle("approve", c.id)
    assert db.get(c.id).state is State.APPROVED


async def test_old_card_without_record_is_still_edited_in_place(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    got = db.get(c.id)
    got.state = State.PUBLISHED
    db.update(got)
    await desk.on_status(got)
    assert t.edits and not t.record_edits
```

Os testes existentes que esperam, após `approve`/`discard`, uma edição do card em `t.edits` com o texto "aprovado — na fila de publicação" / "descartado" (`test_approve_and_discard`, `test_series_*`, `test_status_after_publication_lists_platforms`, `test_failed_platform_gets_retry_button`): reescreva cada um para olhar `t.records` / `t.record_edits` conforme a nova regra. Em `test_status_after_publication_lists_platforms` mantenha a checagem do texto com `desk.status_line(c)` (o método continua existindo e testado), e o resto observa o registro.

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/control/test_approval.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar em `approval.py`**

Importe `from .embeds import approved_record, rejected_record`. Acrescente:

```python
    def _origin(self, c: Candidate) -> str:
        return f"🔗 {c.title[:80]} · {fmt_time(c.start_s or 0)}"

    def _publication_lines(self, c: Candidate) -> list[str]:
        lines = []
        for p in self.db.publications_for(c.id):
            label = PLATFORM_LABEL.get(p["platform"], p["platform"])
            if p["url"]:
                lines.append(f"{label} ✅ {p['url']}")
            elif p["platform"] == "tiktok":
                lines.append(f"{label} 📥 caixa de entrada do app (finalize lá)")
            else:
                lines.append(f"{label} 🔒 enviado (privado)")
        return lines

    def _failures(self, c: Candidate) -> str:
        parts = []
        for name in self.failed_platforms(c):
            err = next((e for e in (c.reason or "").split("; ") if e.startswith(f"{name}:")), "")
            parts.append(f"{PLATFORM_LABEL.get(name, name)}: {err.removeprefix(f'{name}:').strip()}")
        return "; ".join(parts)

    async def _move_to_record(self, group: list[Candidate], channel: str, note: str = "") -> None:
        """Apaga o(s) card(s) do #para-aprovar e posta um registro no canal de destino.
        Falha de Discord nunca desfaz a decisão: vira aviso no log."""
        first = group[0]
        try:
            verdict = Verdict.model_validate_json(first.ai_json)
            origin = self._origin(first)
            if channel == "aprovados":
                embed = approved_record(first, verdict, [], origin)
            else:
                why = note
                embed = rejected_record(first, verdict, why, origin)
            old = [p.approval_message_id for p in group if p.approval_message_id]
            record_id = await self.transport.post_record(channel, embed, first.id)
            for p in group:
                p.record_message_id = record_id or None
                p.approval_message_id = None
                self.db.update(p)
            for mid in old:
                try:
                    await self.transport.delete_card(mid)
                except Exception as e:
                    log.warning("card %s não apagado: %s", mid, e)
        except Exception as e:
            log.warning("registro do clipe %s não postado: %s", first.id, e)
```

Troque o final de `handle`:

```python
        if action == "approve":
            for p in group:
                p.state = State.APPROVED
                p.reason = None  # daqui em diante, reason guarda falhas de publicação
                self.db.update(p)
            await self._move_to_record(group, "aprovados")
            return "✅ Aprovado: entrou na fila."
        if action == "discard":
            for p in group:
                p.state = State.DISCARDED
                p.reason = "descartado no Discord" + (f": {note}" if note else "")
                self._delete_media(p)
                p.raw_path = p.vertical_path = None
                self.db.update(p)
            await self._move_to_record(group, "reprovados", note)
            return "❌ Descartado."
```

Troque `on_status`:

```python
    async def on_status(self, c: Candidate) -> None:
        c = self.db.get(c.id) or c
        verdict = Verdict.model_validate_json(c.ai_json)
        if c.record_message_id:
            published = c.state is State.PUBLISHED
            lines = self._publication_lines(c) if published else []
            embed = approved_record(c, verdict, lines, self._origin(c), self._failures(c))
            await self.transport.edit_record("aprovados", c.record_message_id, embed, c.id,
                                             tuple(self.failed_platforms(c)),
                                             delete_button=bool(lines))
            return
        if not c.approval_message_id:
            return
        text = self.card_text(c, verdict) + "\n\n" + self.status_line(c)
        await self.transport.edit(c.approval_message_id, c.id, text,
                                  c.state is State.AWAITING_APPROVAL and c.part in (None, 1),
                                  tuple(self.failed_platforms(c)))
```

Quando o clipe é uma série, `on_status` é chamado para cada parte; todas compartilham o mesmo `record_message_id`; a edição repetida é idempotente (mesmo conteúdo da Parte 1/consulta). Para evitar editar 3 vezes, `on_status` deve sair cedo se `c.part not in (None, 1)` e tiver `record_message_id`: acrescente `if c.series_id and c.part not in (None, 1): return` logo depois de calcular `c`.

O fluxo de **editar** (`desk.edit`) continua como hoje: o card antigo vira "✏️ Editado…" via `transport.edit` e um novo é postado no próximo tick (o clipe ainda não foi decidido, não há registro).

- [ ] **Step 4: Rodar e commitar**

Run: `.venv/Scripts/python -m pytest tests -q`
Expected: PASS.

```bash
git add src/liveclips tests
git commit -m "feat: aprovar vira registro no #aprovados e reprovar vira registro no #reprovados" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Sem aviso duplicado de "Publicado" e textos `#para-aprovar`

**Files:**
- Modify: `src/liveclips/control/monitor.py` (`post_published`), `src/liveclips/ondemand/jobs.py`, `src/liveclips/control/job_log.py`/`main.py` (textos), `src/liveclips/control/discord_bot.py` (log de `on_ready`, avisos)
- Test: `tests/control/test_monitor.py`, `tests/ondemand/test_jobs.py`

**Interfaces:**
- `Monitor.post_published(c, verdict, results, errors)`: se o clipe já tem `record_message_id` (o registro no `#aprovados` mostra links e falhas e tem os botões), **não** manda o embed para o `#alertas`. Só manda quando o clipe não tem registro (clipes antigos) ou quando **nenhuma** plataforma aceitou (embed vermelho, que é problema). O embed de publicação parcial continua indo para o `#alertas` (amarelo), porque é um aviso.
- Textos `#aprovação` viram `#para-aprovar` em `jobs.py` (`check_evaluating`, `release_reserve`), em `main.py` (aviso de `job_ready`) e na docstring do `approval.py`.

- [ ] **Step 1: Testes**

```python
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
```

Em `tests/ondemand/test_jobs.py`: troque nas asserções recém-criadas na etapa 1 `"indo para o #aprovação"` por `"indo para o #para-aprovar"`; acrescente `assert "#aprovação" not in text`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/control/test_monitor.py tests/ondemand/test_jobs.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar**

`monitor.py`, no começo de `post_published`:

```python
        if results and not errors and getattr(c, "record_message_id", None):
            return  # o registro no #aprovados já mostra os links e tem os botões
```

`jobs.py`: troque `#aprovação` por `#para-aprovar` nas duas mensagens (`check_evaluating` e `release_reserve`). `main.py`: no `job_ready`, título `f"✅ Job #{job_id}: {n} corte(s) no #para-aprovar"`. Rode `grep -rn "#aprovação" src` e troque o que sobrar em texto para o usuário (comentários internos podem ficar).

- [ ] **Step 4: Rodar a suíte inteira e commitar**

Run: `.venv/Scripts/python -m pytest -q` e `.venv/Scripts/python -c "import liveclips.main"`
Expected: PASS.

```bash
git add src/liveclips tests
git commit -m "feat: textos do #para-aprovar e sem aviso de publicado repetido quando há registro" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Verificação final da etapa 2

- [ ] **Step 1:** `.venv/Scripts/python -m pytest -q` — tudo verde.
- [ ] **Step 2:** `grep -rn "\"aprovação\"\|\"logs\"" src` só pode achar a lista declarativa (`legacy`) e comentários.
- [ ] **Step 3:** Avisar o admin: o bot precisa de **Gerenciar canais** (criar/renomear/mover) e **Gerenciar threads**; os canais atuais mantêm o id e são renomeados no primeiro arranque; cards antigos que já estavam no `#para-aprovar` continuam funcionando (sem registro).
- [ ] **Step 4:** Reconstruir: `docker compose up -d --build app` e conferir no Discord as três seções.
