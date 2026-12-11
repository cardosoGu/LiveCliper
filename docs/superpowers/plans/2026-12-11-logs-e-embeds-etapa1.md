# Logs sistemáticas e embeds (etapa 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O admin acompanha tudo pelo Discord: cartão em embed de cada job no `#jobs`, avisos coloridos no `#alertas`, painel em embed, thread do job que some ao terminar e mensagem de fim que diz a verdade sobre a aprovação.

**Architecture:** Módulo puro `control/embeds.py` descreve os embeds sem importar o Discord; `discord_bot.py` converte para `discord.Embed`. O `Monitor` ganha envio de embed pela fila que já existe e `post_embed`/`edit_embed` diretos (com tempo limite). Um `JobLogNotifier` mantém o cartão do job e roda ao lado do `DiscordJobNotifier` por um `CompositeJobNotifier`. Pipeline, Gemini, runner e mesa de aprovação avisam por um callback `notice(level, title, text)` injetado no `main.py`.

**Tech Stack:** Python 3.12, discord.py, sqlite3, pytest (asyncio auto), Docker.

Spec: `docs/superpowers/specs/2026-12-11-logs-e-embeds-design.md`. Esta é a **etapa 1**. A etapa 2 (canais declarativos, `#para-aprovar`, `#aprovados`, `#reprovados`) tem plano próprio e vem depois.

## Global Constraints

- Tudo em português (mensagens, commits, comentários). Commits terminam com `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Rodar testes: `.venv/Scripts/python -m pytest <alvo> -q` na raiz do repositório (ou o Python do ambiente em que o projeto já roda os testes).
- Nenhum aviso pode travar ou derrubar pipeline, job ou publicação: todo envio fica em `try/except` com `log.warning`.
- `control/embeds.py` não importa `discord`.
- Avisos idênticos (mesmo canal, título e texto) não se repetem em 10 minutos (`Monitor.notice`).
- Cores: azul rodando/info, verde ok, vermelho erro, amarelo aviso, cinza cancelado.
- Nesta etapa o canal de aprovação ainda se chama `#aprovação` (a etapa 2 renomeia). Textos novos dizem `#aprovação`.
- Nunca imprimir segredos (tokens, `kv` inteiro) em comandos ou logs.
- Dados de teste: nada de nomes de streamers reais nos prompts ou exemplos.

## File Structure

- Create `src/liveclips/control/embeds.py` — embeds neutros e construtores por evento.
- Create `src/liveclips/control/job_log.py` — `JobLogNotifier`, `CompositeJobNotifier`, `RESERVE_JOB_PREFIX`, `reserve_units`.
- Modify `src/liveclips/control/monitor.py` — embeds na fila, `notice`, `post_embed`, `edit_embed`.
- Modify `src/liveclips/control/channels.py` — canais `jobs` e `alertas` no lugar de `logs`.
- Modify `src/liveclips/control/discord_bot.py` — conversão de embed, `send_embed`/`edit_embed`, thread que some, painel em embed.
- Modify `src/liveclips/control/panel.py` — `PanelState.embed`, campos de status.
- Modify `src/liveclips/control/approval.py` — aviso "últimos cards do job".
- Modify `src/liveclips/core/config.py`, `src/liveclips/core/db.py`, `src/liveclips/ondemand/jobs.py`, `src/liveclips/processing/pipeline.py`, `src/liveclips/ai/gemini.py`, `src/liveclips/ai/text.py`, `src/liveclips/main.py`, `.env.example`.
- Tests em `tests/control/`, `tests/core/`, `tests/ondemand/`, `tests/processing/`, `tests/ai/`.

---

### Task 1: Embeds neutros (`control/embeds.py`)

**Files:**
- Create: `src/liveclips/control/embeds.py`
- Test: `tests/control/test_embeds.py`

**Interfaces:**
- Produces: `EmbedData(title, description="", color=BLUE, fields=(), footer="", url="")` (dataclass frozen); constantes `BLUE, GREEN, RED, YELLOW, GRAY`; `fmt_duration(seconds) -> str`; `notice(level, title, text) -> EmbedData` (level em `info|ok|error|warn|off`); `job_card(job: dict, state: str, stage: str, now: datetime, result: str = "") -> EmbedData` (state em `running|done|failed|cancelled`); `thread_status(job_id: int, text: str) -> EmbedData`; `published_embed(c, verdict, results, errors, credit) -> EmbedData`; `panel_embed(paused, platforms_on, min_score, top_n, extra) -> EmbedData` com `extra: list[tuple[str, str]]`.

- [ ] **Step 1: Escrever os testes**

```python
from datetime import datetime, timedelta, timezone

from factories import make_candidate
from liveclips.ai.verdict import Verdict
from liveclips.control import embeds as E
from liveclips.publishing.platforms import PostResult

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
JOB = {"id": 7, "url": "https://youtu.be/x", "title": "Live do Fulano",
       "created_at": (NOW - timedelta(minutes=5, seconds=3)).isoformat()}
V = Verdict(score=8, safe=True, reason="caos", title="Explodiu", caption="c", hashtags=[])


def fields(e):
    return {n: v for n, v, _ in e.fields}


def test_duration_formats():
    assert E.fmt_duration(7) == "7 s"
    assert E.fmt_duration(303) == "5 min 03 s"
    assert E.fmt_duration(3 * 3600 + 120) == "3 h 02 min"
    assert E.fmt_duration(-5) == "0 s"


def test_job_card_running():
    e = E.job_card(JOB, "running", "✂️ recortando 3/10…", NOW)
    assert e.color == E.BLUE and e.title == "Live do Fulano" and e.url == JOB["url"]
    assert e.footer == "job #7"
    f = fields(e)
    assert f["Etapa"] == "✂️ recortando 3/10…" and f["Duração"] == "5 min 03 s"
    assert f["Início"].startswith("<t:") and "Resultado" not in f


def test_job_card_states_and_result():
    assert E.job_card(JOB, "done", "concluído", NOW, "5 cortes").color == E.GREEN
    assert E.job_card(JOB, "failed", "falhou", NOW, "erro").color == E.RED
    assert E.job_card(JOB, "cancelled", "cancelado", NOW).color == E.GRAY
    assert fields(E.job_card(JOB, "done", "concluído", NOW, "5 cortes"))["Resultado"] == "5 cortes"


def test_job_card_title_falls_back_to_url_and_is_cut():
    job = {**JOB, "title": ""}
    assert E.job_card(job, "running", "x", NOW).title == JOB["url"]
    assert len(E.job_card({**JOB, "title": "a" * 400}, "running", "x", NOW).title) == 256


def test_notice_levels():
    assert E.notice("error", "t", "d").color == E.RED
    assert E.notice("warn", "t", "d").color == E.YELLOW
    assert E.notice("ok", "t", "d").color == E.GREEN
    assert E.notice("info", "t", "d").color == E.BLUE
    assert E.notice("off", "t", "d").color == E.GRAY
    assert E.notice("ok", "t", "x" * 5000).description == "x" * 4000


def test_thread_status():
    e = E.thread_status(7, "🧠 avaliando 3/16")
    assert e.color == E.BLUE and e.description == "🧠 avaliando 3/16" and e.footer == "job #7"


def test_published_complete_partial_and_failed():
    c = make_candidate(ai_score=8.0)
    ok = E.published_embed(c, V, [PostResult("instagram", "m1", "https://ig/m1")], [],
                           "twitch.tv/gaules")
    assert ok.color == E.GREEN and ok.title == "✅ Publicado" and ok.description == "Explodiu"
    assert "[Reels](https://ig/m1)" in fields(ok)["Reels"] or "https://ig/m1" in fields(ok)["Reels"]
    assert fields(ok)["Nota"] == "8.0" and ok.footer == "twitch.tv/gaules"
    partial = E.published_embed(c, V, [PostResult("instagram", "m1", "https://ig/m1")],
                                ["youtube: cota"], "twitch.tv/gaules")
    assert partial.color == E.YELLOW and "youtube: cota" in fields(partial)["Falhas"]
    failed = E.published_embed(c, V, [], ["instagram: erro"], "twitch.tv/gaules")
    assert failed.color == E.RED and failed.title == "❌ Falhou ao publicar"


def test_published_tiktok_draft_is_explained():
    c = make_candidate(ai_score=8.0)
    e = E.published_embed(c, V, [PostResult("tiktok", "v_inbox_file~abc", "")], [], "x")
    assert fields(e)["TikTok"] == "📥 na caixa de entrada do app"
    private = E.published_embed(c, V, [PostResult("youtube", "yid", "")], [], "x")
    assert fields(private)["Shorts"] == "🔒 enviado (privado)"


def test_panel_embed():
    e = E.panel_embed(False, ["Reels", "TikTok"], 7.0, 5, [("📥 Fila de aprovação", "2 aguardando")])
    f = fields(e)
    assert e.color == E.GREEN and f["Publicação"] == "▶️ ativa"
    assert f["Plataformas"] == "Reels, TikTok" and f["Nota mínima"] == "7"
    assert f["Clipes por live"] == "5" and f["📥 Fila de aprovação"] == "2 aguardando"
    paused = E.panel_embed(True, [], 7.5, 3, [])
    assert paused.color == E.YELLOW and fields(paused)["Plataformas"] == "nenhuma"
    assert fields(paused)["Nota mínima"] == "7.5"
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/control/test_embeds.py -q`
Expected: FAIL (`ModuleNotFoundError: liveclips.control.embeds`).

