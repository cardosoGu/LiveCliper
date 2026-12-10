# Qualidade dos cortes (nota, corte, título, enquadramento) — Plano de implementação

> **Para agentes:** SUB-SKILL OBRIGATÓRIA: use superpowers:subagent-driven-development (recomendado) ou superpowers:executing-plans para executar este plano tarefa a tarefa. Os passos usam checkbox (`- [ ]`).

**Goal:** Fazer o sob demanda escolher, cortar, intitular e enquadrar os clipes como o público da comunidade do streamer enxerga um clipe bom (ex.: corte 20 do El Gato, em que nenhum trecho passou da nota mínima 8).

**Architecture:** Quase tudo é calibração de prompt (`ai/prompt.py`, `ondemand/topics.py`) mais três ajustes de código: janela de corte curta ao redor do pico (`ondemand/snap.py`, `ondemand/jobs.py`), decisão de enquadramento por "tela relevante?" com um novo layout só-câmera (`ai/verdict.py`, `processing/layout.py`, `processing/ffmpeg.py`) e uma checagem local de rosto antes do render (`processing/faces.py`). Um conjunto rotulado de clipes (`scripts/calibrate_ai.py`) serve de critério de aceite dos prompts.

**Tech Stack:** Python 3.12, pydantic, pytest (asyncio em modo auto), FFmpeg (só no container), Gemini (google-genai), OpenCV headless (novo, só para detectar rosto), SQLite.

## Global Constraints

- Textos para o público e prompts em **português do Brasil**. Texto que vai para a tela **sem emoji** (a fonte Montserrat não desenha emoji); legenda de post pode ter 1 a 2 emojis.
- Título na tela: **no máximo ~30 caracteres**, 18 por linha, até 3 linhas (`wrap_title`); título é MAIÚSCULO na renderização.
- Mínimo de nota padrão passa a **7** (`AI_MIN_SCORE`), no `.env`, no padrão do código e no kv `min_score` do banco.
- O orçamento diário de IA (`AI_DAILY_BUDGET=300`) **não muda**.
- Rodar testes com `.venv/Scripts/python.exe -m pytest <alvo> -q` a partir de `C:\TRABALHO\Live-Clips`. **FFmpeg não existe nesta máquina** (só no container): testes de render real ficam `skipped` aqui.
- O Gemini pode devolver 503 (sobrecarga, não é cota); scripts que chamam o Gemini devem tentar de novo.
- Veredictos antigos (sem `screen_relevant`) devem continuar renderizando como antes.
- Mensagens de commit em português, terminando com a linha `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` (passe como segundo `-m`).
- YAGNI: **fora do escopo** (o usuário recusou): registrar `usage_metadata` e testar `media_resolution` do Gemini.

## Mapa: ponto discutido → tarefa

| Ponto discutido | Tarefa |
|---|---|
| Selo "PARTE 1/2" escondido no topo | 1 |
| Corte 8 é exigente demais → mínimo 7 | 2 |
| Verificar se a IA está certa (conjunto rotulado) | 3 |
| IA não vê o que a comunidade acha bom (streamer se dando mal, piada interna, "na dúvida nota menor") | 4 |
| Segurança: automutilação/CVV (2462) e ofensa a deficiência (2459) | 4 |
| Títulos robotizados → tom Gen Z; legenda; "PARTE 2" como título | 5 |
| Corte com espera demais nas bordas (alvo 15–35 s) | 6 |
| Enquadramento: tela relevante? senão só a câmera | 7, 8 |
| Streamer fora de quadro (2427) → checar rosto antes de renderizar | 9 |
| Reavaliar o corte 20 e verificação final | 10 |

## Estrutura de arquivos

| Arquivo | Responsabilidade | Tarefas |
|---|---|---|
| `src/liveclips/processing/ffmpeg.py` | selo da série; `_tail`, `cam_only_filter`; `render_split` escolhe o modo | 1, 8, 9 |
| `src/liveclips/core/config.py`, `.env.example` | padrão `AI_MIN_SCORE=7` | 2 |
| `src/liveclips/ai/calibration.py` (novo) | regra pura de acerto/erro do conjunto rotulado | 3 |
| `scripts/calibrate_ai.py` | roda o avaliador nos clipes rotulados | 3 |
| `docs/calibration/labels.csv` (novo) | rótulos bom/ruim | 3 |
| `src/liveclips/ai/prompt.py` | nota, contexto, segurança, título, legenda, `screen_relevant` | 4, 5, 7 |
| `src/liveclips/processing/pipeline.py` | título das partes 2+ | 5 |
| `src/liveclips/ondemand/topics.py` | prompt de janela do acontecimento; campo `historia` | 6 |
| `src/liveclips/ondemand/snap.py` | janela curta ao redor do pico (`tight`) | 6 |
| `src/liveclips/ondemand/jobs.py` | usa `tight`/`story` ao cortar | 6 |
| `src/liveclips/ai/verdict.py` | campo `screen_relevant` | 7 |
| `src/liveclips/processing/layout.py` | `effective_layout`, `CamOnly`, `cam_only_layout` | 7, 8 |
| `src/liveclips/processing/faces.py` (novo) | detecção de rosto e `face_in_crop` | 9 |
| `src/liveclips/publishing/scheduler.py` | repassa `screen_relevant` ao render | 9 |
| `scripts/reeval_job.py` (novo) | devolve trechos rejeitados à fila | 10 |

---

### Task 1: Selo "PARTE N/M" visível (já implementado, falta teste e commit)

O código já foi alterado em `ffmpeg.py` (constantes `SERIES_BADGE_Y = 215`, `SERIES_SIZE = 72`, cor amarela). Falta travar com teste e commitar.

**Files:**
- Modify: `src/liveclips/processing/ffmpeg.py` (já editado; confirmar com `git diff`)
- Create: `tests/processing/test_series_badge.py`

**Interfaces:**
- Produces: `SERIES_BADGE_Y: int`, `SERIES_SIZE: int` em `liveclips.processing.ffmpeg`.

- [ ] **Step 1: Escrever o teste**

```python
from liveclips.processing.ffmpeg import SERIES_BADGE_Y, SERIES_SIZE, series_ass


def test_badge_sits_below_the_app_bar_and_above_the_title():
    ass = series_ass(1, 2, 50.0)
    assert f"\\pos(540,{SERIES_BADGE_Y})" in ass and "PARTE 1/2" in ass
    # abaixo da barra do TikTok/Reels (~190 px) e acima do título de 2 linhas (começa ~280)
    assert 190 < SERIES_BADGE_Y < 280 - SERIES_SIZE // 2
    assert f"Style: Series,Montserrat Black,{SERIES_SIZE}," in ass


def test_next_part_card_only_when_there_is_a_next_part():
    assert "VEJA A PARTE 2 NO PERFIL" in series_ass(1, 2, 50.0)
    assert "VEJA A PARTE" not in series_ass(2, 2, 50.0)
```

- [ ] **Step 2: Rodar**

Run: `.venv/Scripts/python.exe -m pytest tests/processing/test_series_badge.py -v`
Expected: 2 passed (o código já existe).

- [ ] **Step 3: Rodar a suíte de processamento**

Run: `.venv/Scripts/python.exe -m pytest tests/processing -q`
Expected: tudo passa (50 passed, 3 skipped antes do teste novo).

- [ ] **Step 4: Commit**

```bash
git add src/liveclips/processing/ffmpeg.py tests/processing/test_series_badge.py
git commit -m "fix: selo PARTE N/M sai da barra do app e fica maior e amarelo" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Nota mínima padrão 7

**Files:**
- Modify: `src/liveclips/core/config.py:122`
- Modify: `.env.example:56`
- Modify: `tests/core/test_config.py` (a asserção de `ai_min_score`)
- Operacional (não vai para o git): `.env` local e kv `min_score`

**Interfaces:**
- Produces: `Settings.ai_min_score` padrão `7.0`.

- [ ] **Step 1: Achar e ajustar o teste**

Run: `grep -n "ai_min_score" tests/core/test_config.py`
Troque a asserção do padrão de `6.0` para `7.0` (ex.: `assert s.ai_min_score == 7.0`).

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/core/test_config.py -v`
Expected: FAIL (`6.0 != 7.0`).

