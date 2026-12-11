# Agendar a publicação no YouTube (etapa 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ao aprovar um clipe o admin pode informar um horário; o vídeo sobe no YouTube como agendado (`publishAt`) e o registro mostra o horário.

**Architecture:** Um parser puro (`control/schedule.py`) lê o horário digitado. O horário vira `candidates.publish_at` (UTC), segue no `PublishJob` e só o `YouTubePublisher` o usa. O botão ✅ Aprovar abre um formulário com o campo de horário.

**Tech Stack:** Python 3.12, discord.py, google-api-python-client, pytest.

Spec: `docs/superpowers/specs/2026-12-11-logs-e-embeds-design.md` (decisão S1). **Pré-requisito:** etapas 1 e 2 mescladas (existe `approved_record` em `embeds.py`, `ApprovalDesk._move_to_record`, `record_message_id`).

## Global Constraints

- Tudo em português. Commits terminam com `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Testes: `.venv/Scripts/python -m pytest <alvo> -q`.
- Fuso do admin: `America/Sao_Paulo` (`core.timeutil.TZ`); no banco tudo em UTC.
- Horário mínimo: 5 minutos no futuro. Formatos: `21:30`, `hoje 21:30`, `amanhã 18:00`, `12/12 18:00`, `12/12/2026 18:00`. Vazio = publicar na hora.
- Só o YouTube agenda. Instagram e TikTok ignoram o horário e seguem como hoje.
- Série: todas as partes levam o mesmo horário.
- Nunca imprimir segredos.

---

### Task 1: Parser de horário (`control/schedule.py`)

**Files:**
- Create: `src/liveclips/control/schedule.py`
- Test: `tests/control/test_schedule.py`

**Interfaces:**
- Produces: `ScheduleError(Exception)`; `parse_schedule(text: str, now: datetime) -> datetime | None` (UTC; `None` se vazio; lança `ScheduleError` com mensagem para o admin); `fmt_local(dt: datetime) -> str` (`"12/12 18:00"` no fuso de SP).

- [ ] **Step 1: Testes**

```python
from datetime import datetime, timezone

import pytest

from liveclips.control.schedule import ScheduleError, fmt_local, parse_schedule

NOW = datetime(2026, 12, 11, 23, 0, tzinfo=timezone.utc)  # 20:00 em São Paulo


def utc(d, h, m):
    return datetime(2026, 12, d, h, m, tzinfo=timezone.utc)


def test_empty_means_publish_now():
    assert parse_schedule("", NOW) is None
    assert parse_schedule("   ", NOW) is None


def test_time_only_today_or_tomorrow_if_already_passed():
    assert parse_schedule("21:30", NOW) == utc(12, 0, 30)  # hoje 21:30 SP
    assert parse_schedule("19:00", NOW) == utc(12, 22, 0)  # já passou: amanhã 19:00 SP


def test_words_and_dates():
    assert parse_schedule("hoje 22h00", NOW) == utc(12, 1, 0)
    assert parse_schedule("amanhã 18:00", NOW) == utc(12, 21, 0)
    assert parse_schedule("amanha às 18:00", NOW) == utc(12, 21, 0)
    assert parse_schedule("12/12 18:00", NOW) == utc(12, 21, 0)
    assert parse_schedule("1/1/2027 09:00", NOW) == datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)