- [ ] **Step 3: Implementar**

```python
"""Embeds neutros (sem Discord): título, descrição, cor, campos, rodapé e link.

O transporte do Discord converte `EmbedData` em `discord.Embed`; aqui só há dados."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..core.timeutil import parse_iso

BLUE, GREEN, RED, YELLOW, GRAY = 0x3498DB, 0x2ECC71, 0xE74C3C, 0xF1C40F, 0x95A5A6
LEVEL_COLOR = {"info": BLUE, "ok": GREEN, "error": RED, "warn": YELLOW, "off": GRAY}
JOB_COLOR = {"running": BLUE, "done": GREEN, "failed": RED, "cancelled": GRAY}
LABEL = {"instagram": "Reels", "youtube": "Shorts", "tiktok": "TikTok"}

Field = tuple[str, str, bool]


@dataclass(frozen=True)
class EmbedData:
    title: str
    description: str = ""
    color: int = BLUE
    fields: tuple[Field, ...] = ()
    footer: str = ""
    url: str = ""


def fmt_duration(seconds: float) -> str:
    s = max(0, int(seconds))
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    if h:
        return f"{h} h {m:02d} min"
    if m:
        return f"{m} min {sec:02d} s"
    return f"{sec} s"


def notice(level: str, title: str, text: str) -> EmbedData:
    return EmbedData(title=title[:256], description=text[:4000],
                     color=LEVEL_COLOR.get(level, BLUE))


def job_card(job: dict, state: str, stage: str, now: datetime, result: str = "") -> EmbedData:
    start = parse_iso(job["created_at"])
    fields: list[Field] = [
        ("Etapa", (stage or "—")[:1000], True),
        ("Início", f"<t:{int(start.timestamp())}:t>", True),
        ("Duração", fmt_duration((now - start).total_seconds()), True),
    ]
    if result:
        fields.append(("Resultado", result[:1000], False))
    return EmbedData(title=(job.get("title") or job["url"])[:256], color=JOB_COLOR[state],
                     fields=tuple(fields), footer=f"job #{job['id']}", url=job["url"])


def thread_status(job_id: int, text: str) -> EmbedData:
    return EmbedData(title=f"Cortes #{job_id}", description=text[:4000], color=BLUE,
                     footer=f"job #{job_id}")


def published_embed(c, verdict, results, errors, credit: str) -> EmbedData:
    if not results:
        color, title = RED, "❌ Falhou ao publicar"
    elif errors:
        color, title = YELLOW, "⚠️ Publicado em parte"
    else:
        color, title = GREEN, "✅ Publicado"
    fields: list[Field] = []
    if results:
        fields.append(("Nota", f"{c.ai_score:.1f}" if c.ai_score is not None else "—", True))
    for r in results:
        label = LABEL.get(r.platform, r.platform)
        if r.url:
            value = f"[abrir]({r.url})\n{r.url}"
        elif r.platform == "tiktok":
            value = "📥 na caixa de entrada do app"
        else:
            value = "🔒 enviado (privado)"
        fields.append((label, value[:1000], True))
    if errors:
        fields.append(("Falhas", "; ".join(errors)[:1000], False))
    return EmbedData(title=title, description=verdict.title if results else "",
                     color=color, fields=tuple(fields), footer=credit)


def panel_embed(paused: bool, platforms_on: list[str], min_score: float, top_n: int,
                extra: list[tuple[str, str]]) -> EmbedData:
    fields: list[Field] = [
        ("Publicação", "⏸️ pausada" if paused else "▶️ ativa", True),
        ("Plataformas", ", ".join(platforms_on) or "nenhuma", True),
        ("Nota mínima", f"{min_score:g}", True),
        ("Clipes por live", str(top_n), True),
    ]
    fields += [(name, value[:1000] or "—", False) for name, value in extra]
    return EmbedData(title="🎛️ Painel Live Clips", color=YELLOW if paused else GREEN,
                     fields=tuple(fields))
```

Nota: no teste `test_published_complete_partial_and_failed` a asserção do campo `Reels` aceita o link em qualquer formato; o valor acima contém `https://ig/m1`.

- [ ] **Step 4: Rodar e ver passar**

Run: `.venv/Scripts/python -m pytest tests/control/test_embeds.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/liveclips/control/embeds.py tests/control/test_embeds.py
git commit -m "feat: embeds neutros para cartão do job, avisos, publicado e painel" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Monitor com embeds + transporte do Discord

**Files:**
- Modify: `src/liveclips/control/monitor.py` (Transport, LogTransport, `_deliver`, `alert`, `post_published`; novos `notice`, `post_embed`, `edit_embed`)
- Modify: `src/liveclips/control/discord_bot.py` (`to_discord_embed`, `_buttons_view`, `_channel_named`, `send_embed`, `edit_embed`, `send` reaproveitando `_buttons_view`)
- Test: `tests/control/test_monitor.py` (atualizar e acrescentar), `tests/control/test_discord_embed.py` (novo)

**Interfaces:**
- Consumes: `EmbedData`, `notice`, `published_embed` da Task 1.
- Produces:
  - `Transport.send_embed(embed, channel="alertas", buttons=None) -> int | None` e `Transport.edit_embed(channel, message_id, embed, buttons=None) -> None`.
  - `Monitor.notice(level, title, text, channel="alertas", buttons=None) -> None` (enfileira, com dedupe de 10 min).
  - `Monitor.post_embed(channel, embed, buttons=None) -> int | None`; `Monitor.edit_embed(channel, message_id, embed, buttons=None) -> bool` (ambos com `EMBED_TIMEOUT = 15` s e sem lançar).
  - `to_discord_embed(data: EmbedData) -> discord.Embed` em `discord_bot.py`.
  - `buttons` é a lista `[(rótulo, custom_id)]` que o `send` já usa.

- [ ] **Step 1: Atualizar e acrescentar testes em `tests/control/test_monitor.py`**

No `FakeTransport` do arquivo, acrescente:

```python
        self.embeds = []
        self.edits = []

    async def send_embed(self, embed, channel="alertas", buttons=None):
        self.embeds.append((embed, channel, buttons))
        return 500 + len(self.embeds)

    async def edit_embed(self, channel, message_id, embed, buttons=None):
        self.edits.append((channel, message_id, embed, buttons))
```

(o `__init__` fica com `self.sent`, `self.files`, `self.embeds`, `self.edits`; mova as duas linhas para dentro do `__init__`.)

Substitua `test_alert_dedups_for_10_minutes` e `test_post_published_has_buttons` por:

```python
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
```

- [ ] **Step 2: Teste novo `tests/control/test_discord_embed.py`**

```python
from liveclips.control.discord_bot import to_discord_embed
from liveclips.control.embeds import EmbedData


def test_conversion_keeps_title_color_fields_footer_and_url():
    d = EmbedData(title="t" * 300, description="desc", color=0x2ECC71,
                  fields=(("A", "1", True), ("B", "", False)), footer="job #1", url="https://x")
    e = to_discord_embed(d)
    assert len(e.title) == 256 and e.description == "desc" and e.colour.value == 0x2ECC71
    assert [(f.name, f.value, f.inline) for f in e.fields] == [("A", "1", True), ("B", "—", False)]
    assert e.footer.text == "job #1" and e.url == "https://x"