- [ ] **Step 3: Mudar o padrão**

Em `src/liveclips/core/config.py:122` troque por `ai_min_score=f("AI_MIN_SCORE", 7.0),`. Em `.env.example:56` troque por `AI_MIN_SCORE=7`.

- [ ] **Step 4: Rodar e ver passar**

Run: `.venv/Scripts/python.exe -m pytest tests/core -q`
Expected: passa.

- [ ] **Step 5: Aplicar na instalação em uso (operacional)**

Hoje o `.env` tem `AI_MIN_SCORE=8` **e** o banco tem `kv min_score = 8.0` (o kv vale mais). Edite o `.env` local para `AI_MIN_SCORE=7` e, com o bot ligado, rode `/min_score 7` no Discord (ou o seletor de nota do painel). Confirme com o painel: "nota mínima 7".

- [ ] **Step 6: Commit**

```bash
git add src/liveclips/core/config.py .env.example tests/core/test_config.py
git commit -m "feat: nota mínima padrão passa de 6 para 7" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Conjunto de calibração e script (critério de aceite dos prompts)

O `scripts/calibrate_ai.py` atual está quebrado (chama `ev.evaluate(path, path, {...})`, mas a assinatura é `evaluate(video_path, meta)`). Reescreve-se com a regra de acerto numa função pura testável.

**Files:**
- Create: `src/liveclips/ai/calibration.py`
- Create: `tests/ai/test_calibration.py`
- Modify (reescrever): `scripts/calibrate_ai.py`
- Create: `docs/calibration/labels.csv`

**Interfaces:**
- Produces: `Result(arquivo: str, esperado: str, score: float, safe: bool)`; `failures(results: list[Result], min_score: float) -> list[Result]`.

- [ ] **Step 1: Escrever o teste que falha**

`tests/ai/test_calibration.py`:

```python
from liveclips.ai.calibration import Result, failures


def test_failures_flags_good_clips_below_the_cut_and_bad_ones_above():
    rs = [Result("a.mp4", "bom", 7.5, True), Result("b.mp4", "bom", 6.0, True),
          Result("c.mp4", "ruim", 3.0, True), Result("d.mp4", "ruim", 7.8, True),
          Result("e.mp4", "bom", 9.0, False)]
    assert [r.arquivo for r in failures(rs, 7.0)] == ["b.mp4", "d.mp4", "e.mp4"]


def test_bad_clip_flagged_unsafe_counts_as_correctly_rejected():
    assert failures([Result("x.mp4", "ruim", 9.0, False)], 7.0) == []
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai/test_calibration.py -v`
Expected: FAIL (`ModuleNotFoundError: liveclips.ai.calibration`).

- [ ] **Step 3: Implementar**

`src/liveclips/ai/calibration.py`:

```python
"""Regra de acerto do conjunto rotulado: clipe "bom" tem que ser publicado; "ruim", não."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Result:
    arquivo: str
    esperado: str  # "bom" | "ruim"
    score: float
    safe: bool


def failures(results: list[Result], min_score: float) -> list[Result]:
    """Publicaria (seguro e nota >= mínimo) um "ruim", ou barraria um "bom"."""
    out = []
    for r in results:
        published = r.safe and r.score >= min_score
        if (r.esperado == "bom") != published:
            out.append(r)
    return out
```

- [ ] **Step 4: Rodar e ver passar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai/test_calibration.py -v`
Expected: 2 passed.

- [ ] **Step 5: Reescrever o script**

`scripts/calibrate_ai.py` (substituir o arquivo inteiro):

```python
"""Calibra a IA com clipes rotulados (critério de aceite dos prompts).

Uso (a partir da raiz do projeto, com as chaves do Gemini no .env):
    .venv/Scripts/python.exe scripts/calibrate_ai.py data/calibration docs/calibration/labels.csv [min]

labels.csv: cabeçalho `arquivo,esperado`; esperado = bom | ruim.
Sai com código 1 se algum "bom" ficar abaixo do mínimo ou algum "ruim" passar.
"""
from __future__ import annotations

import asyncio
import csv
import os
import sys
from pathlib import Path

from liveclips.ai.calibration import Result, failures
from liveclips.ai.evaluator import AIUnavailable, Evaluator
from liveclips.core.config import load_settings
from liveclips.core.db import DB


def _load_env(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"'))


async def _evaluate(ev: Evaluator, path: Path, tries: int = 6):
    meta = {"platform": "twitch", "channel": "calibracao", "viewers": 0,
            "source": "calibration", "transcript": ""}
    for _ in range(tries):
        try:
            return await ev.evaluate(path, meta)
        except AIUnavailable:
            print("  Gemini indisponível (503/cota); nova tentativa em 60 s…", flush=True)
            await asyncio.sleep(60)
    raise SystemExit("Gemini indisponível depois de várias tentativas")


async def main(folder: Path, labels: Path, min_score: float | None) -> int:
    _load_env()
    cfg = load_settings()
    min_score = cfg.ai_min_score if min_score is None else min_score
    ev = Evaluator(cfg, DB(":memory:"))
    results: list[Result] = []
    for row in csv.DictReader(labels.open(encoding="utf-8")):
        name, expected = row["arquivo"], row["esperado"].strip().lower()
        v = await _evaluate(ev, folder / name)
        results.append(Result(name, expected, v.score, v.safe))
        print(f"{name:<30} esperado={expected:<5} nota={v.score:>4.1f} safe={v.safe!s:<5} "
              f"{v.title!r} | {v.reason}", flush=True)
    bad = failures(results, min_score)
    print(f"\nNota mínima usada: {min_score}")
    for r in bad:
        print(f"❌ {r.arquivo}: esperado {r.esperado}, IA deu {r.score:.1f} (safe={r.safe})")
    print("✅ Tudo como esperado." if not bad else f"{len(bad)} divergência(s).")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    sys.exit(asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2]),
                              float(sys.argv[3]) if len(sys.argv) == 4 else None)))
```

- [ ] **Step 6: Criar os rótulos**

`docs/calibration/labels.csv`:

```csv
arquivo,esperado
ref_ytshort_xerex.mp4,bom
ref_tiktok_naosei.mp4,bom
ref_tiktok_gusz.mp4,bom
ref_tiktok_lxcas.mp4,bom
ref_tiktok_clipsdoboss.mp4,bom
ref_tiktok_cortesbrhr.mp4,bom
corte20_2452.mp4,ruim
corte20_2454.mp4,ruim
corte20_2445.mp4,ruim
corte20_2464.mp4,ruim
```

Os seis `ref_*` são os clipes que o usuário apontou como bons: YouTube Short `jp0Hr0dl50c` (Claude instala o Xerex, 8 mil prints), TikToks `@naosei.seioquela/…7712994443116186901`, `@_gusz.01/…7688436046601653524`, `@lxcas_017/…7688874246461721876`, `@clipsdoboss/…7658058559258676487`, `@cortesbrhr/…7509677504047680824` (Super Xandão). Os quatro `corte20_*` são trechos mornos do corte 20 (captura de câmera/leitura de chat/IA lendo elogios, notas 3 a 4).

- [ ] **Step 7: Montar a pasta de calibração (precisa de OK do usuário para baixar)**

**Pergunte ao usuário antes de baixar** os 6 vídeos (alguns MB cada). Com o OK:

```bash
mkdir -p data/calibration
yt-dlp -f "mp4/best" -o "data/calibration/ref_ytshort_xerex.%(ext)s" "https://www.youtube.com/shorts/jp0Hr0dl50c"
```

Repita para os TikToks com os nomes do `labels.csv`; se o TikTok bloquear o download, peça ao usuário os arquivos. Copie os do corte 20: `cp data/media/2452/raw.mp4 data/calibration/corte20_2452.mp4` (idem 2454, 2445, 2464). **Peça ao usuário para confirmar os rótulos `ruim`** (são julgamento do assistente). Confira que `data/` está no `.gitignore` (`git check-ignore data/calibration`).

- [ ] **Step 8: Medir a linha de base (antes dos prompts novos)**

Run: `.venv/Scripts/python.exe scripts/calibrate_ai.py data/calibration docs/calibration/labels.csv 7`
Expected: provavelmente várias divergências nos `bom` (é a evidência de que o prompt está desalinhado). Salve a saída em `docs/calibration/baseline-2026-12-10.txt`.

- [ ] **Step 9: Commit**

```bash
git add src/liveclips/ai/calibration.py tests/ai/test_calibration.py scripts/calibrate_ai.py docs/calibration
git commit -m "feat: conjunto rotulado e script de calibração da IA" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Prompt de avaliação — nota, contexto e segurança

Hoje o prompt pede "editor EXIGENTE", manda dar a nota menor na dúvida, limita a 4 "piada interna que precisa de contexto" e diz que o vídeo "pode ter até ~60 s". O padrão que prende (streamer se dando mal, reação visível, setup de comunidade) não está no prompt.

**Files:**
- Modify: `src/liveclips/ai/prompt.py` (bloco `score`, regras duras e lista `safe = false`)
- Create: `tests/ai/test_prompt.py`

**Interfaces:**
- Produces: `SYSTEM_PROMPT` com as expressões `SE DÁ MAL`, `piada interna`, `setup`, `automutilação`, `CVV`, `deficiência`.

- [ ] **Step 1: Escrever os testes que falham**

`tests/ai/test_prompt.py`:

```python
from liveclips.ai.prompt import SYSTEM_PROMPT


def test_rewards_streamer_getting_hurt_and_community_context():
    assert "SE DÁ MAL" in SYSTEM_PROMPT
    assert "piada interna" in SYSTEM_PROMPT and "setup" in SYSTEM_PROMPT
    assert "piada interna que precisa de contexto" not in SYSTEM_PROMPT


def test_no_longer_anchors_on_sixty_seconds_or_extra_harshness():
    assert "~60" not in SYSTEM_PROMPT
    assert "EXIGENTE" not in SYSTEM_PROMPT
    assert "Na dúvida, dê a nota menor" not in SYSTEM_PROMPT


def test_dead_time_is_penalised():
    assert "Tempo morto" in SYSTEM_PROMPT


def test_new_safety_rules():
    assert "automutilação" in SYSTEM_PROMPT and "CVV" in SYSTEM_PROMPT
    assert "deficiência" in SYSTEM_PROMPT
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai/test_prompt.py -v`
Expected: 4 FAIL.

- [ ] **Step 3: Reescrever o bloco de nota**

Em `src/liveclips/ai/prompt.py`, troque as linhas 4 a 24 (da frase "Você é o editor-chefe…" até a regra "Se a fala principal NÃO for português do Brasil: score = 0.") por:

```
SYSTEM_PROMPT = """Você é o editor-chefe de um perfil brasileiro de clipes de lives da Twitch e do YouTube no Instagram Reels e TikTok.
Os clipes vêm de várias categorias: jogos (GTA, Minecraft, FPS, futebol etc.) e Just Chatting/IRL (streamer conversando, reagindo, lendo doações/live pix ou na rua).
Você decide sozinho o que é publicado: ninguém revisa depois de você. Na dúvida sobre segurança, rejeite.

