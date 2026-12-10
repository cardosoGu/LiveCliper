# Cadastro de streamers (contexto do canal para a IA) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O admin cadastra cada streamer (nome, canais, humor e piadas internas, amigos e rivais, o que não funciona) por um canal `#streamers` do Discord, e a IA recebe esse contexto ao escolher os momentos e ao avaliar cada clipe do canal.

**Architecture:** Uma tabela `streamers` no SQLite. Uma chave de canal normalizada (`channel_key`) liga o cadastro ao `credit_hint` que o ingest já calcula (handle do YouTube sem `@`, `channel/UC…`, login da Twitch) e que já viaja até o avaliador no `meta["channel"]`. Uma função pura `streamer_block(db, *dicas)` monta um bloco curto "CONTEXTO DO CANAL" que entra nos dois prompts (assuntos e avaliação), antes do bloco de gosto do admin. A interface é um `StreamerDesk` (lógica pura, testável) mais botão, seletor e modal no Discord, no mesmo estilo do painel.

**Tech Stack:** Python 3.12, SQLite, discord.py (botões, select, modal), pytest.

## Global Constraints

- Todo texto de usuário e de prompt em PT-BR; sem emoji nos textos que vão para dentro de vídeo.
- Só o admin (`admin_user_id`) mexe no cadastro; qualquer outro usuário recebe "Só o admin pode usar isso." (o `on_interaction` já faz isso antes de qualquer rota).
- O bloco de contexto tem no máximo 1000 caracteres (cada campo cortado em 300) para não encarecer cada chamada ao Gemini.
- O contexto **não** substitui as regras de segurança do prompt: o bloco diz isso explicitamente, e nenhuma tarefa altera a lista `safe = false`.
- A IA deve usar o cadastro só para entender referências, nunca para inventar fatos.
- Streamer sem cadastro continua funcionando exatamente como hoje (bloco vazio, nada muda no prompt).
- Commits em português; terminam com `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Testes: `.venv/Scripts/python.exe -m pytest ...`. FFmpeg não é usado aqui.

## File Structure

- Create `src/liveclips/ai/streamers.py`: `channel_key` e `streamer_block` (puras).
- Modify `src/liveclips/core/db.py`: tabela `streamers` e os métodos `add_streamer`, `update_streamer`, `delete_streamer`, `get_streamer`, `list_streamers`, `find_streamer`.
- Modify `src/liveclips/ai/prompt.py`: `build_prompt(meta, taste, context)`.
- Modify `src/liveclips/ai/evaluator.py`: monta o contexto do `meta["channel"]`.
- Modify `src/liveclips/ondemand/topics.py` e `src/liveclips/ondemand/jobs.py`: `context` até o prompt dos assuntos.
- Create `src/liveclips/control/streamers.py`: `StreamerDesk` (salvar, remover, listar).
- Modify `src/liveclips/control/channels.py`: canal `streamers`.
- Modify `src/liveclips/control/discord_bot.py`: view, modal, rotas de clique e mensagem fixa do `#streamers`.
- Modify `src/liveclips/main.py`: liga o `StreamerDesk` ao bot.
- Tests: `tests/ai/test_streamers.py`, `tests/control/test_streamer_desk.py`, `tests/control/test_streamers_view.py`, e acréscimos em `tests/ai/test_evaluator.py`, `tests/ai/test_prompt.py`, `tests/ondemand/test_topics.py`, `tests/ondemand/test_jobs.py`.

---

### Task 1: Chave de canal e tabela de streamers

**Files:**
- Create: `src/liveclips/ai/streamers.py`
- Modify: `src/liveclips/core/db.py` (SCHEMA e métodos de feedback, perto da linha 249)
- Test: `tests/ai/test_streamers.py`

**Interfaces:**
- Produces: `channel_key(text: str) -> str`; `DB.add_streamer(**campos) -> int`, `DB.update_streamer(sid, **campos)`, `DB.delete_streamer(sid)`, `DB.get_streamer(sid) -> dict | None`, `DB.list_streamers() -> list[dict]`, `DB.find_streamer(keys: list[str]) -> dict | None`. O dict tem `id, name, handles, humor, rivals, avoid`; `handles` é uma string com uma chave normalizada por linha.

- [ ] **Step 1: Escrever os testes que falham**

`tests/ai/test_streamers.py`:

```python
import pytest

from liveclips.ai.streamers import channel_key


@pytest.mark.parametrize("text,key", [
    ("@ElGato", "elgato"),
    ("ElGato", "elgato"),
    ("https://www.youtube.com/@ElGato/live", "elgato"),
    ("youtube.com/channel/UCabc123", "channel/ucabc123"),
    ("https://twitch.tv/ElGato", "elgato"),
    ("El Gato", "el gato"),
    ("https://www.youtube.com/watch?v=xyz", ""),
    ("", ""),
])
def test_channel_key_normalizes_handles_and_links(text, key):
    assert channel_key(text) == key


def test_streamer_crud_and_lookup(db):
    sid = db.add_streamer(name="El Gato", handles="elgato\nel gato", humor="o chat zoa ele",
                          rivals="Xerex", avoid="papo de bastidor")
    assert db.get_streamer(sid)["name"] == "El Gato"
    assert db.find_streamer(["outro", "elgato"])["id"] == sid
    assert db.find_streamer(["ninguem", ""]) is None
    db.update_streamer(sid, humor="novo humor")
    assert db.get_streamer(sid)["humor"] == "novo humor"
    assert [s["name"] for s in db.list_streamers()] == ["El Gato"]
    db.delete_streamer(sid)
    assert db.get_streamer(sid) is None and db.list_streamers() == []


def test_list_streamers_is_sorted_by_name_ignoring_case(db):
    db.add_streamer(name="yuri22", handles="yuri22")
    db.add_streamer(name="Bistecone", handles="bistecone")
    assert [s["name"] for s in db.list_streamers()] == ["Bistecone", "yuri22"]
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai/test_streamers.py -q`
Expected: FAIL com `ModuleNotFoundError: liveclips.ai.streamers`.

- [ ] **Step 3: Implementar**

`src/liveclips/ai/streamers.py`:

```python
"""Cadastro de streamers: o contexto de cada canal entra nos prompts da IA."""
from __future__ import annotations

import re
from urllib.parse import urlparse

_NOT_A_CHANNEL = {"watch", "live", "shorts", "playlist", "results", "feed"}
_HOSTS = re.compile(r"^(www\.)?(youtube\.com|youtu\.be|twitch\.tv|kick\.com)/", re.IGNORECASE)


def channel_key(text: str) -> str:
    """Chave comparável de um canal: '@ElGato', 'youtube.com/@ElGato/live' e 'ElGato' viram
    'elgato'. Casa com o credit_hint do ingest (handle sem @, 'channel/UC…', login da Twitch)."""
    t = (text or "").strip()
    if not t:
        return ""
    if "://" in t or _HOSTS.match(t):
        parsed = urlparse(t if "://" in t else "https://" + t)
        segs = [s for s in parsed.path.split("/") if s]
        if not segs:
            return ""
        if segs[0].lower() == "channel" and len(segs) > 1:
            return f"channel/{segs[1]}".lower()
        if segs[0].lower() in _NOT_A_CHANNEL:
            return ""
        return segs[0].removeprefix("@").lower()
    return " ".join(t.removeprefix("@").lower().split())
```

Em `src/liveclips/core/db.py`, acrescente ao final da string `SCHEMA` (antes das aspas de fechamento), depois da tabela `feedback`:

```sql
CREATE TABLE IF NOT EXISTS streamers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, handles TEXT NOT NULL DEFAULT '',
  humor TEXT NOT NULL DEFAULT '', rivals TEXT NOT NULL DEFAULT '',
  avoid TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
```

(`SCHEMA` usa `CREATE TABLE IF NOT EXISTS`, então bancos antigos ganham a tabela sozinhos, sem migração.)

Na classe `DB`, logo depois de `recent_feedback`, acrescente:

```python
    # --- streamers (contexto do canal para a IA) -------------------------
    _STREAMER_FIELDS = ("name", "handles", "humor", "rivals", "avoid")

    def add_streamer(self, **f) -> int:
        now = utcnow().isoformat()
        cur = self.conn.execute(
            "INSERT INTO streamers (name, handles, humor, rivals, avoid, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (f["name"], f.get("handles", ""), f.get("humor", ""), f.get("rivals", ""),
             f.get("avoid", ""), now, now))
        self.conn.commit()
        return cur.lastrowid

    def update_streamer(self, sid: int, **f) -> None:
        cols = [k for k in f if k in self._STREAMER_FIELDS]
        if not cols:
            return
        sets = ", ".join(f"{k}=?" for k in cols)
        self.conn.execute(f"UPDATE streamers SET {sets}, updated_at=? WHERE id=?",
                          [*(f[k] for k in cols), utcnow().isoformat(), sid])
        self.conn.commit()

    def delete_streamer(self, sid: int) -> None:
        self.conn.execute("DELETE FROM streamers WHERE id=?", (sid,))
        self.conn.commit()

    def get_streamer(self, sid: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM streamers WHERE id=?", (sid,)).fetchone()
        return dict(row) if row else None

    def list_streamers(self) -> list[dict]:
        rows = self.conn.execute("SELECT * FROM streamers ORDER BY name COLLATE NOCASE").fetchall()
        return [dict(r) for r in rows]

    def find_streamer(self, keys: list[str]) -> dict | None:
        wanted = {k for k in keys if k}
        if not wanted:
            return None
        for s in self.list_streamers():  # poucos cadastros: comparar em Python basta
            if wanted & set(s["handles"].split("\n")):
                return s
        return None
```

- [ ] **Step 4: Rodar e ver passar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai/test_streamers.py tests/core/test_db.py -q`
Expected: tudo passa.

- [ ] **Step 5: Commit**

```bash
git add src/liveclips/ai/streamers.py src/liveclips/core/db.py tests/ai/test_streamers.py
git commit -m "feat: tabela de streamers e chave de canal normalizada" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Bloco de contexto do canal