def test_empty_description_and_url_are_omitted():
    e = to_discord_embed(EmbedData(title="t"))
    assert e.description is None and e.url is None and e.footer.text is None
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/control/test_monitor.py tests/control/test_discord_embed.py -q`
Expected: FAIL (`notice`, `post_embed`, `to_discord_embed` não existem).

- [ ] **Step 4: Implementar em `monitor.py`**

Imports: acrescente `from .embeds import EmbedData, notice as notice_embed, published_embed`. Acrescente `EMBED_TIMEOUT = 15` junto de `OUTBOX_MAX`. Troque o `Transport` e o `LogTransport`:

```python
class Transport(Protocol):
    async def send(self, text: str, buttons: list[tuple[str, str]] | None = None) -> None: ...
    async def send_file(self, path: Path, text: str) -> None: ...
    async def send_embed(self, embed: EmbedData, channel: str = "alertas",
                         buttons: list[tuple[str, str]] | None = None) -> int | None: ...
    async def edit_embed(self, channel: str, message_id: int, embed: EmbedData,
                         buttons: list[tuple[str, str]] | None = None) -> None: ...


class LogTransport:
    """Usado quando o Discord não está configurado: só escreve no log."""

    async def send(self, text, buttons=None):
        log.info("[aviso] %s", text)

    async def send_file(self, path, text):
        log.info("[arquivo %s] %s", path, text)

    async def send_embed(self, embed, channel="alertas", buttons=None):
        log.info("[#%s] %s — %s", channel, embed.title, embed.description)
        return None

    async def edit_embed(self, channel, message_id, embed, buttons=None):
        log.info("[#%s] %s — %s", channel, embed.title,
                 " · ".join(f"{n}: {v}" for n, v, _ in embed.fields))
```

Em `_deliver`, troque o bloco `if kind == "file": ... else: ...` por três ramos:

```python
            if kind == "file":
                _, path, text = item
                try:
                    await self.transport.send_file(Path(path), text)
                except Exception as e:
                    log.warning("falha ao enviar prévia: %s", e)
                    await self.transport.send(text + f"\n(prévia não enviada: {e})", None)
            elif kind == "embed":
                _, embed, channel, buttons = item
                await self.transport.send_embed(embed, channel, buttons)
            else:
                _, text, buttons = item
                await self.transport.send(text, buttons)
```

Troque `alert` e `post_published`, e acrescente `notice`, `post_embed`, `edit_embed`:

```python
    async def notice(self, level: str, title: str, text: str, channel: str = "alertas",
                     buttons=None) -> None:
        """Aviso em embed colorido; o mesmo aviso não se repete em 10 minutos."""
        key = f"{channel}|{title}|{text}"
        now = self.clock()
        if now - self._last_alert.get(key, -1e9) < 600:
            return
        self._last_alert[key] = now
        self._enqueue(("embed", notice_embed(level, title, text), channel, buttons))

    async def alert(self, text: str) -> None:
        await self.notice("error", "⚠️ Alerta", text)

    async def post_embed(self, channel: str, embed: EmbedData, buttons=None) -> int | None:
        """Posta já e devolve o id da mensagem (None se falhar). Nunca lança."""
        try:
            return await asyncio.wait_for(
                self.transport.send_embed(embed, channel, buttons), EMBED_TIMEOUT)
        except Exception as e:
            log.warning("embed não enviado para #%s: %s", channel, e)
            return None

    async def edit_embed(self, channel: str, message_id: int, embed: EmbedData,
                         buttons=None) -> bool:
        try:
            await asyncio.wait_for(
                self.transport.edit_embed(channel, message_id, embed, buttons), EMBED_TIMEOUT)
            return True
        except Exception as e:
            log.warning("embed %s de #%s não editado: %s", message_id, channel, e)
            return False

    async def post_published(self, c, verdict, results, errors) -> None:
        embed = published_embed(c, verdict, results, errors,
                                credit_text(c.platform, c.channel))
        buttons = [("🗑️ Apagar post", f"del:{c.id}")] if results else None
        self._enqueue(("embed", embed, "alertas", buttons))
```

`EMBED_TIMEOUT` é lido em tempo de execução como global do módulo (o teste usa `monkeypatch.setattr(mon, "EMBED_TIMEOUT", ...)`), então use `EMBED_TIMEOUT` direto dentro dos métodos, sem copiar para outra variável.

- [ ] **Step 5: Implementar em `discord_bot.py`**

Imports: `from .embeds import EmbedData`. Antes de `class DiscordBot`, acrescente:

```python
def to_discord_embed(d: EmbedData) -> discord.Embed:
    e = discord.Embed(title=d.title[:256], description=d.description[:4000] or None,
                      colour=d.color, url=d.url or None)
    for name, value, inline in d.fields:
        e.add_field(name=name[:256], value=value[:1024] or "—", inline=inline)
    if d.footer:
        e.set_footer(text=d.footer[:2048])
    return e


def buttons_view(buttons: list[tuple[str, str]] | None) -> discord.ui.View | None:
    if not buttons:
        return None
    view = discord.ui.View(timeout=None)
    for label, custom_id in buttons:
        view.add_item(discord.ui.Button(label=label, custom_id=custom_id[:100],
                                        style=discord.ButtonStyle.secondary))
    return view
```

Na classe, troque `send` e acrescente os três métodos (logo depois de `send_file`):

```python
    async def send(self, text: str, buttons: list[tuple[str, str]] | None = None) -> None:
        channel = await self._get_channel()
        await channel.send(text[:2000], view=buttons_view(buttons))

    async def _channel_named(self, name: str):
        await asyncio.wait_for(self._ready.wait(), timeout=120)
        return self.channels.get(name) or self._channel

    async def send_embed(self, embed: EmbedData, channel: str = "alertas",
                         buttons: list[tuple[str, str]] | None = None) -> int | None:
        target = await self._channel_named(channel)
        msg = await target.send(embed=to_discord_embed(embed), view=buttons_view(buttons))
        return msg.id

    async def edit_embed(self, channel: str, message_id: int, embed: EmbedData,
                         buttons: list[tuple[str, str]] | None = None) -> None:
        target = await self._channel_named(channel)
        msg = await target.fetch_message(message_id)
        await msg.edit(content=None, embed=to_discord_embed(embed), view=buttons_view(buttons))
```

- [ ] **Step 6: Rodar tudo**

Run: `.venv/Scripts/python -m pytest tests/control -q`
Expected: PASS. Se algum outro teste que usava `alert`/`post_published` via `FakeTransport.sent` falhar, atualize-o para olhar `t.embeds` (o comportamento mudou de propósito: avisos viram embed).

- [ ] **Step 7: Commit**

```bash
git add src/liveclips/control/monitor.py src/liveclips/control/discord_bot.py tests/control
git commit -m "feat: Monitor e bot do Discord enviam embeds (aviso, post e edição por id)" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Canais `jobs` e `alertas` (no lugar de `logs`)

**Files:**
- Modify: `src/liveclips/control/channels.py`, `src/liveclips/core/config.py:55-61`, `src/liveclips/control/discord_bot.py` (`on_ready`), `.env.example`
- Test: `tests/control/test_channels.py`, `tests/core/test_config.py`

**Interfaces:**
- Produces: `CHANNELS = ("painel", "gerar-clipes", "aprovação", "streamers", "jobs", "alertas")`; `Settings.discord_channel_ids` mapeia `DISCORD_CHANNEL_ID` para a chave `alertas`; o `kv` antigo `discord_channel:logs` migra para `discord_channel:alertas`; `DiscordBot._channel` aponta para `#alertas`.

- [ ] **Step 1: Testes**

Em `tests/control/test_channels.py`:
- troque todo `"logs"` por `"alertas"` nos testes existentes, exceto onde o nome é o do canal fake de 14 (`FakeChannel(14, "logs")` pode ficar: é só o nome antigo no servidor);
- em `test_uses_channels_given_by_id_without_creating`, inclua o canal `jobs` no preset: acrescente `(16, "jobs")` ao laço, `"jobs": 16` ao `preset`, e mude `len(g.channels) == 5` para `== 6`; o laço passa a ter 6 canais;
- em `test_channel_that_cannot_be_created...`, o `assert "streamers" not in found` continua valendo; acrescente `assert "jobs" not in found`.