Avalie o clipe e responda APENAS com o JSON pedido.

score (0 a 10): o público é a COMUNIDADE do streamer (o fã que já conhece o canal e as piadas dele) e também quem chega de fora.
Pergunta central: esse público PARARIA o dedo nos primeiros 2 segundos e assistiria até o fim?
O que faz um clipe de live prender, do mais forte ao menos forte:
1. O streamer SE DÁ MAL de um jeito engraçado: ele é alvo de algo (chat, doação/live pix, IA, outro streamer, o próprio PC ou jogo) e REAGE de forma visível ou audível (raiva, tilt, vergonha, desconforto, indignação).
2. Treta, rivalidade ou provocação entre streamers ou com o chat, com desfecho.
3. Reação forte a algo inesperado (vídeo, doação, mensagem, a IA respondendo errado ou debochando).
4. Jogada, falha ou física absurda; susto.
Exemplos reais de clipes que a comunidade adora:
- o Claude (uma IA) instalou um programa no PC do streamer que tirou 8 mil prints e ele ficou bravo;
- o streamer queria falar e o live pix ficou zoando ele o tempo todo;
- um doador falou besteira no live pix e deixou o streamer desconfortável.
Escala:
- 9-10: viraliza. Gatilho e reação do streamer claros e fortes, entendidos em segundos (com a referência da comunidade ou sem ela), desfecho fecha.
- 7-8: muito bom. Acontecimento claro e engraçado, a reação aparece, ritmo rápido. É o que você mandaria no grupo.
- 5-6: ok, mas fraco: a graça é pequena, demora a chegar ou falta desfecho/reação.
- 0-4: chato: conversa morna, nada acontece, leitura de chat sem reação, menu, loading.
Regras duras:
- Avalie o ACONTECIMENTO (gatilho + reação), não o formato do vídeo.
- Tempo morto: se o gatilho só aparece depois de ~8 s de espera, ou sobram vários segundos parados depois da reação, a nota máxima é 6. Clipe bom entra perto do momento e sai logo após a reação.
- Piada interna da comunidade VALE se o trecho mostra ou fala o setup (o fã entende a referência e quem chega de fora percebe que o streamer se deu mal). Só limite a 4 quando nem o setup nem a reação aparecem no trecho.
- Em JOGOS: conversa ou roleplay sem acontecimento nem reação do streamer: no máximo 4.
- Em JUST CHATTING/IRL a fala e a reação SÃO o conteúdo: papo comum ou leitura de chat sem reação: no máximo 4.
- Sem desfecho (o clipe corta antes do momento acontecer): no máximo 5.
- Só dê 7+ se você mesmo compartilharia o clipe. Entre duas notas, escolha a que um fã do streamer escolheria; não puna um clipe por ele não ser "viral para todo mundo".
- Se a fala principal NÃO for português do Brasil: score = 0.
```

- [ ] **Step 4: Acrescentar as regras de segurança**

Na lista `safe = false se houver QUALQUER um destes:`, logo depois da linha `- violência real (fora do jogo), apostas/cassino/bets;`, acrescente:

```
- automutilação, suicídio ou crise emocional séria (inclusive falas como "vontade de me machucar" ou indicação de apoio como o CVV);
- piada ou ofensa com deficiência, aparência física ou grupo de pessoas (por exemplo, "cadeira de rodas" usada como ofensa);
```

- [ ] **Step 5: Rodar e ver passar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai -q`
Expected: passa (inclui o `test_prompt_mentions_series`, que não mudou).

- [ ] **Step 6: Critério de aceite com o Gemini (quando disponível)**

Run: `.venv/Scripts/python.exe scripts/calibrate_ai.py data/calibration docs/calibration/labels.csv 7`
Expected: os 6 `ref_*` com nota ≥ 7 e os 4 `corte20_*` com nota < 7. Se algum `ref_*` ficar abaixo, ajuste as regras acima (não o mínimo) e repita; guarde a saída final em `docs/calibration/after-prompt-2026-12-10.txt`. Se o Gemini estiver com 503, o script espera e tenta de novo.

- [ ] **Step 7: Commit**