**Files:**
- Modify: `src/liveclips/ai/streamers.py`
- Test: `tests/ai/test_streamers.py`

**Interfaces:**
- Consumes: `channel_key`, `DB.find_streamer`.
- Produces: `streamer_block(db: DB | None, *channel_hints: str | None) -> str` (vazio quando não há cadastro ou nenhum campo preenchido). Constantes `FIELD_CAP = 300`, `BLOCK_CAP = 1000`.

- [ ] **Step 1: Escrever os testes que falham** (acrescentar a `tests/ai/test_streamers.py`)

```python
from liveclips.ai.streamers import BLOCK_CAP, streamer_block


def test_block_for_registered_channel(db):
    db.add_streamer(name="El Gato", handles="elgato", humor="o chat vive zoando ele",
                    rivals="Xerex é o amigo de treta", avoid="papo de bastidor")
    block = streamer_block(db, "elgato")
    assert "CONTEXTO DO CANAL — El Gato" in block
    assert "o chat vive zoando ele" in block and "Xerex" in block and "bastidor" in block
    assert "regras de segurança" in block  # o cadastro nunca afrouxa a segurança


def test_block_matches_any_hint_and_ignores_none(db):
    db.add_streamer(name="El Gato", handles="el gato", humor="x")
    assert "El Gato" in streamer_block(db, None, "El Gato")


def test_block_is_empty_without_registration_or_without_fields(db):
    assert streamer_block(db, "ninguem") == ""
    assert streamer_block(None, "elgato") == ""
    db.add_streamer(name="Vazio", handles="vazio")
    assert streamer_block(db, "vazio") == ""


def test_block_is_capped(db):
    db.add_streamer(name="Longo", handles="longo", humor="a" * 5000, rivals="b" * 5000,
                    avoid="c" * 5000)
    assert len(streamer_block(db, "longo")) <= BLOCK_CAP
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai/test_streamers.py -q`
Expected: FAIL com `ImportError: cannot import name 'streamer_block'`.

- [ ] **Step 3: Implementar** (acrescentar a `src/liveclips/ai/streamers.py`)

```python
FIELD_CAP = 300
BLOCK_CAP = 1000

_LABELS = (("Humor e comunidade", "humor"),
           ("Amigos e rivais", "rivals"),
           ("O que NÃO funciona nesse canal", "avoid"))


def _cut(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n].rstrip() + "…"


def streamer_block(db, *channel_hints: str | None) -> str:
    """Contexto curto do canal para os prompts; vazio se o streamer não estiver cadastrado."""
    if db is None:
        return ""
    streamer = db.find_streamer([channel_key(h or "") for h in channel_hints])
    if streamer is None:
        return ""
    lines = [f"CONTEXTO DO CANAL — {streamer['name']}. Serve só para entender referências e "
             "piadas internas: não invente nada além disto, e as regras de segurança continuam "
             "valendo."]
    for label, key in _LABELS:
        if (streamer[key] or "").strip():
            lines.append(f"{label}: {_cut(streamer[key], FIELD_CAP)}")
    if len(lines) == 1:
        return ""
    return "\n".join(lines)[:BLOCK_CAP]
```

- [ ] **Step 4: Rodar e ver passar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai/test_streamers.py -q`
Expected: tudo passa.

- [ ] **Step 5: Commit**

```bash
git add src/liveclips/ai/streamers.py tests/ai/test_streamers.py
git commit -m "feat: bloco de contexto do canal para os prompts" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Contexto no prompt dos assuntos e da avaliação

**Files:**
- Modify: `src/liveclips/ai/prompt.py` (`build_prompt`)
- Modify: `src/liveclips/ai/evaluator.py`
- Modify: `src/liveclips/ondemand/topics.py` (`build_topics_prompt`, `choose_topics`)
- Modify: `src/liveclips/ondemand/jobs.py` (`_topics`, import)
- Test: `tests/ai/test_prompt.py`, `tests/ai/test_evaluator.py`, `tests/ondemand/test_topics.py`, `tests/ondemand/test_jobs.py`

**Interfaces:**
- Consumes: `streamer_block`.
- Produces: `build_prompt(meta, taste="", context="")`; `build_topics_prompt(title, words, peaks, instructions, taste="", context="")`; `choose_topics(cfg, title, words, peaks, instructions, ask=ask_json, db=None, context="")`. O `context` vem **antes** do bloco de gosto do admin nos dois prompts.

- [ ] **Step 1: Escrever os testes que falham**

Em `tests/ai/test_prompt.py` (acrescentar):

```python
def test_build_prompt_puts_channel_context_before_taste():
    p = build_prompt({"channel": "elgato"}, "GOSTO DO ADMIN — x", "CONTEXTO DO CANAL — El Gato")
    assert p.index("CONTEXTO DO CANAL") < p.index("GOSTO DO ADMIN")
    assert "CONTEXTO DO CANAL" not in build_prompt({"channel": "elgato"})
```

(confirme o import de `build_prompt` no topo do arquivo; ele já existe em `tests/ai/test_taste.py` como `from liveclips.ai.prompt import build_prompt`, copie o mesmo import.)