Acrescente:

```python
async def test_old_logs_channel_becomes_alertas(db):
    g = FakeGuild()
    g.channels[14] = FakeChannel(14, "logs")
    db.kv_set("discord_channel:logs", "14")
    found = await ensure_channels(g, db)
    assert found["alertas"].id == 14 and "logs" not in found
    assert db.kv_get("discord_channel:alertas") == "14"
    assert "jobs" in found and found["jobs"].id != 14


def test_channels_constant_has_jobs_and_alertas():
    assert "jobs" in CHANNELS and "alertas" in CHANNELS and "logs" not in CHANNELS
```

Em `tests/core/test_config.py`, nas linhas 53 e 62-63 troque a chave `"logs"` por `"alertas"` (só onde o dicionário esperado a contém).

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/control/test_channels.py tests/core/test_config.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar**

`channels.py`: troque a constante e acrescente a migração no começo de `ensure_channels`:

```python
CHANNELS = ("painel", "gerar-clipes", "aprovação", "streamers", "jobs", "alertas")
LEGACY_KEYS = {"alertas": "logs"}  # o antigo #logs vira #alertas (mesmo canal)
```

e, logo depois de `category = None`:

```python
    for new, old in LEGACY_KEYS.items():
        old_id = db.kv_get(f"discord_channel:{old}")
        if old_id and not db.kv_get(f"discord_channel:{new}"):
            db.kv_set(f"discord_channel:{new}", old_id)
```

`config.py`: no dicionário de `discord_channel_ids`, troque `"logs": self.discord_channel_id` por `"alertas": self.discord_channel_id`.

`discord_bot.py`, em `on_ready`: troque
`self._channel = self.channels.get("logs") or self._channel  # avisos vão para o #logs`
por
`self._channel = self.channels.get("alertas") or self._channel  # avisos vão para o #alertas`.

`.env.example`: troque o comentário `# DISCORD_CHANNEL_ID acima é o #logs.` por `# DISCORD_CHANNEL_ID acima é o #alertas (o antigo #logs).`.

- [ ] **Step 4: Rodar**

Run: `.venv/Scripts/python -m pytest tests/control tests/core -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/liveclips/control/channels.py src/liveclips/core/config.py src/liveclips/control/discord_bot.py .env.example tests
git commit -m "feat: canais #jobs e #alertas no lugar do #logs (o id antigo vira #alertas)" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Cartão do job no `#jobs` (`JobLogNotifier`)

**Files:**
- Modify: `src/liveclips/core/db.py` (coluna `jobs.log_message_id`, `_JOB_FIELDS`)
- Create: `src/liveclips/control/job_log.py`
- Modify: `src/liveclips/main.py` (liga o notificador composto)
- Test: `tests/control/test_job_log.py`, `tests/core/test_db.py` (um teste da coluna)

**Interfaces:**
- Consumes: `Monitor.post_embed/edit_embed/notice` (Task 2), `job_card` (Task 1).
- Produces:
  - `RESERVE_JOB_PREFIX = "job:reserve:"` e `reserve_units(db, job_id) -> int` em `job_log.py`.
  - `JobLogNotifier(db, monitor, now_fn=utcnow, clock=time.monotonic)` com `progress(job, text)`, `finished(job, ok, text)`, `cancelled(job)`.
  - `CompositeJobNotifier(*notifiers)` com os mesmos três métodos, cada filho em `try/except`.
  - `db.update_job(..., log_message_id=...)` e `get_job(...)["log_message_id"]`.

- [ ] **Step 1: Testes**

`tests/control/test_job_log.py`:

```python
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
    await n.progress(db.get_job(jid), "a")
    clock.t = 1
    await n.progress(db.get_job(jid), "b")  # menos de 3 s depois: pula
    clock.t = 10
    await n.progress(db.get_job(jid), "b")
    await n.progress(db.get_job(jid), "b")  # mesmo texto: pula
    assert len(mon.edits) == 1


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
    await n.finished(db.get_job(jid), True, "5 corte(s) indo para o #aprovação")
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
```

Em `tests/core/test_db.py`, acrescente:

```python
def test_job_has_log_message_id(db):
    jid = db.create_job("u", "", None, None)
    assert db.get_job(jid)["log_message_id"] is None
    db.update_job(jid, log_message_id=77)
    assert db.get_job(jid)["log_message_id"] == 77
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/control/test_job_log.py tests/core/test_db.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar a coluna em `db.py`**

Em `_migrate`, antes do `self.conn.commit()` final:

```python
        job_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(jobs)")}
        if "log_message_id" not in job_cols:
            self.conn.execute("ALTER TABLE jobs ADD COLUMN log_message_id INTEGER")
```

E em `_JOB_FIELDS` acrescente `"log_message_id"`.

- [ ] **Step 4: Implementar `control/job_log.py`**

```python
"""Cartão do job no #jobs: posta no início, edita a cada etapa e fecha com uma mensagem nova."""
from __future__ import annotations

import logging
import time

from ..core.db import DB
from ..core.models import State
from ..core.timeutil import utcnow
from .embeds import job_card

log = logging.getLogger(__name__)

RESERVE_JOB_PREFIX = "job:reserve:"
MIN_EDIT_GAP_S = 3.0  # o Discord limita edições; o fim nunca é cortado


def reserve_units(db: DB, job_id: int) -> int:
    return len({c.series_id or c.id for c in db.job_candidates(job_id)
                if c.state is State.RESERVE})


class JobLogNotifier:
    """Implementa o `JobNotifier` do runner sob demanda sobre o `Monitor`."""

    def __init__(self, db: DB, monitor, now_fn=utcnow, clock=time.monotonic):
        self.db = db
        self.monitor = monitor
        self.now_fn = now_fn
        self.clock = clock
        self._last: dict[int, tuple[str, float]] = {}

    async def _card(self, job: dict, state: str, stage: str, result: str = "",
                    buttons=None, force: bool = False) -> None:
        last = self._last.get(job["id"])
        if not force and last is not None:
            if last[0] == stage or self.clock() - last[1] < MIN_EDIT_GAP_S:
                return
        fresh = self.db.get_job(job["id"]) or job
        embed = job_card(fresh, state, stage, self.now_fn(), result)
        mid = fresh.get("log_message_id")
        if not (mid and await self.monitor.edit_embed("jobs", mid, embed, buttons)):
            new = await self.monitor.post_embed("jobs", embed, buttons)
            if new:
                self.db.update_job(job["id"], log_message_id=new)
        self._last[job["id"]] = (stage, self.clock())

    async def progress(self, job, text):
        await self._card(job, "running", text)

    async def finished(self, job, ok, text):
        try:
            reserve = reserve_units(self.db, job["id"]) if ok else 0
        except Exception as e:  # falha de banco não pode sumir com o cartão final
            log.warning("reserva do job %s não contada: %s", job.get("id"), e)
            reserve = 0
        buttons = ([(f"📦 Ver reserva ({reserve})", f"{RESERVE_JOB_PREFIX}{job['id']}")]
                   if reserve else None)
        await self._card(job, "done" if ok else "failed", "concluído" if ok else "falhou",
                         text, buttons, force=True)
        name = job.get("title") or job["url"]
        head = f"{'✅' if ok else '❌'} Job #{job['id']}: {name}"
        await self.monitor.notice("ok" if ok else "error", head, text, channel="jobs")
        if not ok:
            await self.monitor.notice("error", f"❌ Job #{job['id']} falhou",
                                      f"{name}\n{text}", channel="alertas")
        self._last.pop(job["id"], None)

    async def cancelled(self, job):
        await self._card(job, "cancelled", "cancelado", force=True)
        name = job.get("title") or job["url"]
        await self.monitor.notice("off", f"🛑 Job #{job['id']} cancelado: {name}",
                                  "O admin cancelou este job.", channel="jobs")
        self._last.pop(job["id"], None)