```bash
git add src/liveclips/ai/prompt.py tests/ai/test_prompt.py docs/calibration
git commit -m "feat: prompt valoriza streamer se dando mal, contexto da comunidade e pune tempo morto" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Títulos e legenda no tom Gen Z; partes de série com gancho

Hoje: "A REAÇÃO DO YURI AO VÍDEO DA PIZZA", "ELE É O MAIOR PÉ FRIO?", e as partes 2+ viram só "PARTE 2"/"PARTE 3" (`Pipeline._part_json` e o `update` em `process`). Com o selo da Task 1, o título da parte 2 pode ser o gancho.

**Files:**
- Modify: `src/liveclips/ai/prompt.py` (blocos `title:` e `caption:`)
- Modify: `src/liveclips/processing/pipeline.py` (`_part_json` e o `model_copy(update=...)` em `process`)
- Test: `tests/ai/test_prompt.py`, `tests/processing/test_pipeline.py`

**Interfaces:**
- Consumes: `Verdict` (`title`, `series_recap`) de `liveclips.ai.verdict`.
- Produces: partes 2+ com `title == series_recap or title_da_parte_1`.

- [ ] **Step 1: Escrever os testes que falham**

Acrescente a `tests/ai/test_prompt.py`:

```python
def test_title_and_caption_ask_for_gen_z_voice_with_good_and_bad_examples():
    assert "Gen Z" in SYSTEM_PROMPT
    assert "O CHAT NÃO PERDOOU" in SYSTEM_PROMPT       # exemplo bom
    assert "A REAÇÃO DO" in SYSTEM_PROMPT              # exemplo ruim, proibido
    assert "~35 caracteres" not in SYSTEM_PROMPT       # limite antigo
```

Acrescente a `tests/processing/test_pipeline.py`:

```python
def test_part_two_keeps_a_hook_instead_of_parte_n():
    from liveclips.ai.verdict import Verdict
    from liveclips.processing.pipeline import Pipeline

    v = Verdict(score=8, safe=True, reason="r", title="O CHAT NÃO PERDOOU", caption="c",
                hashtags=[])
    assert Verdict.model_validate_json(Pipeline._part_json(v.model_dump_json(), 2)).title \
        == "O CHAT NÃO PERDOOU"
    v2 = v.model_copy(update={"series_recap": "A HISTÓRIA CONTINUA"})
    assert Verdict.model_validate_json(Pipeline._part_json(v2.model_dump_json(), 2)).title \
        == "A HISTÓRIA CONTINUA"
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai/test_prompt.py tests/processing/test_pipeline.py -q`
Expected: 2 FAIL (título ainda vira `PARTE 2`; prompt ainda não cita "Gen Z").

- [ ] **Step 3: Reescrever `title:` e `caption:` no prompt**

Substitua, em `prompt.py`, o bloco desde `title: gancho em PT-BR…` até a linha `caption: 1 a 2 frases…` por:

```
title: gancho curto que aparece grande sobre a imagem nos primeiros 5 segundos. Escreva como um amigo mandando o clipe no grupo, em português informal de internet (gíria leve, tom Gen Z): a emoção do protagonista ou a pergunta que dá vontade de ver o resto.
- Use o nome do streamer quando ele é o centro (ex.: "YURI22 NÃO AGUENTOU").
- Bons: "O CHAT NÃO PERDOOU", "ELE SE DEU MAL KKK", "CABOU A PACIÊNCIA DELE", "A IA TOCOU O TERROR", "ESPERA O FINAL...".
- Ruins, NÃO use: "A REAÇÃO DO YURI AO VÍDEO", "O MOMENTO EM QUE...", "O STREAMER FAZ...": nada que narre a cena como um documentário.
- No máximo ~30 caracteres (cabe em 2 linhas curtas), sem emoji, sem mentir sobre o conteúdo e sem entregar o desfecho.
caption: 1 a 2 frases curtas em PT-BR na voz de quem viu o clipe e riu (não descreva o vídeo como notícia), no máximo 2 emojis. Ex.: "o yuri não tava preparado pra isso 😭".
```

- [ ] **Step 4: Partes 2+ com gancho**

Em `src/liveclips/processing/pipeline.py`, troque em `_part_json`:

```python
return v.model_copy(update={"title": v.series_recap or f"PARTE {n}"}).model_dump_json()
```
por
```python
return v.model_copy(update={"title": v.series_recap or v.title}).model_dump_json()
```
e, em `process`, troque o trecho

```python
v = verdict if n == 1 else verdict.model_copy(
    update={"title": verdict.series_recap or f"PARTE {n}"})
```
por
```python
v = verdict if n == 1 else verdict.model_copy(
    update={"title": verdict.series_recap or verdict.title})
```

- [ ] **Step 5: Rodar e ver passar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai tests/processing -q`
Expected: passa. Se algum teste antigo esperava `"PARTE 2"` como título, atualize a expectativa para o título da Parte 1 (o selo da Task 1 já mostra "PARTE 2/2").

- [ ] **Step 6: Olhar títulos reais (quando o Gemini estiver disponível)**

Run: `.venv/Scripts/python.exe scripts/calibrate_ai.py data/calibration docs/calibration/labels.csv 7`
Leia a coluna do título: nenhum deve começar com "A REAÇÃO", "O MOMENTO" ou "O STREAMER"; todos ≤ ~30 caracteres. Ajuste os exemplos do prompt se não for o caso.

- [ ] **Step 7: Commit**

```bash
git add src/liveclips/ai/prompt.py src/liveclips/processing/pipeline.py tests/ai/test_prompt.py tests/processing/test_pipeline.py
git commit -m "feat: títulos e legendas em tom Gen Z; partes 2+ usam o gancho em vez de PARTE N" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Cortes curtos ao redor do acontecimento (15 a 35 s)

Hoje a IA de tópicos devolve o "ASSUNTO COMPLETO (de ~20 s a ~3 min)", o `snap_clip` só ajusta ±8 s e o teto é 65 s (série até 116 s). Mediana real: 45 s; 49 de 129 trechos ≥ 50 s. Passa a valer a janela do acontecimento, com `historia=true` como exceção para narrativas em etapas.

**Files:**
- Modify: `src/liveclips/ondemand/snap.py` (constantes e `snap_clip`)
- Modify: `src/liveclips/ondemand/topics.py` (`TOPICS_PROMPT`, `TopicCut`, `Topic`, `parse_topics`)
- Modify: `src/liveclips/ondemand/jobs.py:316-326` (`_cuts`)
- Test: `tests/ondemand/test_peaks_snap.py`, `tests/ondemand/test_topics.py`, `tests/ondemand/test_jobs.py`

**Interfaces:**
- Produces: `snap_clip(words, peak, start, end, rms_db=None, max_len=MAX_LEN, tight=True)`; constantes `MAX_PRE_ROLL = 14.0`, `MAX_POST_ROLL = 6.0`, `SEARCH_TIGHT = 3.0`; `TopicCut.historia: bool = False`; `Topic.story: bool = False`.

- [ ] **Step 1: Escrever os testes que falham**

Acrescente a `tests/ondemand/test_peaks_snap.py` (importe também `MAX_POST_ROLL, MAX_PRE_ROLL` de `liveclips.ondemand.snap`):

```python
def test_tight_snap_keeps_the_trigger_and_reaction_only():
    words = make_words(n_sentences=60)  # frases de ~3 s
    s, e = snap_clip(words, peak=90.0, start=40.0, end=170.0)  # a IA abriu 130 s
    assert 90.0 - s <= MAX_PRE_ROLL + 3.0 and s <= 90.0 - 6.0
    assert e - 90.0 <= MAX_POST_ROLL + 3.0 and e >= 93.0
    assert e - s <= 35.0


def test_story_mode_keeps_the_wide_window():
    words = make_words(n_sentences=60)
    s, e = snap_clip(words, peak=90.0, start=40.0, end=150.0, tight=False, max_len=116.0)
    assert e - s > 65.0