Em `tests/ai/test_evaluator.py` (acrescentar; `GOOD`, `cfg` e `VIDEO` já existem no arquivo):

```python
async def test_evaluator_adds_channel_context_for_registered_streamer(db):
    db.add_streamer(name="El Gato", handles="elgato", humor="o chat vive zoando o Gato")
    seen = []

    async def gemini(path, prompt):
        seen.append(prompt)
        return GOOD

    await Evaluator(cfg(), db, gemini).evaluate(VIDEO, {"channel": "ElGato"})
    assert "CONTEXTO DO CANAL — El Gato" in seen[0] and "zoando o Gato" in seen[0]


async def test_evaluator_without_registered_streamer_has_no_context(db):
    seen = []

    async def gemini(path, prompt):
        seen.append(prompt)
        return GOOD

    await Evaluator(cfg(), db, gemini).evaluate(VIDEO, {"channel": "ninguem"})
    assert "CONTEXTO DO CANAL" not in seen[0]
```

Em `tests/ondemand/test_topics.py` (acrescentar; `WORDS`, `build_topics_prompt`, `choose_topics` e `TopicsAnswer` já são importados ali):

```python
def test_topics_prompt_includes_channel_context_before_taste():
    p = build_topics_prompt("t", WORDS, [110], "", taste="GOSTO DO ADMIN — x",
                            context="CONTEXTO DO CANAL — El Gato")
    assert p.index("CONTEXTO DO CANAL") < p.index("GOSTO DO ADMIN")


async def test_choose_topics_passes_context_to_the_prompt(settings):
    seen = []

    async def ask(cfg, prompt, schema, db=None):
        seen.append(prompt)
        return TopicsAnswer(cortes=[])

    await choose_topics(settings, "t", WORDS, [110], "", ask=ask,
                        context="CONTEXTO DO CANAL — El Gato")
    assert "CONTEXTO DO CANAL — El Gato" in seen[0]
```

Em `tests/ondemand/test_jobs.py`: o fake `topics` dentro de `make()` (linha ~69) hoje é `async def topics(cfg, title, ws, peaks, instr, db=None)`. Troque a assinatura para `async def topics(cfg, title, ws, peaks, instr, db=None, context="")` e, como a primeira linha do corpo, acrescente `contexts.append(context)`; declare `contexts: list[str] = []` ao lado de `calls` (onde `calls` é criado) e devolva `contexts` do mesmo modo que `calls` é devolvido (leia `make()` e siga o padrão exato usado para `calls`). Depois acrescente um teste que cadastra um streamer cujo `handles` contém a chave do canal usado pelo `VideoMeta` falso de `make()` (leia o fake `probe` do mesmo arquivo: use o `credit_hint` dele, ou o `channel` em minúsculas se `credit_hint` for vazio), roda o job e afirma `any("CONTEXTO DO CANAL" in c for c in contexts)`. Um segundo teste sem cadastro afirma `all(c == "" for c in contexts)`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai tests/ondemand -q`
Expected: FAIL nos testes novos (parâmetro `context` inexistente / bloco ausente).

- [ ] **Step 3: Implementar**

`src/liveclips/ai/prompt.py`, em `build_prompt`:

```python
def build_prompt(meta: dict, taste: str = "", context: str = "") -> str:
    transcript = (meta.get("transcript") or "").strip() or "(sem fala detectada)"
    language = meta.get("language") or "não detectado"
    series = ""
    if meta.get("parts"):
        series = (f"Série: este assunto foi dividido em {meta['parts']} partes; a transcrição "
                  "abaixo é da série inteira. Avalie a série toda.\n")
    context = context + "\n\n" if context else ""
    taste = taste + "\n\n" if taste else ""
    return (
        f"{context}{taste}"
        f"Plataforma: {meta.get('platform')} | Canal: {meta.get('channel')} | "
        f"Espectadores: {meta.get('viewers')} | Origem: {meta.get('source')}\n"
        f"Idioma detectado na fala: {language}\n"
        f"{series}"
        f"Transcrição da fala (idioma original):\n{transcript[:4000]}"
    )
```

`src/liveclips/ai/evaluator.py`: acrescente `from .streamers import streamer_block` aos imports e troque a linha do prompt por:

```python
        context = streamer_block(self.db, meta.get("channel"))
        prompt = build_prompt(meta, taste_block(self.db), context)
```

`src/liveclips/ondemand/topics.py`:

```python
def build_topics_prompt(title: str, words: list[dict], peaks: list[int],
                        instructions: str, taste: str = "", context: str = "") -> str:
    ...  # (corpo igual até montar `head`)
    if context:
        head += "\n\n" + context
    if taste:
        head += "\n\n" + taste
    return head + "\n\n" + "\n\n".join(blocks)
```

```python
async def choose_topics(cfg, title: str, words: list[dict], peaks: list[int],
                        instructions: str, ask=ask_json, db=None, context: str = "") -> list[Topic]:
    if not peaks:
        return []
    prompt = build_topics_prompt(title, words, peaks, instructions, taste_block(db), context)
    answer = await ask(cfg, prompt, TopicsAnswer, db=db)
    return parse_topics(answer, peaks)