class CompositeJobNotifier:
    """Repassa cada evento a vários notificadores; um que falha não derruba os outros."""

    def __init__(self, *notifiers):
        self.notifiers = notifiers

    async def _all(self, name: str, *args) -> None:
        for n in self.notifiers:
            try:
                await getattr(n, name)(*args)
            except Exception as e:
                log.warning("notificador %s.%s falhou: %s", type(n).__name__, name, e)

    async def progress(self, job, text):
        await self._all("progress", job, text)

    async def finished(self, job, ok, text):
        await self._all("finished", job, ok, text)

    async def cancelled(self, job):
        await self._all("cancelled", job)
```

Detalhe do teste de falha de edição: o cartão novo precisa respeitar o limite de frequência (ele usa `clock.t = 10`, acima de 3 s), por isso o teste avança o relógio.

- [ ] **Step 5: Ligar no `main.py`**

Troque o bloco do `job_notifier`:

```python
        pipeline = Pipeline(db, cfg, Evaluator(cfg, db), media_dir, runtime=runtime)
        if bot is not None:
            from .control.discord_bot import DiscordJobNotifier
            from .control.job_log import CompositeJobNotifier, JobLogNotifier

            job_notifier = CompositeJobNotifier(DiscordJobNotifier(bot),
                                                JobLogNotifier(db, monitor))
        else:
            job_notifier = LogJobNotifier()
```

- [ ] **Step 6: Rodar**

Run: `.venv/Scripts/python -m pytest tests/control tests/core tests/ondemand -q` e `.venv/Scripts/python -c "import liveclips.main"`
Expected: PASS e sem erro de import.

- [ ] **Step 7: Commit**

```bash
git add src/liveclips/control/job_log.py src/liveclips/core/db.py src/liveclips/main.py tests
git commit -m "feat: cartão do job no #jobs, editado a cada etapa, com aviso no fim" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Thread do job com embed e que some ao terminar

**Files:**
- Modify: `src/liveclips/control/discord_bot.py` (`finished_view`, `DiscordJobNotifier.progress/finished`, import de `RESERVE_JOB_PREFIX`)
- Test: `tests/control/test_panel_view.py` (testes de `finished_view` e `finished` mudam)

**Interfaces:**
- Consumes: `RESERVE_JOB_PREFIX` de `job_log.py` (Task 4), `thread_status` (Task 1), `to_discord_embed` (Task 2).
- Produces: `DiscordJobNotifier.progress` edita o status da thread como embed com o botão 🛑 Cancelar; `DiscordJobNotifier.finished` troca a reação e apaga a thread (sem botão "Entendi"). `finished_view` deixa de existir. O handler de `DISMISS_THREAD_ID` e a constante ficam, para threads antigas que ainda têm o botão.

- [ ] **Step 1: Testes** (em `tests/control/test_panel_view.py`)

Remova `test_finished_view_offers_the_reserve_only_when_there_is_one` e `test_finished_survives_a_reserve_count_failure`. Acrescente:

```python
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

    bot = SimpleNamespace(client=Client(), _ready=SimpleNamespace(wait=lambda: _done()))

    async def _done():
        return True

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
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/control/test_panel_view.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar**

Em `discord_bot.py`:

1. Imports: `from .embeds import EmbedData, thread_status` e `from .job_log import RESERVE_JOB_PREFIX`. Apague a linha `RESERVE_JOB_PREFIX = "job:reserve:"` e a função `finished_view` inteira (mantenha `DISMISS_THREAD_ID`).
2. Em `DiscordJobNotifier.progress`, troque a linha do `msg.edit` por:

```python
        await msg.edit(content=None, embed=to_discord_embed(thread_status(job["id"], text)),
                       view=cancel_view(job["id"]))
```

   e remova o parâmetro `view=None` da assinatura (`async def progress(self, job, text):`).
3. Troque `finished` inteiro por:

```python
    async def finished(self, job, ok, text):
        """Troca o ⏳ pelo resultado na mensagem do link e apaga a thread: o resultado
        fica no cartão do #jobs."""
        try:
            if job.get("channel_id") and job.get("message_id"):
                channel = await self._channel(job["channel_id"])
                msg = await channel.fetch_message(job["message_id"])
                try:
                    await msg.remove_reaction("⏳", self.bot.client.user)
                except discord.HTTPException:
                    pass
                await msg.add_reaction("✅" if ok else "❌")
        except Exception as e:
            log.warning("reação do job %s não trocada: %s", job.get("id"), e)
        try:
            if job.get("thread_id"):
                await remove_thread(await self._channel(job["thread_id"]))
        except Exception as e:
            log.warning("thread do job %s não removida: %s", job.get("id"), e)
        self._last.pop(job["id"], None)
```

   O teste acima espera a ordem `[1, "✅"]` (apagar a thread primeiro, reação depois no `deleted`). Para isso apague a thread **antes** de trocar a reação: coloque o bloco `try: ... remove_thread ...` antes do bloco da reação. Ajuste a ordem e mantenha os dois `try`.

   Nota: o teste também precisa de `await asyncio.wait_for(self.bot._ready.wait(), timeout=120)` no começo de `finished`, como em `cancelled`; inclua-o dentro de um `try/except asyncio.TimeoutError` que faz `log.warning` e retorna.

- [ ] **Step 4: Rodar**

Run: `.venv/Scripts/python -m pytest tests/control -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/liveclips/control/discord_bot.py tests/control/test_panel_view.py
git commit -m "feat: status da thread em embed e thread apagada ao terminar o job" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Fim do job honesto e aviso quando os cards chegam

**Files:**
- Modify: `src/liveclips/ondemand/jobs.py` (`check_evaluating`, `release_reserve`)
- Modify: `src/liveclips/control/approval.py` (`__init__`, `tick`)
- Modify: `src/liveclips/main.py`
- Test: `tests/ondemand/test_jobs.py`, `tests/control/test_approval.py`

**Interfaces:**
- Produces:
  - O texto do fim do job passa a `"{n} corte(s){detalhe} indo para o #aprovação (renderizando, ~3 min cada)"`.
  - `ApprovalDesk(..., on_job_ready: Callable[[int, int], Awaitable[None]] | None = None)`; chamado uma vez por job, com `(job_id, n_cards)`, quando todo corte promovido do job já tem card. A marca de "já avisei" fica no `kv` (`job_ready:<id>`).

- [ ] **Step 1: Testes**

Em `tests/ondemand/test_jobs.py`, no teste que já tem `assert "5 corte(s)" in text and "2 na reserva" in text` (linha ~630), acrescente na mesma função:

```python
    assert "indo para o #aprovação (renderizando, ~3 min cada)" in text
    assert "enviado(s)" not in text
```

Em `tests/control/test_approval.py`, acrescente (usa `make_desk` e `awaiting` do arquivo):

```python
async def test_job_ready_is_announced_once_when_the_last_card_is_posted(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    ready = []

    async def on_ready(job_id, n):
        ready.append((job_id, n))

    desk.on_job_ready = on_ready
    jid = db.create_job("u", "", None, None)
    awaiting(db, clip_id="a", job_id=jid)
    awaiting(db, clip_id="b", job_id=jid)
    await desk.tick()
    assert ready == [(jid, 2)]
    await desk.tick()
    assert ready == [(jid, 2)]  # nunca duas vezes


async def test_job_ready_waits_while_a_promoted_cut_has_no_card(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path, render_ok=True)
    ready = []

    async def on_ready(job_id, n):
        ready.append((job_id, n))

    desk.on_job_ready = on_ready
    jid = db.create_job("u", "", None, None)
    a = awaiting(db, clip_id="a", job_id=jid)
    awaiting(db, clip_id="b", job_id=jid)
    desk.db.update(a)
    original = desk.render
    calls = []

    async def render_once(c, verdict):
        calls.append(c.id)
        if len(calls) == 2:
            raise RuntimeError("render quebrou")
        return await original(c, verdict)

    desk.render = render_once
    await desk.tick()
    assert ready == []  # o segundo ainda não tem card
    desk.render = original
    await desk.tick()
    assert ready == [(jid, 2)]


async def test_clip_without_a_job_never_announces(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)
    ready = []

    async def on_ready(job_id, n):
        ready.append(job_id)

    desk.on_job_ready = on_ready
    awaiting(db, clip_id="solo")
    await desk.tick()
    assert ready == []


async def test_job_ready_failure_does_not_break_the_tick(db, tmp_path):
    desk, t, _ = make_desk(db, tmp_path)

    async def boom(job_id, n):
        raise RuntimeError("Discord fora")

    desk.on_job_ready = boom
    jid = db.create_job("u", "", None, None)
    awaiting(db, clip_id="a", job_id=jid)
    assert await desk.tick() == 1
```