```

Acrescente a `tests/ondemand/test_topics.py`:

```python
def test_story_flag_is_kept_and_merged():
    ans = TopicsAnswer(cortes=[
        TopicCut(pico=0, manter=True, inicio=90, fim=140, motivo="a"),
        TopicCut(pico=1, manter=True, inicio=130, fim=180, motivo="b", historia=True)])
    [t] = parse_topics(ans, [100, 150])
    assert t.story is True


def test_prompt_asks_for_the_event_window_not_the_whole_subject():
    p = build_topics_prompt("x", WORDS, [110], "")
    assert "ASSUNTO COMPLETO" not in p and "15 a 35 s" in p and "historia" in p
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/ondemand/test_peaks_snap.py tests/ondemand/test_topics.py -q`
Expected: FAIL (`tight` e `historia` não existem; prompt antigo).

- [ ] **Step 3: `snap.py`**

Acrescente as constantes ao lado de `SEARCH = 8.0`:

```python
SEARCH_TIGHT = 3.0   # busca de borda no modo curto
MAX_PRE_ROLL = 14.0  # no máximo 14 s antes do pico (o gatilho)
MAX_POST_ROLL = 6.0  # e 6 s depois (a reação); a risada ainda estende até REACTION_MAX
```

Troque a assinatura e o começo de `snap_clip`:

```python
def snap_clip(words: list[dict], peak: float, start: float, end: float,
              rms_db: np.ndarray | None = None, max_len: float = MAX_LEN,
              tight: bool = True) -> tuple[float, float] | None:
    if not words:
        return None
    search = SEARCH_TIGHT if tight else SEARCH
    if tight:  # a IA costuma abrir a janela demais: fica só gatilho + reação
        start = max(start, peak - MAX_PRE_ROLL)
        end = min(end, peak + MAX_POST_ROLL)
    starts, ends = sentence_starts(words), sentence_ends(words)
    s_hi, e_lo = peak - MIN_PRE_ROLL, peak + MIN_POST_ROLL
    s = _nearest(starts, start, start - search, min(start + search, s_hi))
    if s is None:
        s = _nearest([w["start"] for w in words], start, start - search, s_hi)
    e = _nearest(ends, end, max(end - search, e_lo), end + search)
    if e is None:
        e = _nearest([w["end"] for w in words], end, e_lo, end + search)
```
(o restante da função, a partir de `if s is None or e is None: return None`, fica igual).

- [ ] **Step 4: `topics.py`**

Substitua `TOPICS_PROMPT` por:

```python
TOPICS_PROMPT = """Você é editor de cortes de um perfil brasileiro de clipes (Reels, TikTok, Shorts).
Abaixo estão trechos da transcrição de um vídeo, um por PICO de interesse (risada, chat
explodindo, parte mais repetida pelo público). Cada linha começa com o tempo [m:ss].

Para CADA pico, decida se ali tem um corte que prende quem rola o feed:
- manter=true só se houver um momento claro: o streamer se dando mal (é alvo do chat, de uma
  doação, da IA ou de outro streamer e reage), treta, reação forte a algo inesperado, frase
  marcante ou uma história engraçada. Piada interna da comunidade vale se o setup aparece no trecho;
- inicio e fim em SEGUNDOS desde o começo do vídeo: a janela do ACONTECIMENTO, não do assunto.
  Comece uns 3 a 5 s antes do gatilho (só o que é preciso para entender) e termine logo depois
  da reação. Alvo: 15 a 35 s. NUNCA inclua minutos de espera antes do momento;
- historia=true apenas quando o momento é uma narrativa que não cabe em 35 s (uma história
  contada em etapas, com virada no fim); aí a janela pode chegar a ~2 min. Na dúvida, historia=false;
- motivo: 1 frase.
Responda só o JSON pedido, com um item por pico (campo "pico" = número do pico).

Vídeo: {title}
Instrução do admin: {instructions}"""
```

Em `TopicCut` acrescente `historia: bool = False` (depois de `motivo: str`). Em `Topic` acrescente `story: bool = False`. Em `parse_topics`, troque a criação e o merge:

```python
        chosen.append(Topic(peak, float(c.inicio), float(c.fim), c.motivo, c.historia))
```
```python
        if merged and t.start < merged[-1].end:
            merged[-1].end = max(merged[-1].end, t.end)
            merged[-1].story = merged[-1].story or t.story
```

- [ ] **Step 5: `jobs.py`**

Importe `MAX_LEN` (`from .snap import MAX_LEN, snap_clip` — mantenha os outros nomes já importados de `.snap`) e troque, em `_cuts`, as linhas 316 a 326 por:

```python
        for t in topics:
            whole = snap_clip(transcript.words, t.peak, t.start, t.end, rms,
                              max_len=SERIES_MAX if t.story else MAX_LEN, tight=not t.story)
            if whole is None:
                continue
            parts = split_parts(transcript.words, *whole) if whole[1] - whole[0] > SINGLE_MAX else None
            if parts is None and whole[1] - whole[0] > SINGLE_MAX:
                single = snap_clip(transcript.words, t.peak, t.start, t.end, rms, tight=False)
                if single is None:
                    continue
                parts = [single]
            parts = parts or [whole]
```
(o `if len(parts) == 1: …` seguinte não muda.)

- [ ] **Step 6: Rodar tudo do sob demanda**

Run: `.venv/Scripts/python.exe -m pytest tests/ondemand -q`
Expected: passa. Falha esperada em `test_jobs.py` só se um teste assumir janela longa: nesse caso construa o `Topic` do teste com `story=True` **ou** reduza a janela esperada, mantendo a intenção do teste (não apague asserções).

- [ ] **Step 7: Commit**

```bash
git add src/liveclips/ondemand tests/ondemand
git commit -m "feat: corte curto ao redor do acontecimento (alvo 15-35 s); série só para história" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Veredito `screen_relevant` e escolha do enquadramento

Hoje a IA escolhe `layout = "podcast"` quando "não há jogo na tela". Em clipe de reação (vídeo, live pix, conversa com IA) a tela é parte do acontecimento. Novo campo `screen_relevant` e função pura `effective_layout`.

**Files:**
- Modify: `src/liveclips/ai/verdict.py` (modelo e `VERDICT_SCHEMA`)
- Modify: `src/liveclips/ai/prompt.py` (linha `layout:` e novo `screen_relevant:`)
- Modify: `src/liveclips/processing/layout.py` (nova `effective_layout`)
- Test: `tests/ai/test_verdict.py`, `tests/ai/test_prompt.py`, `tests/processing/test_layout.py`

**Interfaces:**
- Produces: `Verdict.screen_relevant: bool | None = None` (None = veredito antigo); `effective_layout(layout: str, facecam: FaceCam | None, screen_relevant: bool | None) -> str` devolvendo `"game" | "podcast" | "cam_only"`.

- [ ] **Step 1: Escrever os testes que falham**

Em `tests/ai/test_verdict.py`:

```python
def test_screen_relevant_defaults_to_none_for_old_verdicts():
    assert parse_verdict(json.dumps(BASE)).screen_relevant is None
    assert parse_verdict(json.dumps({**BASE, "screen_relevant": False})).screen_relevant is False


def test_schema_has_screen_relevant():
    assert "screen_relevant" in VERDICT_SCHEMA["properties"]
    assert "screen_relevant" in VERDICT_SCHEMA["required"]
```

Em `tests/ai/test_prompt.py`:

```python
def test_prompt_explains_screen_relevant():
    assert "screen_relevant" in SYSTEM_PROMPT and "live pix" in SYSTEM_PROMPT
```

Em `tests/processing/test_layout.py` (importe `effective_layout` de `liveclips.processing.layout`):

```python
def test_effective_layout_decision_table():
    fc = FaceCam(x=0.0, y=0.05, w=0.3, h=0.4)
    assert effective_layout("podcast", fc, True) == "game"      # reação a vídeo/live pix: tela vale
    assert effective_layout("game", fc, False) == "cam_only"    # tela irrelevante: só a câmera
    assert effective_layout("podcast", None, False) == "podcast"
    assert effective_layout("game", None, True) == "game"
    assert effective_layout("podcast", fc, None) == "podcast"   # veredito antigo: como antes
    assert effective_layout("game", fc, None) == "game"
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai tests/processing/test_layout.py -q`
Expected: FAIL.