def test_date_without_year_that_passed_goes_to_next_year():
    assert parse_schedule("10/12 09:00", NOW) == datetime(2027, 12, 10, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("bad", ["amanhã", "25:00", "21:61", "32/12 10:00", "banana 10:00",
                                 "12-12 10:00"])
def test_invalid_text_is_explained(bad):
    with pytest.raises(ScheduleError) as e:
        parse_schedule(bad, NOW)
    assert "21:30" in str(e.value) or "inválid" in str(e.value)


def test_too_soon_or_past_is_refused():
    with pytest.raises(ScheduleError) as e:
        parse_schedule("hoje 20:02", NOW)
    assert "5 minutos" in str(e.value)
    with pytest.raises(ScheduleError):
        parse_schedule("11/12/2026 10:00", NOW)


def test_fmt_local():
    assert fmt_local(utc(12, 21, 0)) == "12/12 18:00"
```

- [ ] **Step 2: Rodar e ver falhar** — `.venv/Scripts/python -m pytest tests/control/test_schedule.py -q` → FAIL.

- [ ] **Step 3: Implementar**

```python
"""Horário digitado pelo admin (fuso de São Paulo) para agendar o post no YouTube."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from ..core.timeutil import TZ

MIN_AHEAD = timedelta(minutes=5)
HINT = "Horário inválido. Exemplos: 21:30 · hoje 21:30 · amanhã 18:00 · 12/12 18:00"


class ScheduleError(Exception):
    pass


def parse_schedule(text: str, now: datetime) -> datetime | None:
    s = " ".join((text or "").lower().replace("às", " ").replace(" as ", " ").split())
    if not s:
        return None
    m_time = re.search(r"(\d{1,2})[:h](\d{2})", s)
    if not m_time:
        raise ScheduleError(HINT)
    hh, mm = int(m_time[1]), int(m_time[2])
    if hh > 23 or mm > 59:
        raise ScheduleError(HINT)
    rest = (s[:m_time.start()] + " " + s[m_time.end():]).strip()
    local = now.astimezone(TZ)
    day = local.date()
    if rest in ("", "hoje"):
        pass
    elif rest in ("amanhã", "amanha"):
        day += timedelta(days=1)
    else:
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", rest)
        if not m:
            raise ScheduleError(HINT)
        year = int(m[3]) if m[3] else local.year
        try:
            day = date(year, int(m[2]), int(m[1]))
        except ValueError:
            raise ScheduleError(HINT) from None
        if not m[3] and day < local.date():
            day = day.replace(year=year + 1)
    at = datetime(day.year, day.month, day.day, hh, mm, tzinfo=TZ)
    if rest == "" and at <= local + MIN_AHEAD:
        at += timedelta(days=1)  # só "19:00" e o horário já passou: amanhã
    at_utc = at.astimezone(timezone.utc)
    if at_utc < now + MIN_AHEAD:
        raise ScheduleError("Esse horário já passou: precisa ser daqui a pelo menos 5 minutos.")
    return at_utc


def fmt_local(dt: datetime) -> str:
    return dt.astimezone(TZ).strftime("%d/%m %H:%M")
```

Observação: o teste `"hoje 20:02"` falha como esperado porque 20:02 em SP é menos de 5 min depois de 20:00; `"10/12 09:00"` já passou e sem ano vira 2027.

- [ ] **Step 4: Rodar e commitar**

```bash
.venv/Scripts/python -m pytest tests/control/test_schedule.py -q
git add src/liveclips/control/schedule.py tests/control/test_schedule.py
git commit -m "feat: leitura do horário de agendamento digitado pelo admin" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Coluna `publish_at` e `publishAt` no YouTube

**Files:**
- Modify: `src/liveclips/core/models.py`, `src/liveclips/core/db.py`, `src/liveclips/publishing/platforms/base.py`, `src/liveclips/publishing/platforms/youtube.py`
- Test: `tests/core/test_db.py`, `tests/publishing/test_youtube_schedule.py`

**Interfaces:**
- Produces: `Candidate.publish_at: datetime | None = None` (coluna `candidates.publish_at`, texto ISO UTC, mesmo tratamento das outras datas do modelo); `PublishJob.publish_at: datetime | None = None` (último campo); `YouTubePublisher` com `publish_at` futuro envia `status.privacyStatus="private"` e `status.publishAt="<ISO UTC com Z>"`.

- [ ] **Step 1: Testes**

`tests/core/test_db.py`:

```python
def test_publish_at_roundtrip(db):
    from datetime import datetime, timezone
    from factories import make_candidate
    c = make_candidate()
    db.insert_candidate(c)
    assert db.get(c.id).publish_at is None
    at = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    c.publish_at = at
    db.update(c)
    assert db.get(c.id).publish_at == at
```

`tests/publishing/test_youtube_schedule.py`:

```python
from datetime import datetime, timedelta, timezone
from pathlib import Path

from liveclips.publishing.platforms import PublishJob, YouTubePublisher


class FakeVideos:
    def __init__(self):
        self.body = None

    def insert(self, part, body, media_body):
        self.body = body

        class Req:
            def next_chunk(self_inner):
                return None, {"id": "yid"}
        return Req()


def make(monkeypatch):
    pub = YouTubePublisher("i", "s", "r", "public")
    videos = FakeVideos()
    monkeypatch.setattr(pub, "_service", lambda: type("S", (), {"videos": lambda s: videos})())
    monkeypatch.setattr("googleapiclient.http.MediaFileUpload", lambda *a, **k: object())
    return pub, videos


async def test_future_publish_at_uploads_private_with_publish_at(monkeypatch, tmp_path):
    pub, videos = make(monkeypatch)
    at = datetime.now(timezone.utc) + timedelta(hours=2)
    await pub.publish(PublishJob(tmp_path / "v.mp4", "", "leg", "Título", publish_at=at))
    status = videos.body["status"]
    assert status["privacyStatus"] == "private"
    assert status["publishAt"] == at.strftime("%Y-%m-%dT%H:%M:%S.000Z")


async def test_no_publish_at_keeps_the_configured_privacy(monkeypatch, tmp_path):
    pub, videos = make(monkeypatch)
    await pub.publish(PublishJob(tmp_path / "v.mp4", "", "leg", "Título"))
    assert videos.body["status"]["privacyStatus"] == "public"
    assert "publishAt" not in videos.body["status"]


async def test_past_publish_at_is_ignored(monkeypatch, tmp_path):
    pub, videos = make(monkeypatch)
    at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await pub.publish(PublishJob(tmp_path / "v.mp4", "", "leg", "T", publish_at=at))
    assert "publishAt" not in videos.body["status"]
```

(Se `tests/publishing/` não existir, crie com `__init__.py` seguindo as outras pastas de teste.)

- [ ] **Step 2: Rodar e ver falhar** — `.venv/Scripts/python -m pytest tests/core/test_db.py tests/publishing -q` → FAIL.

- [ ] **Step 3: Implementar**

`models.py`: `publish_at: datetime | None = None  # YouTube: horário agendado (UTC)`. `db.py`: `"publish_at": "TEXT"` em `_NEW_COLUMNS` e o mesmo tratamento de `updated_at`/datas em `_COLS`, `_to_row`, `_from_row` (ISO na gravação, `parse_iso` na leitura, `None` preservado) — copie como o projeto trata `created_at`, mas aceitando `None`.

`base.py`: `from datetime import datetime`; em `PublishJob` acrescente `publish_at: datetime | None = None` depois de `title`.

`youtube.py`: no começo de `call()`:

```python
            from datetime import datetime, timezone

            status = {"privacyStatus": self.privacy, "selfDeclaredMadeForKids": False}
            if job.publish_at is not None and job.publish_at > datetime.now(timezone.utc):
                status["privacyStatus"] = "private"  # o YouTube exige privado + publishAt
                status["publishAt"] = job.publish_at.astimezone(timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%S.000Z")
```

e no `body` use `"status": status`.

- [ ] **Step 4: Rodar e commitar**

```bash
.venv/Scripts/python -m pytest tests/core tests/publishing -q
git add src/liveclips tests
git commit -m "feat: coluna publish_at e envio agendado (publishAt) no YouTube" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Scheduler repassa o horário e o registro mostra o agendamento

**Files:**
- Modify: `src/liveclips/publishing/scheduler.py` (`publish`, `publish_to`), `src/liveclips/control/embeds.py` (`approved_record`), `src/liveclips/control/approval.py` (`_publication_lines`, `_move_to_record`, `on_status`, `status_line`)
- Test: `tests/publishing/test_scheduler.py`, `tests/control/test_embeds.py`, `tests/control/test_approval.py`

**Interfaces:**
- Consumes: `Candidate.publish_at`, `PublishJob.publish_at` (Task 2), `fmt_local` (Task 1).
- Produces: `PublishJob(..., publish_at=c.publish_at)` em `Scheduler.publish` e em `publish_to`; `approved_record(c, verdict, lines, origin, failures="", scheduled: str = "")`: com `scheduled` e sem `lines`, o campo Publicação diz `🕒 agendado para <scheduled>`; a cor é `BLUE` até haver envio; o `ApprovalDesk` usa `fmt_local(c.publish_at)`. Linha do YouTube depois do envio: `Shorts 🕒 agendado para 12/12 18:00 · <link>`.

- [ ] **Step 1: Testes**

`tests/control/test_embeds.py`:

```python
def test_approved_record_shows_the_schedule():
    c = make_candidate(ai_score=8.0)
    waiting = E.approved_record(c, V, [], "o", scheduled="12/12 18:00")
    assert fields(waiting)["Publicação"] == "🕒 agendado para 12/12 18:00" and waiting.color == E.BLUE
```

`tests/control/test_approval.py` (usa `make_desk`/`awaiting`; aprovação com horário é a Task 4, aqui grave `publish_at` direto):

```python
async def test_record_line_for_a_scheduled_youtube_post(db, tmp_path):
    from datetime import datetime, timezone
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("approve", c.id)
    got = db.get(c.id)
    got.state = State.PUBLISHED
    got.publish_at = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    db.update(got)
    db.record_publication(c.id, "youtube", "yid", "https://youtube.com/shorts/yid", got.created_at)
    await desk.on_status(got)
    text = str(t.record_edits[-1][2].fields)
    assert "🕒 agendado para 12/12 18:00" in text and "https://youtube.com/shorts/yid" in text
```

`tests/publishing/test_scheduler.py` (siga o estilo dos testes existentes do arquivo para montar `Scheduler` com um publicador falso): acrescente um teste que aprova um clipe com `publish_at` futuro e confirma que o publicador falso recebeu `job.publish_at == c.publish_at`, e outro em que o clipe sem horário gera `job.publish_at is None`.

- [ ] **Step 2: Rodar e ver falhar** — `.venv/Scripts/python -m pytest tests/control tests/publishing -q` → FAIL.

- [ ] **Step 3: Implementar**

`scheduler.py`: em `publish`, `job = PublishJob(Path(c.vertical_path), url, caption, <título já existente>, publish_at=c.publish_at)`; faça o mesmo no `PublishJob` de `publish_to`.

`embeds.py`: `approved_record(..., failures: str = "", scheduled: str = "")`; o campo `Publicação` passa a `"\n".join(lines)` se houver linhas, senão `f"🕒 agendado para {scheduled}"` se houver `scheduled`, senão `"na fila de publicação"`.

`approval.py`: importe `from .schedule import fmt_local`. Em `_publication_lines`, para a plataforma `youtube` com `c.publish_at` use `f"{label} 🕒 agendado para {fmt_local(c.publish_at)} · {p['url']}"`. Em `_move_to_record` (canal `aprovados`) passe `scheduled=fmt_local(first.publish_at) if first.publish_at else ""`; em `on_status` (ramo do registro) faça o mesmo. Em `status_line`, no ramo `APPROVED`, acrescente ` · 🕒 YouTube agendado para …` quando houver `publish_at`.

- [ ] **Step 4: Rodar e commitar**

```bash
.venv/Scripts/python -m pytest tests -q
git add src/liveclips tests
git commit -m "feat: o horário agendado segue para o YouTube e aparece no registro" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Formulário de aprovação com horário

**Files:**
- Modify: `src/liveclips/control/approval.py` (`handle` ganha `schedule`), `src/liveclips/control/discord_bot.py` (`ApproveModal`, `on_interaction`)
- Test: `tests/control/test_approval.py`, `tests/control/test_approve_modal.py`

**Interfaces:**
- Consumes: `parse_schedule`, `ScheduleError`, `fmt_local` (Task 1).
- Produces: `ApprovalDesk.handle(action, candidate_id, note="", schedule: datetime | None = None)`: ao aprovar grava `publish_at=schedule` em todas as partes do grupo; resposta `"✅ Aprovado: entrou na fila."` ou `"✅ Aprovado: YouTube agendado para 12/12 18:00; as outras plataformas saem agora."`. `ApproveModal(desk, candidate_id)` com um campo de texto opcional "Horário no YouTube (vazio = agora)"; o botão ✅ Aprovar abre o modal em vez de aprovar direto.

- [ ] **Step 1: Testes**

`tests/control/test_approval.py`:

```python
async def test_approve_with_schedule_saves_publish_at_and_says_so(db, tmp_path):
    from datetime import datetime, timezone
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    at = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    msg = await desk.handle("approve", c.id, schedule=at)
    assert db.get(c.id).publish_at == at
    assert msg == "✅ Aprovado: YouTube agendado para 12/12 18:00; as outras plataformas saem agora."
    assert "agendado para 12/12 18:00" in str(t.records[0][1].fields)


async def test_series_approve_with_schedule_sets_every_part(db, tmp_path):
    from datetime import datetime, timezone
    desk, t, _ = make_desk(db, tmp_path)
    for n in (1, 2):
        awaiting(db, clip_id=f"p{n}", series_id="s1", part=n, parts=2)
    await desk.tick()
    at = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    await desk.handle("approve", db.series_parts("s1")[0].id, schedule=at)
    assert {p.publish_at for p in db.series_parts("s1")} == {at}


async def test_discard_ignores_schedule(db, tmp_path):
    from datetime import datetime, timezone
    desk, t, _ = make_desk(db, tmp_path)
    c = awaiting(db)
    await desk.tick()
    await desk.handle("discard", c.id, schedule=datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc))
    assert db.get(c.id).publish_at is None
```

`tests/control/test_approve_modal.py`:

```python
from types import SimpleNamespace

from liveclips.control.discord_bot import ApproveModal


class FakeDesk:
    def __init__(self):
        self.calls = []

    async def handle(self, action, cid, note="", schedule=None):
        self.calls.append((action, cid, schedule))
        return "✅ Aprovado: entrou na fila."


def interaction():
    sent = []

    async def defer(**kw):
        pass

    async def followup(text, **kw):
        sent.append(text)

    return (SimpleNamespace(response=SimpleNamespace(defer=defer),
                            followup=SimpleNamespace(send=followup)), sent)


async def test_empty_time_approves_now():
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    modal.when._value = ""
    inter, sent = interaction()
    await modal.on_submit(inter)
    assert desk.calls == [("approve", 7, None)] and sent == ["✅ Aprovado: entrou na fila."]


async def test_invalid_time_is_explained_and_nothing_is_approved():
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    modal.when._value = "banana"
    inter, sent = interaction()
    await modal.on_submit(inter)
    assert desk.calls == [] and "Horário inválido" in sent[0]


async def test_valid_time_is_passed_as_utc_datetime():
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    modal.when._value = "amanhã 18:00"
    inter, sent = interaction()
    await modal.on_submit(inter)
    [(action, cid, schedule)] = desk.calls
    assert schedule is not None and schedule.tzinfo is not None
```

- [ ] **Step 2: Rodar e ver falhar** — `.venv/Scripts/python -m pytest tests/control -q` → FAIL.

- [ ] **Step 3: Implementar**

`approval.py`: assinatura `async def handle(self, action, candidate_id, note="", schedule=None)`. No ramo `approve`, antes de gravar: `p.publish_at = schedule` para cada parte do grupo (junto de `p.state = State.APPROVED`); a resposta:

```python
            if schedule is not None:
                return (f"✅ Aprovado: YouTube agendado para {fmt_local(schedule)}; "
                        "as outras plataformas saem agora.")
            return "✅ Aprovado: entrou na fila."
```

Mantenha a ordem: `_move_to_record(group, "aprovados")` roda depois de gravar `publish_at`, para o registro já mostrar o horário. O ramo `discard` não usa `schedule`.

`discord_bot.py`: importe `from datetime import ...` se faltar, `from ..core.timeutil import utcnow`, `from .schedule import ScheduleError, parse_schedule`. Modal:

```python
class ApproveModal(discord.ui.Modal, title="Aprovar clipe"):
    """Horário opcional: o YouTube agenda; as outras plataformas saem na hora."""

    def __init__(self, desk: ApprovalDesk, candidate_id: int):
        super().__init__(timeout=600)
        self.desk = desk
        self.candidate_id = candidate_id
        self.when = discord.ui.TextInput(
            label="Horário no YouTube (vazio = agora)",
            placeholder="ex.: 21:30 · amanhã 18:00 · 12/12 18:00",
            max_length=40, required=False)
        self.add_item(self.when)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            schedule = parse_schedule(str(self.when.value), utcnow())
        except ScheduleError as e:
            await interaction.followup.send(str(e)[:2000], ephemeral=True)
            return
        try:
            msg = await self.desk.handle("approve", self.candidate_id, schedule=schedule)
        except Exception as e:
            log.exception("aprovar o clipe %s falhou", self.candidate_id)
            msg = f"Erro ao aprovar: {e}"
        await interaction.followup.send(msg[:2000], ephemeral=True)
```

Em `on_interaction`, junto do ramo `action == "discard"`, acrescente antes do `defer` geral:

```python
            if action == "approve":
                await interaction.response.send_modal(ApproveModal(self.desk, cid))
                return
```

(o ramo `approve` do `desk.handle` continua valendo para chamadas diretas e testes).

- [ ] **Step 4: Rodar tudo e commitar**

```bash
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -c "import liveclips.main"
git add src/liveclips tests
git commit -m "feat: aprovar abre formulário com horário para agendar o YouTube" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Verificação final

- [ ] Suíte inteira verde e import do `main` sem erro.
- [ ] Teste real, depois do deploy: aprovar um clipe com horário daqui a ~10 minutos e conferir no YouTube Studio se o vídeo aparece como "Agendado" e se publica sozinho. Se o YouTube mantiver o vídeo privado (projeto não auditado), registrar isso na spec e avisar o admin.
- [ ] Lembrar: o horário vale só para o YouTube; Instagram sai na hora e o TikTok continua indo para a caixa de entrada do app.