Se `ApprovalDesk.render` do `make_desk` não for atributo reatribuível, use `desk.render = ...` (é atributo simples, `self.render = render`).

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/ondemand/test_jobs.py tests/control/test_approval.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar em `jobs.py`**

Em `check_evaluating`, troque
`text = f"{n_sent} corte(s){detail} enviado(s) para o #aprovação"`
por
`text = f"{n_sent} corte(s){detail} indo para o #aprovação (renderizando, ~3 min cada)"`.

Em `release_reserve`, troque `"corte(s) da reserva enviados para o #aprovação"` por `"corte(s) da reserva indo para o #aprovação"`. Faça `grep -rn "enviados para o #aprovação" tests src` e ajuste qualquer teste que dependa do texto antigo.

- [ ] **Step 4: Implementar em `approval.py`**

No `__init__`, acrescente o parâmetro `on_job_ready: Callable[[int, int], Awaitable[None]] | None = None` (depois de `retry`) e `self.on_job_ready = on_job_ready`. Troque `tick`:

```python
    async def tick(self) -> int:
        posted = 0
        jobs: set[int] = set()
        for c in self.db.awaiting_cards(posted=False, limit=100):
            if c.job_id is not None:
                jobs.add(c.job_id)
            try:
                if c.series_id:
                    posted += await self._post_series(c)
                elif await self._post(c):
                    posted += 1
            except Exception as e:  # um card quebrado não trava a fila inteira
                log.warning("card do clipe %s falhou: %s", c.id, e)
        for job_id in sorted(jobs):
            await self._announce_job_ready(job_id)
        return posted

    async def _announce_job_ready(self, job_id: int) -> None:
        """Avisa uma vez, quando todo corte promovido do job já tem card."""
        if self.on_job_ready is None or self.db.kv_get(f"job_ready:{job_id}"):
            return
        try:
            cands = self.db.job_candidates(job_id)
            promoted = [c for c in cands if c.state in (State.AWAITING_APPROVAL, State.APPROVED,
                                                        State.PUBLISHED, State.DISCARDED)
                        and c.approval_message_id is not None or c.state is State.AWAITING_APPROVAL]
            if any(c.state is State.AWAITING_APPROVAL and c.approval_message_id is None
                   for c in cands):
                return
            n = len({c.series_id or c.id for c in promoted if c.approval_message_id is not None})
            if n == 0:
                return
            self.db.kv_set(f"job_ready:{job_id}", "1")
            await self.on_job_ready(job_id, n)
        except Exception as e:
            log.warning("aviso de cards do job %s não enviado: %s", job_id, e)
```

Simplifique a variável `promoted` para evitar a precedência confusa de `and`/`or`:

```python
            carded = [c for c in cands if c.approval_message_id is not None]
            if any(c.state is State.AWAITING_APPROVAL and c.approval_message_id is None
                   for c in cands):
                return
            n = len({c.series_id or c.id for c in carded})
```

(use só `carded`; apague `promoted`.) Observação: o `kv_set` vem antes de chamar o callback, de modo que uma falha de envio não repete o aviso a cada 15 s.

- [ ] **Step 5: Ligar no `main.py`**

Depois de criar `desk` e antes de `bot.attach_desk(desk)`:

```python
        async def job_ready(job_id: int, n: int) -> None:
            await monitor.notice("ok", f"✅ Job #{job_id}: {n} corte(s) no #aprovação",
                                 "Todos os cortes promovidos já estão para revisar.",
                                 channel="jobs")

        desk.on_job_ready = job_ready
```

- [ ] **Step 6: Rodar**

Run: `.venv/Scripts/python -m pytest tests/ondemand tests/control -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/liveclips tests
git commit -m "feat: fim do job diz que os cortes estão renderizando e o #jobs avisa quando chegam" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 7: IA caiu e voltou

**Files:**
- Modify: `src/liveclips/processing/pipeline.py`
- Modify: `src/liveclips/main.py`
- Test: `tests/processing/test_pipeline.py`

**Interfaces:**
- Produces: campo `Pipeline.notice: Callable[[str, str, str], Awaitable[None]] | None = None` (mesma assinatura de `Monitor.notice` sem os opcionais). Avisa `("error", "🧠 IA fora do ar", ...)` uma vez na queda e `("ok", "🧠 IA voltou", ...)` uma vez na volta.

- [ ] **Step 1: Testes** (em `tests/processing/test_pipeline.py`, usa `make_pipeline`, `verdict`, `AIUnavailable`)

```python
async def test_ai_down_and_back_are_announced_once_each(db, tmp_path):
    p, c = make_pipeline(db, tmp_path, AIUnavailable("429 RESOURCE_EXHAUSTED nas 5 chaves"))
    sent = []

    async def notice(level, title, text):
        sent.append((level, title, text))

    p.notice = notice
    await p.tick()
    await p.tick()  # tentou de novo e continua fora: não repete
    assert [s[0] for s in sent] == ["error"]
    assert "RESOURCE_EXHAUSTED" in sent[0][2] and "1 corte" in sent[0][2]
    p.evaluator.result = verdict(8.0)
    await p.tick()
    assert [s[0] for s in sent] == ["error", "ok"] and "voltou" in sent[1][1]
    await p.tick()
    assert len(sent) == 2


async def test_idle_tick_does_not_announce_that_the_ai_is_back(db, tmp_path):
    p, c = make_pipeline(db, tmp_path, AIUnavailable("fora"))
    sent = []

    async def notice(level, title, text):
        sent.append(level)

    p.notice = notice
    await p.tick()
    p.evaluator.result = verdict(8.0)
    db.update(db.get(c.id))  # nada muda
    # esvazia a fila: não há nada para avaliar
    c2 = db.get(c.id)
    c2.state = State.REJECTED_AI
    db.update(c2)
    await p.tick()
    assert sent == ["error"]  # sem avaliação real não dá para dizer que voltou


async def test_notice_failure_does_not_break_the_tick(db, tmp_path):
    p, c = make_pipeline(db, tmp_path, AIUnavailable("fora"))

    async def boom(level, title, text):
        raise RuntimeError("Discord fora")

    p.notice = boom
    assert await p.tick() == 1
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/processing/test_pipeline.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar**

Em `pipeline.py`, importe `from ..core.timeutil import local_day, utcnow` (já importados) e `Awaitable`; nos campos do dataclass acrescente:

```python
    notice: Callable[[str, str, str], Awaitable[None]] | None = None
    _reported_down: bool = False
    _down_since: object = None
    _down_reason: str = ""
```

(troque o import `from typing import Callable` por `from typing import Awaitable, Callable`.) Em `process`, no `except AIUnavailable:` guarde o motivo:

```python
        except AIUnavailable as e:
            self.ai_down = True
            self._down_reason = str(e)[:200]
            self._set(c, State.DETECTED, "IA indisponível, aguardando")
            return
```

Em `tick`, troque o final por:

```python
        self.ai_down = False
        await asyncio.gather(*(self.process(c) for c in batch))
        await self._report_ai(len(batch))
        return len(batch)

    async def _report_ai(self, batch_size: int) -> None:
        """Avisa a queda e a volta da IA, uma vez cada. Tick sem nada para avaliar não
        prova que a IA voltou."""
        if self.notice is None:
            return
        try:
            if self.ai_down and not self._reported_down:
                self._reported_down, self._down_since = True, self.now_fn()
                waiting = len(self.db.by_state(State.DETECTED, 500))
                await self.notice("error", "🧠 IA fora do ar",
                                  f"{self._down_reason or 'sem resposta'}\n"
                                  f"{waiting} corte(s) esperando; tento de novo sozinho.")
            elif not self.ai_down and self._reported_down and batch_size:
                self._reported_down = False
                secs = (self.now_fn() - self._down_since).total_seconds()
                await self.notice("ok", "🧠 IA voltou",
                                  f"Ficou fora do ar por {fmt_duration(secs)}.")
        except Exception as e:
            log.warning("aviso da IA não enviado: %s", e)
```