- [ ] **Step 3: `verdict.py`**

Em `Verdict` acrescente, depois de `layout: str = "game"`:

```python
    screen_relevant: bool | None = None  # a tela (jogo, vídeo, doação, IA) faz parte do acontecimento?
```

Em `VERDICT_SCHEMA["properties"]` acrescente `"screen_relevant": {"anyOf": [{"type": "boolean"}, {"type": "null"}]},` e inclua `"screen_relevant"` na lista `required` (depois de `"layout"`).

- [ ] **Step 4: Prompt**

Em `prompt.py`, troque a linha `layout: "podcast" quando não há jogo na tela …` por:

```
layout: "podcast" só quando o quadro inteiro é a câmera/conversa (sem uma tela de jogo ou de computador separada); senão "game".
screen_relevant: true se o que aparece na TELA (jogo, vídeo a que o streamer reage, texto de doação/live pix, conversa com a IA) faz parte do acontecimento; false se a tela é irrelevante (menu, desktop, imagem parada) e só o streamer importa.
```

- [ ] **Step 5: `layout.py`**

Acrescente ao final de `src/liveclips/processing/layout.py`:

```python
def effective_layout(layout: str, facecam: FaceCam | None, screen_relevant: bool | None) -> str:
    """Enquadramento final a partir do veredito da IA.
    Webcam separada: tela relevante → "game" (webcam em cima, tela embaixo); irrelevante → "cam_only".
    Sem webcam separada: "podcast" (a câmera é o quadro) ou "game" (tela cheia).
    `screen_relevant=None` (veredito antigo) mantém o comportamento de antes."""
    if screen_relevant is None:
        return layout
    if facecam is not None:
        return "game" if screen_relevant else "cam_only"
    return "podcast" if layout == "podcast" else "game"
```

- [ ] **Step 6: Rodar e ver passar**

Run: `.venv/Scripts/python.exe -m pytest tests/ai tests/processing -q`
Expected: passa.

- [ ] **Step 7: Commit**

```bash
git add src/liveclips/ai src/liveclips/processing/layout.py tests/ai tests/processing/test_layout.py
git commit -m "feat: IA informa se a tela é relevante; escolha de enquadramento em função pura" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Layout só-câmera (`cam_only`) no render

Quando a tela é irrelevante e há webcam separada: webcam inteira (com respiro), ampliada para 1080 de largura e centrada sobre o próprio quadro desfocado e escurecido. Webcam estreita demais (< 400 px) ficaria borrada: nesse caso usa-se o split normal.

**Files:**
- Modify: `src/liveclips/processing/layout.py` (`CamOnly`, `cam_only_layout`)
- Modify: `src/liveclips/processing/ffmpeg.py` (`_tail` extraída de `split_filter`, `cam_only_filter`, `render_split`, `render_final`)
- Test: `tests/processing/test_layout.py`, `tests/processing/test_media.py`

**Interfaces:**
- Consumes: `FaceCam`, `Rect`, `facecam_pixels`, `_even`, `FULL_CAPTION_Y`, `CANVAS_H` de `layout.py`; `effective_layout` (Task 7).
- Produces: `CamOnly(cam: Rect, caption_y: int, title_y: int)`; `cam_only_layout(src_w, src_h, fc) -> CamOnly | None`; `cam_only_filter(lay, credit, subs, title, extra_ass=None) -> str`; `render_split(..., screen_relevant: bool | None = None)` e `render_final(..., screen_relevant=None)`.

- [ ] **Step 1: Escrever os testes que falham**

Em `tests/processing/test_layout.py` (importe `cam_only_layout`):

```python
def test_cam_only_adds_padding_and_stays_inside_the_frame():
    fc = FaceCam(x=0.0, y=0.05, w=0.3, h=0.4)  # 576 px de largura em 1920x1080
    lay = cam_only_layout(1920, 1080, fc)
    assert lay is not None and inside(lay.cam, 1920, 1080)
    assert lay.cam.w >= 576 and lay.cam.x == 0
    assert lay.cam.w % 2 == 0 and lay.cam.h % 2 == 0


def test_cam_only_gives_up_on_tiny_webcams():
    assert cam_only_layout(1920, 1080, FaceCam(x=0.0, y=0.0, w=0.1, h=0.1)) is None  # 192 px
```

Em `tests/processing/test_media.py`:

```python
def test_cam_only_filter_blurs_background_and_centers_the_cam():
    from liveclips.ai.verdict import FaceCam
    from liveclips.processing.ffmpeg import cam_only_filter
    from liveclips.processing.layout import cam_only_layout

    lay = cam_only_layout(1920, 1080, FaceCam(x=0.0, y=0.05, w=0.3, h=0.4))
    g = cam_only_filter(lay, "twitch.tv/a", "/w/subs_final.ass", "/w/title.ass")
    assert "boxblur" in g and "overlay=0:(H-h)/2" in g and lay.cam.crop() in g
    assert g.count("subtitles=") == 2 and g.endswith("[v]")
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/processing -q`
Expected: FAIL (`cam_only_layout`/`cam_only_filter` não existem).

- [ ] **Step 3: `layout.py`**

Acrescente (antes de `effective_layout`):

```python
MIN_CAM_WIDTH_PX = 400  # webcam mais estreita que isso ficaria borrada ampliada para 1080
CAM_ONLY_PAD = 0.06     # respiro em volta da webcam


@dataclass(frozen=True)
class CamOnly:
    cam: Rect        # recorte da webcam (com respiro) no vídeo original
    caption_y: int
    title_y: int


