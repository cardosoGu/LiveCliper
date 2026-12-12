# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

LiveCliper recebe no Discord o link de um vídeo ou live, corta os melhores momentos, avalia com IA
e publica no Reels, Shorts e TikTok. Como usar: [README.md](README.md). Como funciona:
[docs/como-funciona.md](docs/como-funciona.md). Configuração: [docs/run-local.md](docs/run-local.md).

## Comandos

```bash
uv sync                                               # dependências
uv run pytest -q                                      # todos os testes
uv run pytest tests/control/test_approval.py -q       # um arquivo
uv run pytest tests/control -q -k schedule            # por nome do teste
docker compose up -d --build                          # sobe (ou `yarn dev`, que também mostra os logs)
docker compose logs -f app
```

Não há linter nem checagem de tipos configurados. O `package.json` só guarda atalhos; o app é Python.

O código é copiado para a imagem Docker: depois de mudar algo em `src/`, rode `up -d --build`
(`restart` mantém o código antigo).

## Regras

- **Nada é publicado sem a aprovação do admin.** Nenhum caminho leva um corte a `APPROVED` sozinho.
- **Português** em textos para o usuário, comentários, docstrings, documentação e commits
  (`feat:`, `fix:`, `docs:`, `test:`).
- **Testes não usam rede nem Discord.** yt-dlp, APIs e IA entram por injeção (`OnDemandOps`,
  `now_fn`, `sleep`, transportes falsos) ou são simulados com `respx`. Código novo que fala com o
  mundo externo precisa de um ponto de injeção igual.
- **Lógica fora do bot.** `control/approval.py`, `monitor.py`, `panel.py` e `streamers.py` não
  dependem do Discord; `discord_bot.py` só adapta eventos, botões e formulários.
- Mantenha o log do `httpx`/`httpcore` em `WARNING` (`main.py`): em `INFO` ele registra a URL, que no
  Instagram leva o token.
- Mudou o comportamento que o usuário vê? Atualize `docs/como-funciona.md` (e o README, se mudar o
  uso). O README é curto de propósito: detalhe vai para `docs/`.

## Arquitetura

É um processo só (`main.py`), com laços `asyncio` supervisionados que se coordenam pelo **estado no
SQLite**. As chamadas diretas entre eles são poucas e ligadas em `main.py` (o `ApprovalDesk` usa o
`Scheduler` para renderizar e reenviar, e o `Scheduler` avisa o card por `on_status`).

```
jobs:       queued → running → evaluating → done | failed
            (waiting_ai quando a IA ou o Groq caem; cancelling → cancelled)
candidates:
  corte        FAILED (provisório) → DETECTED → PROCESSING
  avaliação    → REJECTED_AI | RESERVE | AWAITING_APPROVAL   (RESERVE → AWAITING_APPROVAL)
  decisão      AWAITING_APPROVAL → APPROVED | DISCARDED
  publicação   APPROVED → PUBLISHED → DELETED (botão 🗑️)
```

Todo corte nasce como `FAILED` com o motivo `CUTTING_REASON` e só vira `DETECTED` depois de
recortado: ao consultar falhas, não conte esses. Cancelar um job e expirar a reserva (7 dias)
também levam a `DISCARDED`.

| Laço | Faz |
|---|---|
| `ondemand/jobs.py` `OnDemandRunner` | um pedido por vez: baixa, transcreve, escolhe e corta; promove os N melhores |
| `processing/pipeline.py` | avalia os `DETECTED` com o Gemini (não baixa nem renderiza) |
| `control/approval.py` `ApprovalDesk` | renderiza e posta o card dos `AWAITING_APPROVAL` |
| `publishing/scheduler.py` | publica os `APPROVED` nas plataformas ligadas |

Plataforma nova: implementar a interface de `publishing/platforms/base.py` e registrar em
`build_publishers`, em `PLATFORMS` (`control/runtime.py`) e nos dois `PLATFORM_LABEL`
(`control/approval.py` e `control/panel.py`; sem o do painel dá `KeyError`).

## Cuidados ao mudar

- **Reinício no meio de tudo.** As etapas do job guardam resultado em `data/jobs/<id>/` e são
  puladas se o arquivo existe; botões usam `custom_id` estável (`timeout=None`). Mantenha as duas
  coisas.
- **Corrida com os outros laços.** Depois de um `await`, o objeto em memória pode estar velho:
  releia com `db.get`. Em aprovar e descartar, estado novo e id do registro vão no mesmo
  `db.update`, depois de falar com o Discord.
- **SQLite é do event loop.** Não consulte o banco de dentro de `asyncio.to_thread`; leia antes e
  passe os dados.
- **Coluna nova em `candidates`:** `SCHEMA`, `_NEW_COLUMNS` e `_COLS` em `core/db.py`, mais o campo
  em `Candidate`. Coluna de data precisa também ser convertida em `_from_row`. Há colunas e estados legados do antigo modo em tempo real: bancos existentes
  dependem deles.
- **Configuração:** variável nova passa por `core/config.py` e `.env.example`. O que o admin muda
  pelo Discord fica na tabela `kv` e vale mais que o `.env` (`control/runtime.py`).
- **Séries** (até 2 partes) têm o mesmo `series_id`: a Parte 1 é avaliada e decide por todas, há um
  card só, e a publicação vai da última para a primeira.
- **Datas** em UTC no banco; "dia" (orçamentos, limites) e horários digitados usam
  `America/Sao_Paulo` (`core/timeutil.py`).
- **Canal novo do Discord:** uma linha em `control/channel_spec.py`. Para aceitar o ID pelo `.env`,
  também `discord_channel_ids` em `core/config.py` e `.env.example`.

Specs e planos de cada etapa ficam em `docs/superpowers/`. São registro histórico: em caso de
divergência, vale o código.