Importe `from ..control.embeds import fmt_duration` (o pipeline já importa de `..control.runtime`, então a dependência não é nova). O texto do aviso de queda precisa conter `1 corte` para o teste (`"1 corte(s) esperando"` contém `1 corte`).

No `main.py`, depois de criar o `monitor` e o `pipeline`: `pipeline.notice = monitor.notice`.

- [ ] **Step 4: Rodar**

Run: `.venv/Scripts/python -m pytest tests/processing -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/liveclips/processing/pipeline.py src/liveclips/main.py tests/processing/test_pipeline.py
git commit -m "feat: aviso quando a IA cai e quando volta (uma vez cada)" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Chave do Gemini sem cota

**Files:**
- Modify: `src/liveclips/ai/gemini.py`, `src/liveclips/ai/text.py`, `src/liveclips/main.py`
- Test: `tests/ai/test_gemini_quota.py`

**Interfaces:**
- Produces em `ai/gemini.py`: `set_quota_hook(fn: Callable[[int], None] | None)` e `note_failure(n: int, err: Exception) -> None`. A função avisa (chama o hook com o número da chave) no máximo uma vez por chave por dia local, só para erros de cota (`429` ou `RESOURCE_EXHAUSTED`). O hook é síncrono porque roda dentro da thread de `asyncio.to_thread`.

- [ ] **Step 1: Testes**

```python
from datetime import datetime, timezone

from liveclips.ai import gemini


def setup_function(_):
    gemini._quota_warned.clear()
    gemini.set_quota_hook(None)


def test_quota_error_warns_once_per_key_per_day(monkeypatch):
    seen = []
    gemini.set_quota_hook(seen.append)
    day1 = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(gemini, "utcnow", lambda: day1)
    gemini.note_failure(2, RuntimeError("429 RESOURCE_EXHAUSTED: quota"))
    gemini.note_failure(2, RuntimeError("429 again"))
    gemini.note_failure(3, RuntimeError("429 RESOURCE_EXHAUSTED"))
    assert seen == [2, 3]
    monkeypatch.setattr(gemini, "utcnow", lambda: datetime(2026, 12, 12, 15, 0, tzinfo=timezone.utc))
    gemini.note_failure(2, RuntimeError("429 RESOURCE_EXHAUSTED"))
    assert seen == [2, 3, 2]


def test_other_errors_do_not_warn():
    seen = []
    gemini.set_quota_hook(seen.append)
    gemini.note_failure(1, RuntimeError("503 UNAVAILABLE"))
    assert seen == []


def test_hook_failure_is_swallowed():
    def boom(n):
        raise RuntimeError("x")

    gemini.set_quota_hook(boom)
    gemini.note_failure(1, RuntimeError("429"))  # não lança


def test_no_hook_is_fine():
    gemini.note_failure(1, RuntimeError("429"))
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/ai/test_gemini_quota.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar em `gemini.py`**

Imports: `from typing import Callable` e `from ..core.timeutil import local_day, utcnow`. Depois de `log = ...`:

```python
_quota_hook: Callable[[int], None] | None = None
_quota_warned: dict[int, object] = {}  # nº da chave -> dia local do último aviso


def set_quota_hook(fn: Callable[[int], None] | None) -> None:
    global _quota_hook
    _quota_hook = fn


def note_failure(n: int, err: Exception) -> None:
    """Chave sem cota: avisa uma vez por chave por dia local. Roda na thread da chamada."""
    msg = str(err)
    if "429" not in msg and "RESOURCE_EXHAUSTED" not in msg:
        return
    today = local_day(utcnow())
    if _quota_warned.get(n) == today or _quota_hook is None:
        return
    _quota_warned[n] = today
    try:
        _quota_hook(n)
    except Exception as e:
        log.warning("aviso de cota da chave %d não enviado: %s", n, e)
```

No `except Exception as e:` de `gemini_evaluate`, depois do `log.warning(...)`, acrescente `note_failure(n, e)`.

Em `text.py`: `from .gemini import _client as _gemini_client, model_list, note_failure` (ajuste o import existente) e, nos dois `except Exception as e:` (`_gemini_text` e `_gemini_audio`), antes do `errors.append(...)`, acrescente `note_failure(n, e)`.

- [ ] **Step 4: Ligar no `main.py`**

Depois de criar o `monitor`:

```python
        from .ai import gemini as gemini_mod

        loop = asyncio.get_running_loop()

        def key_quota(n: int) -> None:  # chamado da thread do Gemini
            asyncio.run_coroutine_threadsafe(
                monitor.notice("warn", f"🔑 Chave {n} do Gemini sem cota",
                               f"A chave {n} estourou a cota. Avisei só uma vez hoje; "
                               "as outras chaves seguem sendo usadas."), loop)

        gemini_mod.set_quota_hook(key_quota)
```

- [ ] **Step 5: Rodar**

Run: `.venv/Scripts/python -m pytest tests/ai -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/liveclips/ai src/liveclips/main.py tests/ai/test_gemini_quota.py
git commit -m "feat: aviso de chave do Gemini sem cota, uma vez por chave por dia" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Resumo do editor de áudio por job

**Files:**
- Modify: `src/liveclips/ondemand/jobs.py` (`__init__`, `_edited`, `_cuts`)
- Modify: `src/liveclips/main.py`
- Test: `tests/ondemand/test_jobs.py`

**Interfaces:**
- Produces: `OnDemandRunner(..., notice: Callable[[str, str, str], Awaitable[None]] | None = None)`. Ao fim dos tópicos de um job, se o editor falhou em algum corte, chama `notice("warn", "🎧 Job #N: editor de áudio", "não ajustou X de Y corte(s), usei o corte de texto")`, uma vez por job.

- [ ] **Step 1: Testes** (reutilizam `make` e os testes do editor em `tests/ondemand/test_jobs.py`, linhas ~475-600; veja `test_editor_failure_keeps_the_text_cut`, que faz `r.ops.edit = fails`)

```python
async def test_editor_summary_is_sent_once_per_job(db, tmp_path):
    r, notes, calls = make(db, tmp_path)
    sent = []

    async def notice(level, title, text):
        sent.append((level, title, text))

    r.notice = notice

    async def fails(*a, **k):
        return None

    r.ops.edit = fails
    jid = r.enqueue("https://youtu.be/x", "foca", 1, 2)
    await r.process(db.get_job(jid))
    assert len(sent) == 1
    level, title, text = sent[0]
    assert level == "warn" and f"Job #{jid}" in title
    assert "não ajustou 1 de 1 corte(s)" in text and "corte de texto" in text


async def test_no_summary_when_the_editor_worked(db, tmp_path):
    r, notes, calls = make(db, tmp_path)
    sent = []

    async def notice(level, title, text):
        sent.append(text)

    r.notice = notice

    async def fine(cfg, audio, words, a, b, why, rms, work, **k):
        return (a, b)

    r.ops.edit = fine
    jid = r.enqueue("https://youtu.be/x", "foca", 1, 2)
    await r.process(db.get_job(jid))
    assert sent == []


async def test_summary_failure_does_not_fail_the_job(db, tmp_path):
    r, notes, calls = make(db, tmp_path)

    async def boom(level, title, text):
        raise RuntimeError("Discord fora")

    r.notice = boom

    async def fails(*a, **k):
        return None

    r.ops.edit = fails
    jid = r.enqueue("https://youtu.be/x", "foca", 1, 2)
    await r.process(db.get_job(jid))
    assert db.get_job(jid)["state"] == "evaluating"
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/ondemand/test_jobs.py -q -k "summary"`
Expected: FAIL.

- [ ] **Step 3: Implementar**

No `__init__` do runner: parâmetro `notice=None` (no fim da lista de parâmetros) e `self.notice = notice`, `self._edit_stats: dict[int, list[int]] = {}`.

Em `_edited`, logo depois de `got = await self.ops.edit(...)`:

```python
        stats = self._edit_stats.setdefault(job["id"], [0, 0])  # [falhou, total]
        stats[1] += 1
        if got is None:
            stats[0] += 1