```

`src/liveclips/ondemand/jobs.py`: acrescente `from ..ai.streamers import streamer_block` aos imports e, em `_topics`:

```python
        peaks = pick_peaks(score)
        context = streamer_block(self.db, meta.credit_hint, meta.channel)
        topics = await self.ops.topics(self.cfg, meta.title, transcript.words, peaks,
                                       job["instructions"], db=self.db, context=context)
```

- [ ] **Step 4: Rodar e ver passar, depois a suíte inteira**

Run: `.venv/Scripts/python.exe -m pytest tests/ai tests/ondemand -q` e depois `.venv/Scripts/python.exe -m pytest -q`
Expected: tudo passa (o resultado inclui os 5 skips de render real).

- [ ] **Step 5: Commit**

```bash
git add src/liveclips/ai/prompt.py src/liveclips/ai/evaluator.py src/liveclips/ondemand/topics.py src/liveclips/ondemand/jobs.py tests/ai tests/ondemand
git commit -m "feat: contexto do canal entra no prompt dos assuntos e da avaliação" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 4: StreamerDesk (lógica do cadastro, sem Discord)

**Files:**
- Create: `src/liveclips/control/streamers.py`
- Test: `tests/control/test_streamer_desk.py`

**Interfaces:**
- Consumes: `channel_key`, `DB` (métodos de streamer).
- Produces: `StreamerDesk(db)` com `save(name, handles_text, humor, rivals, avoid, streamer_id=None) -> str`, `remove(streamer_id) -> str`, `list_text() -> str`, `handles_text(streamer: dict) -> str`. O nome do streamer entra sempre entre as chaves guardadas (casa pelo `channel` quando o vídeo não tem handle).

- [ ] **Step 1: Escrever os testes que falham**

`tests/control/test_streamer_desk.py`:

```python
from liveclips.control.streamers import StreamerDesk


def test_save_new_streamer_normalizes_handles_and_adds_the_name(db):
    desk = StreamerDesk(db)
    msg = desk.save("El Gato", "@ElGato\nhttps://www.youtube.com/@ElGato/live\nyoutube.com/channel/UCabc",
                    "o chat zoa ele", "Xerex", "bastidor")
    assert "cadastrado" in msg
    s = db.list_streamers()[0]
    assert s["handles"].split("\n") == ["elgato", "channel/ucabc", "el gato"]
    assert s["humor"] == "o chat zoa ele"


def test_save_requires_a_name(db):
    assert "nome" in StreamerDesk(db).save("  ", "@x", "", "", "").lower()
    assert db.list_streamers() == []


def test_save_refuses_a_channel_already_used_by_another_streamer(db):
    desk = StreamerDesk(db)
    desk.save("El Gato", "@elgato", "", "", "")
    msg = desk.save("Outro", "@ElGato", "", "", "")
    assert "já está cadastrado" in msg and "El Gato" in msg
    assert len(db.list_streamers()) == 1


def test_edit_keeps_own_channel_and_shows_handles_without_the_name_key(db):
    desk = StreamerDesk(db)
    desk.save("El Gato", "@elgato", "a", "", "")
    s = db.list_streamers()[0]
    assert desk.handles_text(s) == "elgato"
    assert "atualizado" in desk.save("El Gato", "@elgato", "novo", "", "", streamer_id=s["id"])
    assert db.get_streamer(s["id"])["humor"] == "novo"


def test_edit_of_missing_streamer_and_remove(db):
    desk = StreamerDesk(db)
    assert "não existe" in desk.save("X", "@x", "", "", "", streamer_id=999)
    desk.save("El Gato", "@elgato", "", "", "")
    sid = db.list_streamers()[0]["id"]
    assert "removido" in desk.remove(sid)
    assert "não existe" in desk.remove(sid)


def test_list_text(db):
    desk = StreamerDesk(db)
    assert "Nenhum" in desk.list_text()
    desk.save("El Gato", "@elgato", "", "", "")
    assert "El Gato" in desk.list_text()
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/control/test_streamer_desk.py -q`
Expected: FAIL com `ModuleNotFoundError`.

- [ ] **Step 3: Implementar**

`src/liveclips/control/streamers.py`:

```python
"""Cadastro de streamers pelo Discord: a lógica, sem depender do bot."""
from __future__ import annotations

from ..ai.streamers import channel_key
from ..core.db import DB

LIMITS = {"name": 80, "humor": 600, "rivals": 400, "avoid": 400}


class StreamerDesk:
    def __init__(self, db: DB):
        self.db = db

    @staticmethod
    def keys_from(name: str, handles_text: str) -> list[str]:
        """Uma chave por linha (ou separada por vírgula); o próprio nome também vale, para
        casar quando o vídeo não traz handle."""
        keys: list[str] = []
        for line in (handles_text or "").replace(",", "\n").splitlines():
            k = channel_key(line)
            if k and k not in keys:
                keys.append(k)
        own = channel_key(name)
        if own and own not in keys:
            keys.append(own)
        return keys

    def handles_text(self, streamer: dict) -> str:
        """O que aparece no formulário de edição (sem a chave do nome, que é automática)."""
        own = channel_key(streamer["name"])
        return "\n".join(k for k in streamer["handles"].split("\n") if k and k != own)

    def save(self, name: str, handles_text: str, humor: str, rivals: str, avoid: str,
             streamer_id: int | None = None) -> str:
        name = " ".join((name or "").split())
        if not name:
            return "O nome não pode ficar vazio."
        keys = self.keys_from(name, handles_text)
        for other in self.db.list_streamers():
            if other["id"] != streamer_id and set(keys) & set(other["handles"].split("\n")):
                return f"Esse canal já está cadastrado em \"{other['name']}\"."
        fields = dict(name=name[:LIMITS["name"]], handles="\n".join(keys),
                      humor=(humor or "").strip()[:LIMITS["humor"]],
                      rivals=(rivals or "").strip()[:LIMITS["rivals"]],
                      avoid=(avoid or "").strip()[:LIMITS["avoid"]])
        if streamer_id is None:
            self.db.add_streamer(**fields)
            return f"✅ {name} cadastrado."
        if self.db.get_streamer(streamer_id) is None:
            return "Esse streamer não existe mais."
        self.db.update_streamer(streamer_id, **fields)
        return f"✅ {name} atualizado."

    def remove(self, streamer_id: int) -> str:
        s = self.db.get_streamer(streamer_id)
        if s is None:
            return "Esse streamer não existe mais."
        self.db.delete_streamer(streamer_id)
        return f"🗑️ {s['name']} removido."

    def list_text(self) -> str:
        streamers = self.db.list_streamers()
        head = "## 🎭 Streamers cadastrados"
        if not streamers:
            return head + "\nNenhum ainda. Cadastre o primeiro com o botão abaixo."
        lines = [f"- **{s['name']}** ({', '.join(k for k in s['handles'].split(chr(10)) if k)})"
                 for s in streamers]
        return head + "\n" + "\n".join(lines) + "\nA IA usa esse contexto ao avaliar os cortes do canal."
```

- [ ] **Step 4: Rodar e ver passar**

Run: `.venv/Scripts/python.exe -m pytest tests/control/test_streamer_desk.py -q`
Expected: tudo passa.

- [ ] **Step 5: Commit**

```bash
git add src/liveclips/control/streamers.py tests/control/test_streamer_desk.py
git commit -m "feat: StreamerDesk com a lógica do cadastro de streamers" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Canal `#streamers` no Discord

**Files:**
- Modify: `src/liveclips/control/channels.py` (`CHANNELS`)
- Modify: `src/liveclips/control/discord_bot.py`
- Modify: `src/liveclips/main.py` (perto da linha 127)
- Test: `tests/control/test_streamers_view.py`

**Interfaces:**
- Consumes: `StreamerDesk`, `DB.list_streamers`, `DB.get_streamer`.
- Produces: `build_streamers_view(streamers) -> discord.ui.View`, `streamer_actions_view(sid)`, `StreamerModal`, `DiscordBot.attach_streamers(desk)`, `DiscordBot.refresh_streamers()`; ids de componente `streamer:add`, `streamer:pick`, `streamer:edit:<id>`, `streamer:del:<id>`.

- [ ] **Step 1: Escrever os testes que falham**

`tests/control/test_streamers_view.py`:

```python
from liveclips.control.channels import CHANNELS
from liveclips.control.discord_bot import (STREAMER_ADD_ID, STREAMER_PICK_ID,
                                           build_streamers_view, streamer_actions_view)


def streamers(n):
    return [{"id": i, "name": f"S{i}"} for i in range(1, n + 1)]


def test_view_without_streamers_has_only_the_add_button():
    view = build_streamers_view([])
    assert [c.custom_id for c in view.children] == [STREAMER_ADD_ID]


def test_view_lists_streamers_in_a_select_capped_at_25():
    view = build_streamers_view(streamers(30))
    assert [c.custom_id for c in view.children] == [STREAMER_ADD_ID, STREAMER_PICK_ID]
    assert len(view.children[1].options) == 25
    assert view.children[1].options[0].value == "1"


def test_actions_view_has_edit_and_remove_for_that_streamer():
    ids = [c.custom_id for c in streamer_actions_view(7).children]
    assert ids == ["streamer:edit:7", "streamer:del:7"]


def test_streamers_channel_is_created_with_the_others():
    assert "streamers" in CHANNELS
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/control/test_streamers_view.py -q`
Expected: FAIL com `ImportError` (constantes e views inexistentes).

- [ ] **Step 3: Implementar**

`src/liveclips/control/channels.py`: `CHANNELS = ("painel", "gerar-clipes", "aprovação", "streamers", "logs")` (o `ensure_channels` já cria o que faltar em servidores existentes).

`src/liveclips/control/discord_bot.py`:

1. Imports: `from .streamers import StreamerDesk`.
2. Logo depois de `build_platforms_view`, acrescente:

```python
STREAMER_ADD_ID = "streamer:add"
STREAMER_PICK_ID = "streamer:pick"
STREAMER_EDIT_PREFIX = "streamer:edit:"
STREAMER_DEL_PREFIX = "streamer:del:"


def build_streamers_view(streamers: list[dict]) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="➕ Cadastrar streamer", custom_id=STREAMER_ADD_ID,
                                    style=discord.ButtonStyle.success, row=0))
    if streamers:  # o Discord não aceita seletor sem opções (e no máximo 25)
        view.add_item(discord.ui.Select(
            custom_id=STREAMER_PICK_ID, row=1, placeholder="Editar ou remover…",
            options=[discord.SelectOption(label=s["name"][:100], value=str(s["id"]))
                     for s in streamers[:25]]))
    return view


def streamer_actions_view(sid: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="✏️ Editar", style=discord.ButtonStyle.secondary,
                                    custom_id=f"{STREAMER_EDIT_PREFIX}{sid}"))
    view.add_item(discord.ui.Button(label="🗑️ Remover", style=discord.ButtonStyle.danger,
                                    custom_id=f"{STREAMER_DEL_PREFIX}{sid}"))
    return view
```

3. Junto aos outros modais (perto de `DiscardModal`), acrescente:

```python
class StreamerModal(discord.ui.Modal, title="Streamer"):
    """Cadastro (ou edição) de um streamer; o Discord limita a 5 campos."""

    def __init__(self, desk: StreamerDesk, refresh, streamer: dict | None = None):
        super().__init__(timeout=900)
        self.desk, self.refresh, self.streamer = desk, refresh, streamer
        s = streamer or {}
        para = discord.TextStyle.paragraph
        self.name_in = discord.ui.TextInput(label="Nome", default=s.get("name", ""),
                                            max_length=80)
        self.handles_in = discord.ui.TextInput(
            label="Canais (um por linha: @handle, link ou nome)",
            default=desk.handles_text(s) if s else "", style=para, max_length=400,
            required=False)
        self.humor_in = discord.ui.TextInput(
            label="Humor e comunidade (memes, piadas internas)", default=s.get("humor", ""),
            style=para, max_length=600, required=False)
        self.rivals_in = discord.ui.TextInput(
            label="Amigos e rivais", default=s.get("rivals", ""), style=para,
            max_length=400, required=False)
        self.avoid_in = discord.ui.TextInput(
            label="O que NÃO funciona nesse canal", default=s.get("avoid", ""), style=para,
            max_length=400, required=False)
        for item in (self.name_in, self.handles_in, self.humor_in, self.rivals_in,
                     self.avoid_in):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            msg = self.desk.save(str(self.name_in.value), str(self.handles_in.value),
                                 str(self.humor_in.value), str(self.rivals_in.value),
                                 str(self.avoid_in.value),
                                 streamer_id=self.streamer["id"] if self.streamer else None)
            await self.refresh()
        except Exception as e:
            log.exception("salvar o streamer falhou")
            msg = f"Erro ao salvar: {e}"
        await interaction.followup.send(msg[:2000], ephemeral=True)
```

4. Na classe `DiscordBot`: em `__init__`, junto de `self.panel = None`, acrescente `self.streamers: StreamerDesk | None = None`; acrescente os métodos:

```python
    def attach_streamers(self, desk: StreamerDesk) -> None:
        self.streamers = desk

    async def refresh_streamers(self) -> None:
        if self.streamers is None:
            return
        await asyncio.wait_for(self._ready.wait(), timeout=120)
        await self._panel_message("streamers:message_id", self.streamers.list_text(),
                                  build_streamers_view(self.db.list_streamers()),
                                  channel_name="streamers")

    async def _streamer_action(self, interaction: discord.Interaction, custom_id: str) -> None:
        desk = self.streamers
        if custom_id == STREAMER_ADD_ID:
            await interaction.response.send_modal(StreamerModal(desk, self.refresh_streamers))
            return
        if custom_id == STREAMER_PICK_ID:
            values = (interaction.data or {}).get("values") or ["0"]
            s = self.db.get_streamer(int(values[0]))
            if s is None:
                await interaction.response.send_message("Esse streamer não existe mais.",
                                                        ephemeral=True)
                return
            await interaction.response.send_message(f"**{s['name']}**",
                                                    view=streamer_actions_view(s["id"]),
                                                    ephemeral=True)
            return
        if custom_id.startswith(STREAMER_EDIT_PREFIX):
            s = self.db.get_streamer(int(custom_id.removeprefix(STREAMER_EDIT_PREFIX)))
            if s is None:
                await interaction.response.send_message("Esse streamer não existe mais.",
                                                        ephemeral=True)
                return
            await interaction.response.send_modal(StreamerModal(desk, self.refresh_streamers, s))
            return
        if custom_id.startswith(STREAMER_DEL_PREFIX):
            await interaction.response.defer(ephemeral=True)
            msg = desk.remove(int(custom_id.removeprefix(STREAMER_DEL_PREFIX)))
            try:
                await self.refresh_streamers()
            except Exception:
                log.exception("lista de streamers não atualizada")
            await interaction.followup.send(msg[:2000], ephemeral=True)
```