def cam_only_layout(src_w: int, src_h: int, fc: FaceCam) -> CamOnly | None:
    """Só a webcam, ampliada até 1080 de largura. None se a webcam for pequena demais."""
    px, py, pw, ph = facecam_pixels(fc, src_w, src_h)
    if pw < MIN_CAM_WIDTH_PX:
        return None
    padx, pady = pw * CAM_ONLY_PAD, ph * CAM_ONLY_PAD
    x0, y0 = max(0.0, px - padx), max(0.0, py - pady)
    x1, y1 = min(float(src_w), px + pw + padx), min(float(src_h), py + ph + pady)
    rect = Rect(int(x0) // 2 * 2, int(y0) // 2 * 2, _even(x1 - x0), _even(y1 - y0))
    return CamOnly(rect, FULL_CAPTION_Y, CANVAS_H // 6)
```

- [ ] **Step 4: `ffmpeg.py` — extrair `_tail` e criar `cam_only_filter`**

Em `split_filter`, recorte tudo a partir de `parts.append(f"[base]drawtext=…` até o `return ";".join(parts)` e troque por `return _tail(parts, credit, subs, title, extra_ass)`. Crie, logo acima de `split_filter`, a função com o trecho recortado:

```python
def _tail(parts: list[str], credit: str, subs: str | None, title: str | None,
          extra_ass: list[str] | None) -> str:
    """Final comum dos grafos: crédito, legenda, título e camadas extras sobre `[base]`."""
    parts.append(f"[base]drawtext=fontfile={FONT}:text='{credit}':fontcolor=white@0.9:"
                 "fontsize=34:x=(w-text_w)/2:y=h-110:box=1:boxcolor=black@0.45:"
                 "boxborderw=10[cred]")
    last = "cred"
    layers = [("subs", subs), ("ttl", title)]
    layers += [(f"x{i}", p) for i, p in enumerate(extra_ass or [])]
    for name, path in layers:
        if path:
            parts.append(f"[{last}]subtitles=filename='{path}'[{name}]")
            last = name
    parts.append(f"[{last}]null[v]")
    return ";".join(parts)
```

Depois de `split_filter`, acrescente:

```python
def cam_only_filter(lay: CamOnly, credit: str, subs: str | None, title: str | None,
                    extra_ass: list[str] | None = None) -> str:
    """Só a webcam: ampliada para 1080 de largura, centrada sobre o quadro desfocado e escurecido."""
    head = ["[0:v]split=2[b0][c0]",
            "[b0]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            "boxblur=40:4,colorchannelmixer=rr=0.55:gg=0.55:bb=0.55[bg]",
            f"[c0]{lay.cam.crop()},scale=1080:-2,setsar=1[cam]",
            "[bg][cam]overlay=0:(H-h)/2,fps=30[base]"]
    return _tail(head, credit, subs, title, extra_ass)
```

Importe `CamOnly, cam_only_layout, effective_layout` de `.layout` junto dos imports existentes do módulo.

- [ ] **Step 5: `render_split` e `render_final` escolhem o modo**

Em `render_split`, acrescente o parâmetro `screen_relevant: bool | None = None` (depois de `subject`) e troque o começo (da linha `src_w, src_h = await probe_dimensions(src)` até a definição de `ttl`, inclusive o cálculo de `lay` e de `subs`) por:

```python
    src_w, src_h = await probe_dimensions(src)
    mode = effective_layout(layout, facecam, screen_relevant)
    cam_only = (cam_only_layout(src_w, src_h, facecam)
                if mode == "cam_only" and facecam is not None else None)
    if mode == "cam_only" and cam_only is None:
        mode = "game"  # webcam pequena demais para ampliar sem borrar
    lay = (podcast_layout(src_w, src_h, subject) if mode == "podcast"
           else split_layout(src_w, src_h, facecam))
    caption_y = cam_only.caption_y if cam_only else lay.caption_y
    title_y = cam_only.title_y if cam_only else lay.title_y
    subs = None
    if subs_path and Path(subs_path).exists():
        subs = dst.with_name("subs_final.ass")
        subs.write_text(anchor_ass(Path(subs_path).read_text(encoding="utf-8"),
                                   540, caption_y), encoding="utf-8")
    ttl = None
    ass = title_ass(title, title_y) if title else None
    if ass:
        ttl = dst.with_name("title.ass")
        ttl.write_text(ass, encoding="utf-8")
```
e troque a linha que monta `graph` por:

```python
    paths = (subs.as_posix() if subs else None, ttl.as_posix() if ttl else None)
    graph = (cam_only_filter(cam_only, credit, *paths, extra_ass=extra) if cam_only
             else split_filter(lay, credit, *paths, extra_ass=extra))
```
Em `render_final`, acrescente `screen_relevant: bool | None = None` à assinatura e repasse `screen_relevant=screen_relevant` na chamada a `render_split`.

- [ ] **Step 6: Rodar e ver passar**

Run: `.venv/Scripts/python.exe -m pytest tests/processing -q`
Expected: passa (o teste de render real com FFmpeg fica `skipped` aqui; ele roda na Task 10).

- [ ] **Step 7: Commit**

```bash
git add src/liveclips/processing tests/processing
git commit -m "feat: layout só-câmera (webcam ampliada sobre fundo desfocado) quando a tela é irrelevante" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Checagem de rosto antes do render e ligação com o scheduler

Evita repetir o caso do clipe 2427 (Yuri22 fora do enquadramento). A IA dá uma caixa fixa para o clipe todo e ninguém conferia; agora, em 4 quadros amostrados, o rosto precisa cair dentro do recorte. Rosto fora do recorte → `MediaError` → `render_final` já cai no layout simples (jogo centrado sobre fundo desfocado). Sem rosto detectado ou sem OpenCV → confia na IA.

**Files:**
- Modify: `pyproject.toml` (dependência `opencv-python-headless`)
- Create: `src/liveclips/processing/faces.py`
- Create: `tests/processing/test_faces.py`
- Modify: `src/liveclips/processing/ffmpeg.py` (`render_split` chama `face_in_crop`)
- Modify: `src/liveclips/publishing/scheduler.py:253-255` (repassa `screen_relevant`)
- Test: `tests/publishing/test_scheduler.py`

**Interfaces:**
- Consumes: `Rect` de `liveclips.processing.layout`; `MediaError` de `ffmpeg.py`.
- Produces: `face_boxes(video: Path, samples: int = 4) -> list[list[tuple[int,int,int,int]]]`; `share_inside(frames, crop: Rect) -> float | None`; `async face_in_crop(video: Path, crop: Rect, min_share: float = 0.5) -> bool`.

- [ ] **Step 1: Dependência**

Run: `uv add opencv-python-headless`
Expected: `pyproject.toml` e `uv.lock` atualizados. (Cerca de 40 a 60 MB na imagem do container.)

- [ ] **Step 2: Escrever os testes que falham**

`tests/processing/test_faces.py`:

```python
from pathlib import Path

from liveclips.processing import faces
from liveclips.processing.layout import Rect

CROP = Rect(100, 0, 300, 600)


def test_share_inside_counts_frames_with_a_face_inside_the_crop():
    assert faces.share_inside([[], []], CROP) is None
    assert faces.share_inside([[(150, 100, 60, 60)], [(900, 100, 60, 60)]], CROP) == 0.5
    assert faces.share_inside([[(900, 100, 60, 60), (150, 100, 60, 60)]], CROP) == 1.0


async def test_face_outside_the_crop_is_rejected(monkeypatch):
    monkeypatch.setattr(faces, "face_boxes", lambda v, samples=4: [[(900, 100, 60, 60)]] * 4)
    assert await faces.face_in_crop(Path("x.mp4"), CROP) is False


async def test_no_face_or_detector_failure_trusts_the_ai(monkeypatch):
    monkeypatch.setattr(faces, "face_boxes", lambda v, samples=4: [[]] * 4)
    assert await faces.face_in_crop(Path("x.mp4"), CROP) is True

    def boom(v, samples=4):
        raise RuntimeError("sem opencv")

    monkeypatch.setattr(faces, "face_boxes", boom)
    assert await faces.face_in_crop(Path("x.mp4"), CROP) is True
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `.venv/Scripts/python.exe -m pytest tests/processing/test_faces.py -v`
Expected: FAIL (`ModuleNotFoundError: liveclips.processing.faces`).

- [ ] **Step 4: Implementar**

`src/liveclips/processing/faces.py`:

```python
"""Confere, antes de renderizar, se o rosto do streamer cabe no recorte escolhido pela IA."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from .layout import Rect

log = logging.getLogger(__name__)

Box = tuple[int, int, int, int]  # x, y, w, h em pixels do vídeo original
SAMPLES = 4
MIN_SHARE = 0.5  # metade dos quadros (com rosto) precisa ter um rosto dentro do recorte


def face_boxes(video: Path, samples: int = SAMPLES) -> list[list[Box]]:
    """Rostos frontais de cada quadro amostrado (lista vazia = nenhum rosto naquele quadro)."""
    import cv2

    cap = cv2.VideoCapture(str(video))
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        det = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        out: list[list[Box]] = []
        for k in range(samples):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (k + 0.5) / samples))
            ok, frame = cap.read()
            if not ok:
                out.append([])
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            found = det.detectMultiScale(gray, 1.1, 5, minSize=(60, 60))
            out.append([tuple(int(v) for v in f) for f in found])
        return out
    finally:
        cap.release()


def share_inside(frames: list[list[Box]], crop: Rect) -> float | None:
    """Fração dos quadros com rosto em que algum rosto tem o centro dentro de `crop`.
    None se nenhum rosto foi detectado (não dá para opinar)."""
    with_faces = [f for f in frames if f]
    if not with_faces:
        return None
    hit = sum(any(crop.x <= x + w / 2 <= crop.x + crop.w and crop.y <= y + h / 2 <= crop.y + crop.h
                  for x, y, w, h in f) for f in with_faces)
    return hit / len(with_faces)


async def face_in_crop(video: Path, crop: Rect, min_share: float = MIN_SHARE) -> bool:
    """False só quando há rostos no vídeo e (quase) nenhum cai dentro do recorte."""
    try:
        frames = await asyncio.to_thread(face_boxes, video)
    except Exception as e:  # sem OpenCV, vídeo ilegível…: confia na IA
        log.info("checagem de rosto indisponível: %s", e)
        return True
    share = share_inside(frames, crop)
    if share is not None and share < min_share:
        log.warning("rosto fora do recorte %s em %s (%.0f%% dos quadros)", crop, video, share * 100)
        return False
    return True
```

- [ ] **Step 5: Rodar e ver passar**

Run: `.venv/Scripts/python.exe -m pytest tests/processing/test_faces.py -v`
Expected: 3 passed.

- [ ] **Step 6: Ligar no `render_split`**

Em `ffmpeg.py` importe `from .faces import face_in_crop`. Em `render_split`, logo depois do cálculo de `caption_y`/`title_y` (Task 8), acrescente:

```python
    # onde se espera ver o streamer: a webcam (split/cam_only) ou a coluna do podcast;
    # jogo em tela cheia não é conferido (personagens do jogo também têm rosto)
    region = cam_only.cam if cam_only else (lay.cam if lay.cam is not None
                                            else (lay.game if mode == "podcast" else None))
    if region is not None and not await face_in_crop(src, region):
        raise MediaError("rosto do streamer fora do recorte")
```
`render_final` já captura `MediaError` e cai em `render_vertical` (jogo centrado sobre fundo desfocado).

- [ ] **Step 7: Scheduler repassa `screen_relevant`**

Em `scheduler.py`, na chamada a `self.render_fn(...)` dentro de `ensure_rendered`, acrescente ao final dos argumentos `, screen_relevant=verdict.screen_relevant` (depois de `subject=verdict.subject`). Os testes do scheduler usam `**kw` nos fakes, então não quebram. Acrescente em `tests/publishing/test_scheduler.py`, junto do teste de `layout="podcast"` (linha ~275), uma asserção de que o fake recebeu `kw["screen_relevant"]`:

```python
    assert calls_kw[-1]["screen_relevant"] is False
```
(adapte `calls_kw` ao nome que o fake desse teste usa para guardar `**kw`; o veredito do teste deve ser criado com `screen_relevant=False`).

- [ ] **Step 8: Rodar a suíte inteira**

Run: `.venv/Scripts/python.exe -m pytest -q`
Expected: tudo passa, FFmpeg real `skipped`.

- [ ] **Step 9: Commit**

```bash
git add pyproject.toml uv.lock src/liveclips/processing src/liveclips/publishing/scheduler.py tests
git commit -m "feat: confere o rosto do streamer no recorte antes de renderizar (cai no layout simples se sair)" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 10: Reavaliar o corte 20 e verificação final

**Files:**
- Create: `scripts/reeval_job.py`

**Interfaces:**
- Consumes: `DB.job_candidates(job_id)`, `DB.update(c)`, `DB.update_job(job_id, state=...)`, `State.REJECTED_AI`, `State.DETECTED`.

- [ ] **Step 1: Script de reavaliação**

`scripts/reeval_job.py`:

```python
"""Devolve à fila de avaliação os trechos de um job rejeitados pela IA, para reavaliar com o prompt novo.

Os caminhos de vídeo no banco são do container (/data/media/...): rode dentro dele.
    python scripts/reeval_job.py <job_id> [/data/liveclips.db]
"""
from __future__ import annotations

import sys

from liveclips.core.db import DB
from liveclips.core.models import State


def main(job_id: int, db_path: str) -> None:
    db = DB(db_path)
    n = 0
    for c in db.job_candidates(job_id):
        if c.state is State.REJECTED_AI:
            c.state, c.reason = State.DETECTED, None
            db.update(c)
            n += 1
    db.update_job(job_id, state="evaluating")  # o job volta a postar o resumo quando acabar
    print(f"{n} trecho(s) do job {job_id} voltaram para a fila")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    main(int(sys.argv[1]), sys.argv[2] if len(sys.argv) == 3 else "/data/liveclips.db")
```

- [ ] **Step 2: Suíte completa**

Run: `.venv/Scripts/python.exe -m pytest -q`
Expected: tudo passa.

- [ ] **Step 3: Teste de render real (só no container, que tem FFmpeg)**

Veja o nome do serviço em `docker-compose.yml` (`app`). Reconstrua e rode:

```bash
docker compose build app
docker compose run --rm -v ./tests:/app/tests app sh -c "pip install pytest pytest-asyncio && python -m pytest tests/processing/test_media.py -v"
```
(A imagem não tem pytest e o `.dockerignore` exclui `tests/`: por isso o volume e o `pip install`. O workdir da imagem é `/app`.)
Expected: `test_render_split_real_ffmpeg` (e as variantes `_cam_only` e `_series_badge`) rodam (não fica `skipped`) e passa.

- [ ] **Step 4: Olhar o resultado**

Com o app no ar, aprove (ou deixe renderizar) um clipe de cada tipo e **assista**: (a) selo "PARTE 1/2" visível e fora da barra do app; (b) clipe de reação com tela relevante em split; (c) clipe com tela irrelevante só-câmera sobre fundo desfocado; (d) título em tom de gente, ≤ 2 linhas; (e) duração tipicamente 15 a 35 s com o acontecimento logo no começo. Anote o que falhar como nova tarefa.

- [ ] **Step 5: Reavaliar o corte 20 (precisa do app e do Gemini)**

```bash
docker compose cp scripts/reeval_job.py app:/tmp/reeval_job.py
docker compose exec app python /tmp/reeval_job.py 20
```
Expected: "20 trecho(s) do job 20 voltaram para a fila" (ou o número de rejeitados atual). Com mínimo 7 e o prompt novo, os trechos do Grok/Xerex devem chegar ao `#aprovação`; os mornos (captura de câmera, leitura de chat) devem continuar rejeitados. **Atenção:** os recortes antigos têm 40 a 65 s (feitos antes da Task 6). Para testar o corte curto, rode o job de novo a partir do link (`https://www.youtube.com/watch?v=zmgInObmVdo`) pelo comando do bot.

- [ ] **Step 6: Commit**

```bash
git add scripts/reeval_job.py
git commit -m "feat: script para devolver trechos rejeitados de um job à fila de avaliação" -m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

## Auto-revisão

**Cobertura:** selo (1), mínimo 7 (2), verificação da IA com conjunto rotulado (3), calibração da nota/contexto/"na dúvida" e segurança de automutilação/deficiência (4), títulos Gen Z + legenda + partes (5), corte curto 15–35 s (6), relevância da tela e só-câmera (7, 8), checagem de rosto/2427 (9), reavaliação do corte 20 e render real (10). Recusados pelo usuário e fora do plano: `usage_metadata` e `media_resolution`.

**Placeholders:** nenhum passo remete a "similar à tarefa N"; as únicas instruções que dependem de leitura local são nomes de variáveis de testes existentes (Task 5 passo 5 e Task 9 passo 7), com a ação descrita.

**Consistência de tipos:** `screen_relevant: bool | None` (Verdict, `effective_layout`, `render_split`, `render_final`, scheduler); `CamOnly.cam: Rect` usado por `cam_only_filter` e por `face_in_crop`; `Topic.story`/`TopicCut.historia` ligados em `parse_topics` e `_cuts`; `snap_clip(..., tight)` chamado com `tight=not t.story`.

**Riscos conhecidos:** (1) o detector Haar só vê rostos frontais — de perfil ou olhando para baixo conta como "sem rosto" e confia na IA; (2) o selo em y=215 pode encostar em título de 3 linhas nos primeiros 5 s (o prompt limita o título a ~30 caracteres); (3) a nota 7 só é estável se a Task 4 passar no conjunto rotulado — se `ref_*` ficarem abaixo de 7, ajuste o prompt, não o mínimo.