```

(antes de `if got is None: got = whole`). Em `_cuts`, logo depois do `for t in topics:` inteiro (antes do comentário `# 1) cria TODAS as linhas`), acrescente:

```python
        await self._edit_summary(job)
```

e o método:

```python
    async def _edit_summary(self, job: dict) -> None:
        failed, total = self._edit_stats.pop(job["id"], (0, 0))
        if not failed or self.notice is None:
            return
        try:
            await self.notice("warn", f"🎧 Job #{job['id']}: editor de áudio",
                              f"não ajustou {failed} de {total} corte(s), usei o corte de texto")
        except Exception as e:
            log.warning("resumo do editor do job %s não enviado: %s", job["id"], e)
```

No `main.py`, ao criar `OnDemandRunner(...)`, acrescente `notice=monitor.notice` aos argumentos nomeados.

- [ ] **Step 4: Rodar**

Run: `.venv/Scripts/python -m pytest tests/ondemand -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/liveclips/ondemand/jobs.py src/liveclips/main.py tests/ondemand/test_jobs.py
git commit -m "feat: resumo por job quando o editor de áudio não ajusta cortes" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 10: Painel em embed

**Files:**
- Modify: `src/liveclips/control/panel.py`, `src/liveclips/control/discord_bot.py` (`_panel_message`, `refresh_panel`), `src/liveclips/main.py` (`panel_status`)
- Test: `tests/control/test_panel.py`, `tests/control/test_panel_view.py`

**Interfaces:**
- Consumes: `panel_embed` (Task 1), `to_discord_embed` (Task 2).
- Produces: `Panel(runtime, configured, status_fields: Callable[[], list[tuple[str, str]]])`; `PanelState` ganha o campo `embed: EmbedData` (e `text` continua, com o mesmo conteúdo em texto, para quando não há Discord); `DiscordBot._panel_message(key, content, view, channel_name="painel", embed=None)`.

- [ ] **Step 1: Testes**

`tests/control/test_panel.py`: troque o `make` por

```python
def make(db, configured=("instagram", "tiktok"), **env):
    rt = RuntimeSettings(db, load_settings(env))
    panel = Panel(rt, list(configured), lambda: [("📥 Fila de aprovação", "2 aguardando")])
    return panel, rt
```

e acrescente:

```python
def test_state_has_an_embed_with_the_same_numbers(db):
    panel, rt = make(db)
    s = panel.state()
    fields = {n: v for n, v, _ in s.embed.fields}
    assert fields["Publicação"] == "▶️ ativa" and fields["Plataformas"] == "Reels, TikTok"
    assert fields["Nota mínima"] == "7" and fields["Clipes por live"] == "5"
    assert fields["📥 Fila de aprovação"] == "2 aguardando"
    assert "2 aguardando" in s.text and "5 por live" in s.text
```

Em `tests/control/test_panel_view.py`, a função `state(**kw)` cria `PanelState(text="t", ...)`: acrescente `embed=EmbedData(title="t")` ao `dict` base (`from liveclips.control.embeds import EmbedData`).

Teste do bot (acrescente em `tests/control/test_panel_view.py`):

```python
async def test_panel_message_sends_an_embed_and_saves_its_id(db):
    from types import SimpleNamespace
    from liveclips.control.discord_bot import DiscordBot
    from liveclips.control.embeds import EmbedData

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
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python -m pytest tests/control/test_panel.py tests/control/test_panel_view.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar `panel.py`**

Imports: `from .embeds import EmbedData, panel_embed`. `PanelState` ganha `embed: EmbedData` (último campo, sem default). `Panel.__init__` recebe `status_fields`. Troque `state`:

```python
    def state(self) -> PanelState:
        rt = self.runtime
        platforms = [(p, rt.platform_enabled(p), p in self.configured) for p in PLATFORMS]
        on = [PLATFORM_LABEL[p] for p, enabled, conf in platforms if enabled and conf]
        extra = self.status_fields()
        lines = [
            "## 🎛️ Painel Live Clips",
            f"Publicação: {'⏸️ pausada' if rt.paused() else '▶️ ativa'} · "
            f"plataformas: {', '.join(on) or 'nenhuma'} · nota mínima {rt.min_score():g} · até {rt.top_n()} por live",
            *(f"{name}: {value}" for name, value in extra),
        ]
        return PanelState(text="\n".join(lines), paused=rt.paused(),
                          min_score=rt.min_score(), top_n=rt.top_n(), platforms=platforms,
                          embed=panel_embed(rt.paused(), on, rt.min_score(), rt.top_n(), extra))
```

(renomeie `self.status_lines = status_lines` para `self.status_fields = status_fields`.)

- [ ] **Step 4: Implementar em `discord_bot.py`**

`_panel_message`: assinatura `(self, key, content, view, channel_name="painel", embed=None)`; monte os kwargs de conteúdo:

```python
        payload = ({"content": None, "embed": to_discord_embed(embed)} if embed is not None
                   else {"content": content[:2000]})
```

No `msg.edit(...)`: `await msg.edit(view=view, **payload)`. No envio novo: `msg = await channel.send(view=view, **payload)` quando houver embed; para o caso de texto o `send` não aceita `content=None` com embed vazio, então use:

```python
        if embed is not None:
            msg = await channel.send(embed=to_discord_embed(embed), view=view)
        else:
            msg = await channel.send(content[:2000], view=view)
```

(e no `edit`, o mesmo `payload`.) O teste acima passa `content=""` e espera `sent[0][0] is None`: com `channel.send(embed=..., view=...)` o `content` fica `None` por padrão, então a asserção vale.

Em `refresh_panel`, troque a tupla do primeiro item: `("panel:message_id", s.text, build_panel_view)` continua, mas a chamada passa o embed só na primeira mensagem. Reescreva o laço:

```python
            for key, content, build, embed in (
                    ("panel:message_id", s.text, build_panel_view, s.embed),
                    ("panel:platforms_message_id", "**Plataformas**", build_platforms_view, None)):
                try:  # um erro numa mensagem não impede a outra
                    await self._panel_message(key, content, build(s), embed=embed)
```

(o resto do laço fica igual).

- [ ] **Step 5: `main.py`**

Troque `panel_status` por:

```python
        def panel_status() -> list[tuple[str, str]]:
            day = local_day(utcnow()).isoformat()
            evals = int(float(db.kv_get(f"ai_evals:{day}", "0") or 0))
            waiting = db.count_awaiting()
            posts = db.publications_count_since(local_midnight_utc(utcnow()))
            ai = ("⚠️ fora do ar, tentando de novo" if pipeline.ai_down
                  else "⏸️ limite diário atingido: os cortes esperam até amanhã"
                  if pipeline.budget_exhausted() else "Gemini ✅")
            return [
                ("🔗 Sob demanda", ondemand.status_line().removeprefix("🔗 Sob demanda: ")),
                ("🧠 IA hoje", f"{evals}/{cfg.ai_daily_budget} avaliações · {ai}"),
                ("📥 Fila de aprovação", f"{waiting} aguardando"),
                ("📤 Publicados hoje", str(posts)),
            ]
```

- [ ] **Step 6: Rodar tudo**

Run: `.venv/Scripts/python -m pytest -q` e `.venv/Scripts/python -c "import liveclips.main"`
Expected: toda a suíte PASS e import sem erro.

- [ ] **Step 7: Commit**

```bash
git add src/liveclips tests
git commit -m "feat: painel em embed com campos fixos (publicação, plataformas, nota, IA, fila)" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 11: Verificação final da etapa 1

**Files:** nenhum novo.

- [ ] **Step 1:** Rodar a suíte inteira: `.venv/Scripts/python -m pytest -q`. Esperado: tudo verde (a base antes desta etapa tinha 420 passando e 5 pulados; o número sobe com os testes novos).
- [ ] **Step 2:** `grep -rn "finished_view\|status_lines\|\"logs\"" src tests` não pode achar uso vivo (só o `LEGACY_KEYS` em `channels.py` e o teste da migração).
- [ ] **Step 3:** Conferir no `.env.example` e na spec que o `#logs` virou `#alertas`.
- [ ] **Step 4:** Lembrar o admin de dar a permissão **Gerenciar threads** ao bot (sem ela a thread só é arquivada) e de reconstruir o app: `docker compose up -d --build app`.