5. Troque a assinatura de `_panel_message` para `async def _panel_message(self, key, content, view, channel_name: str = "painel")` e a linha `channel = self.channels.get("painel")` para `channel = self.channels.get(channel_name)` (a mensagem de aviso no log pode citar `channel_name`).
6. Em `on_interaction`, depois do bloco `CANCEL_JOB_PREFIX` e antes de `if custom_id.startswith("panel:")`, acrescente:

```python
        if custom_id.startswith("streamer:") and self.streamers is not None:
            await self._streamer_action(interaction, custom_id)
            return
```

7. Em `run_panel`, dentro do `while True`, depois do `try/except` do `refresh_panel`, acrescente um segundo bloco igual para `refresh_streamers` (com `except asyncio.CancelledError: raise` e `except Exception: log.exception("lista de streamers não atualizada")`), antes do `sleep`.

`src/liveclips/main.py`, logo depois de `bot.attach_panel(panel)` (dentro do mesmo `if bot is not None`):

```python
            from .control.streamers import StreamerDesk

            bot.attach_streamers(StreamerDesk(db))
```

- [ ] **Step 4: Rodar e ver passar, depois a suíte inteira**

Run: `.venv/Scripts/python.exe -m pytest tests/control -q` e depois `.venv/Scripts/python.exe -m pytest -q`
Expected: tudo passa. `tests/control/test_channels.py` continua passando porque compara com `len(CHANNELS)`.

- [ ] **Step 5: Commit**

```bash
git add src/liveclips/control src/liveclips/main.py tests/control/test_streamers_view.py
git commit -m "feat: canal #streamers com cadastro, edição e remoção de streamers" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Verificação ponta a ponta (com você)

Os passos abaixo precisam do bot no ar e do Gemini; não são para subagente.

- [ ] **Step 1: Suíte completa**

Run: `.venv/Scripts/python.exe -m pytest -q`
Expected: tudo passa.

- [ ] **Step 2: Subir o app e ver o canal**

Com o bot no ar, o canal `#streamers` aparece sozinho na categoria "Live Clips" com a mensagem "Streamers cadastrados" e o botão "➕ Cadastrar streamer". Se o bot não tiver permissão de criar canais, crie o canal à mão com o nome `streamers`.

- [ ] **Step 3: Cadastrar o El Gato**

Descubra a chave que o ingest usa: abra `data/jobs/20/meta.json` (ou o job do El Gato) e leia `credit_hint`. Cadastre o streamer com esse valor no campo "Canais". Preencha humor e comunidade, amigos e rivais, e o que não funciona (por exemplo: Claude instalando programa no PC dele, live pix zoando, treta com outros streamers; papo de bastidor não funciona).

- [ ] **Step 4: Ver o contexto chegando na IA**

Rode de novo o job a partir do link `https://www.youtube.com/watch?v=zmgInObmVdo`. Nos logs de debug do prompt (ou rodando `streamer_block(db, "<credit_hint>")` num shell Python) confirme que o bloco "CONTEXTO DO CANAL — El Gato" aparece. Compare as notas e os momentos escolhidos com os de antes do cadastro.

- [ ] **Step 5: Ajustar o texto do cadastro**

Se a IA passou a forçar piadas que não estão no vídeo, encurte o campo de humor e deixe só o que se repete. O bloco corta cada campo em 300 caracteres.

---

## Auto-revisão

**Cobertura:** tabela e chave de canal (1), bloco de contexto (2), uso nos dois prompts (3), lógica do cadastro (4), canal e interface no Discord (5), verificação com um streamer real (6). Fora do plano, por decisão: glossário automático, importar cadastros de arquivo, aprender o contexto sozinho a partir dos vídeos.

**Placeholders:** o único ponto que depende de leitura local é o fake `topics` de `tests/ondemand/test_jobs.py` (Task 3), com a ação descrita passo a passo.

**Consistência de tipos:** `channel_key(str) -> str` é usado por `streamer_block` (Task 2) e `StreamerDesk` (Task 4); `find_streamer(list[str])` recebe as chaves normalizadas; `handles` é sempre uma string com uma chave por linha; `streamer_block` recebe `meta.get("channel")` no avaliador (que é o `credit_hint` ou o nome do canal) e `meta.credit_hint, meta.channel` nos assuntos; `context` é keyword com padrão `""` em `build_prompt`, `build_topics_prompt` e `choose_topics`.

**Riscos conhecidos:** (1) a ligação depende de o `credit_hint` ser estável; no YouTube sem credit_hint o ingest grava o canal como "youtube.com" e o avaliador só vê isso, então o handle ou link do canal é obrigatório no YouTube (o nome do streamer só casa se for igual ao handle; o cadastro avisa quando falta o handle). (2) O `topics.json` do job fica em cache: o contexto só vale para jobs novos ou refeitos do zero. (3) Um contexto ruim vira viés: o bloco diz para não inventar e a lista de segurança não muda. (4) O modal do Discord aceita no máximo 5 campos, por isso nome, canais e três campos de texto. (5) O `#streamers` é atualizado a cada 60 s junto com o painel, e também logo depois de cada cadastro.
