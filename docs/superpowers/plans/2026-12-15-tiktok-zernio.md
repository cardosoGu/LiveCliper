# TikTok pelo Zernio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `TIKTOK_MODE=zernio` publica o corte aprovado no TikTok, público e com legenda, na hora ou agendado.

**Architecture:** Publicador novo com o mesmo `name = "tiktok"`, falando com a API v2 do Zernio por `httpx`. O agendador e o card passam a perguntar ao publicador se ele agenda, em vez de assumir só o YouTube.

**Tech Stack:** Python, `httpx`, `respx`, `pytest` (`uv run pytest -q`).

Especificação: `docs/superpowers/specs/2026-12-15-tiktok-zernio-design.md`.

## Global Constraints

- Nada é publicado sem a aprovação do admin.
- Português em textos, comentários, docstrings e commits.
- Testes sem rede: `respx` e `sleep` injetado.
- Base `https://api.zernio.com/v2`; `privacyLevel=PUBLIC_TO_EVERYONE`; legenda até 2200.
- Mensagens de erro sem chave, sem URL assinada e sem `; `.
- `post_id` gravado é `zernio:<id>`.

---

### Task 1: Publicador e configuração

**Files:** Create `src/liveclips/publishing/platforms/zernio.py`, `tests/publishing/test_zernio.py`; Modify `core/config.py`, `publishing/platforms/__init__.py`, `.env.example`.

**Interfaces (Produces):** `ZernioTikTokPublisher(api_key, http, account_id="", sleep=asyncio.sleep, now_fn=utcnow)`, atributos `name="tiktok"`, `needs_public_url=False`, `schedules=True`; `async publish(job) -> PostResult`; `async delete(post_id) -> bool`; `API` (URL base). `Settings.zernio_api_key`, `Settings.zernio_tiktok_account_id`.

- [ ] **Step 1: testes** em `tests/publishing/test_zernio.py` (arquivo completo no commit): envio imediato (upload sem a chave no PUT, corpo do post, `post_id` `zernio:p1`, URL); agendamento (`scheduledFor`, sem `publishNow`, sem consulta); horário passado publica na hora; descoberta de conta e erro com zero/duas contas; falha da plataforma sem `; `; consulta sem fim conta como enviado; repetição após queda reusa upload e chave; resposta definitiva não reusa; `delete`; `build_publishers` e `load_settings`.
- [ ] **Step 2:** `uv run pytest tests/publishing/test_zernio.py -q` → FAIL (`ImportError`).
- [ ] **Step 3:** implementar o publicador, as duas variáveis, o modo `zernio` e o registro (aviso no log sem a chave).
- [ ] **Step 4:** `uv run pytest tests/publishing tests/core -q` → PASS.
- [ ] **Step 5:** commit `feat: publicador do TikTok pelo Zernio`.

### Task 2: Agendador

**Files:** Modify `publishing/scheduler.py`; Test `tests/publishing/test_scheduler_zernio.py`.

**Interfaces:** Consumes `publisher.schedules`. Produces `unscheduled_note(platform) -> str`; `UNSCHEDULED_NOTE` continua sendo a nota do YouTube.

- [ ] **Step 1: testes**: TikTok que agenda e não confirmou gera a nota do TikTok; TikTok sem `schedules` (rascunho) não gera nota; série agendada manda à Parte 2 o horário pedido e à Parte 1 dois minutos depois; publicador sem o atributo recebe o mesmo horário nas duas.
- [ ] **Step 2:** rodar → FAIL.
- [ ] **Step 3:** `_job_for(job, c, publisher)` aplica o deslocamento; `_check_scheduled(c, job, r, now, publisher)`; `publish_to` remove só a nota da própria plataforma.
- [ ] **Step 4:** `uv run pytest tests/publishing -q` → PASS.
- [ ] **Step 5:** commit `feat: agendamento do TikTok no agendador`.

### Task 3: Card, registro e main

**Files:** Modify `control/approval.py`, `control/embeds.py`, `main.py`; Test `tests/control/test_approval_zernio.py`.

**Interfaces:** Produces `ApprovalDesk(..., tiktok_zernio: bool = False)`; consome o prefixo `zernio:` de `post_id` e `PostResult.scheduled_at`.

- [ ] **Step 1: testes**: confirmação de horário com só TikTok e com os dois; linha `TikTok 🕒 agendado para` e depois `TikTok ✅ enviado pelo Zernio`; sem o aviso "publique as partes"; `published_embed` com Zernio.
- [ ] **Step 2:** rodar → FAIL.
- [ ] **Step 3:** `_scheduling()` devolve os rótulos que agendam; `_tiktok_line(c, pub)`; `main.py` passa `tiktok_zernio`.
- [ ] **Step 4:** `uv run pytest -q` → PASS.
- [ ] **Step 5:** commit `feat: card mostra o TikTok agendado pelo Zernio`.

### Task 4: Documentação

**Files:** Modify `README.md`, `docs/como-funciona.md`, `docs/run-local.md`.

- [ ] Passo a passo da conta, chave, variáveis, limites (post agendado que falha só aparece no painel do Zernio; publicado não se apaga; horário só aparece com YouTube `public` ou TikTok `zernio`).
- [ ] `uv run pytest -q` e commit `docs: TikTok pelo Zernio`.
