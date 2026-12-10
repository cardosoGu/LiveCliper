# Cortes virais: plano de implementação

> **Para agentes:** SUB-SKILL OBRIGATÓRIA: use superpowers:subagent-driven-development (recomendado) ou superpowers:executing-plans para executar este plano tarefa por tarefa. Os passos usam caixas (`- [ ]`) para acompanhar o progresso.

**Objetivo:** fazer cada clipe começar no gatilho, terminar logo depois da reação, durar no máximo 60 s, e mandar para a aprovação só os melhores de cada live, com nota e legenda mais confiáveis.

**Arquitetura:**
- **O que continua igual:** picos → IA de texto (`topics.py`) → `snap_clip` → corte → avaliação em vídeo → aprovação.
- **Passo novo de edição** (`ondemand/edit.py`), entre o `snap_clip` e o corte. O Gemini **ouve** um recorte do `audio.mp3` do job, com folga, e devolve início e fim. O app ajusta esses tempos às palavras da transcrição. Se a chamada falhar, vale o corte atual.
- **Reserva:** os clipes do sob demanda aprovados pela IA ficam num estado novo, `reserve`. Quando o job termina de avaliar, os N de maior nota sobem para `awaiting_approval`. O resto pode ser liberado pelo botão "Ver reserva" no Discord.
- **Prompt do avaliador:** passa a ter critérios genéricos, hashtags limpas e uma regra contra inventar quem falou.
- **Detector de rosto:** o YuNet substitui o Haar.

**Tecnologias:** Python 3.12, pydantic, google-genai (Gemini), ffmpeg, OpenCV (`cv2.FaceDetectorYN`), discord.py, pytest com pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-12-10-cortes-virais-design.md` (decisões D1 a D14).

## Regras globais

- Os testes rodam com `.venv/Scripts/python.exe -m pytest` (Windows, a partir da raiz `C:\TRABALHO\Live-Clips`). A suíte inteira deve passar ao fim de cada tarefa. A base de hoje é: 378 passed, 5 skipped.
- **Nenhum prompt geral pode citar um streamer ou um caso específico.** Os prompts gerais são `SYSTEM_PROMPT`, `TOPICS_PROMPT` e `EDIT_PROMPT`, e não podem conter "El Gato", "Grok", "Claude", "craude", "rato", "Xerex" nem "Sherex". O que é de um canal só entra pelo cadastro de streamer (`streamer_block`).
- O teto de um vídeo só é **60 s** (`MAX_LEN = 60.0`). A série ("PARTE 1/2") é só para `story=True`.
- Na edição pelo Gemini, a folga é de **30 s antes e 20 s depois** da janela do corte, e o Gemini recebe **só o áudio**.
- O padrão de clipes por live é **5** (`AI_TOP_N`), ajustável no painel. Cada série conta como um clipe.
- As mensagens de commit são em português e terminam com o rodapé `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, num segundo `-m`.
- Nada é baixado da internet sem a autorização explícita do usuário. Isso inclui o modelo do YuNet na Tarefa 8.
- Não publicar nem dar push.

## Mapa de arquivos

| Arquivo | O que muda |
|---|---|
| `src/liveclips/ondemand/snap.py` | Sai a folga fixa (`TOPIC_TAIL`). O fim vai até o fim da frase em andamento. `MAX_LEN = 60`. |
| `src/liveclips/ondemand/series.py` | `SINGLE_MAX = 60`. |
| `src/liveclips/ondemand/topics.py` | Janela de texto de 90 s antes e 45 s depois. O prompt pede o corte mais curto e restringe o modo `historia`. |
| `src/liveclips/ai/text.py` | Nova função `ask_audio_json`, que manda áudio e texto ao Gemini e recebe JSON. |
| `src/liveclips/ondemand/edit.py` (novo) | O editor: recorta o áudio, monta o prompt, pede início e fim, faz a segunda chamada se passar de 60 s e ajusta às palavras. |
| `src/liveclips/ondemand/jobs.py` | Chama o editor no `_cuts` (com cache em `edits.json`). Promove os N melhores, libera a reserva e expira a reserva antiga. |
| `src/liveclips/core/models.py` | Novo estado `State.RESERVE`. |
| `src/liveclips/core/db.py` | A reserva fica protegida da limpeza de mídia. Novo `expire_reserve`. |
| `src/liveclips/processing/pipeline.py` | O que a IA aprova no sob demanda vai para `RESERVE`. |
| `src/liveclips/core/config.py`, `control/runtime.py`, `control/panel.py`, `control/discord_bot.py` | Configuração `top_n`, seletor no painel e botão "Ver reserva". |
| `src/liveclips/ai/prompt.py`, `ai/verdict.py`, `publishing/caption.py` | Critérios de nota, hashtags e quem falou. |
| `src/liveclips/processing/faces.py`, `processing/models/` (novo), `pyproject.toml` | Detector YuNet, com o Haar como plano B. |

---

### Tarefa 1: fim do corte sem folga fixa e teto de 60 s (D2, D9)

**Arquivos:**
- Alterar: `src/liveclips/ondemand/snap.py`
- Alterar: `src/liveclips/ondemand/series.py:6`
- Testes: `tests/ondemand/test_peaks_snap.py`, `tests/ondemand/test_series.py`

**Interfaces:**
- Produz: `snap.MAX_LEN = 60.0`, `series.SINGLE_MAX = 60.0`. A assinatura de `snap_clip` não muda. `TOPIC_TAIL` deixa de existir.

- [ ] **Passo 1: ajustar os testes.**

Em `tests/ondemand/test_peaks_snap.py`:
- Troque o import para `from liveclips.ondemand.snap import (MAX_LEN, ends_sentence, extend_past_reaction, sentences, snap_clip)`.
- Substitua o teste `test_tight_snap_does_not_end_before_the_topic_end_so_the_payoff_survives` por:

```python
def test_tight_snap_ends_at_the_first_sentence_end_after_the_ai_end():
    """Sem folga fixa: só termina a frase em andamento (D2)."""
    words = make_words(n_sentences=60)  # frase k vai de 3k a 3k+2.9
    s, e = snap_clip(words, peak=90.0, start=80.0, end=100.0)
    assert e == 101.9, (s, e)  # a frase que estava no meio em 100 s termina em 101.9
    _assert_sentence_aligned(words, s, e)


def test_tight_snap_keeps_an_end_that_already_closes_a_sentence():
    words = make_words(n_sentences=60)
    s, e = snap_clip(words, peak=90.0, start=80.0, end=98.9)
    assert e == 98.9


def test_platform_limit_is_sixty_seconds():
    assert MAX_LEN == 60.0
```

- Em `test_tight_snap_keeps_the_whole_topic_window_up_to_the_platform_limit`, troque `assert s <= 60.0 + 3.0 and e >= 120.0 and e - s <= MAX_LEN` por `assert s <= 60.0 + 3.0 and e >= 119.0 and e - s <= MAX_LEN`.
- Em `test_story_mode_keeps_the_wide_window` nada muda: o `max_len=116.0` continua explícito.

Em `tests/ondemand/test_series.py`, acrescente:

```python
def test_single_clip_limit_is_sixty_seconds():
    from liveclips.ondemand.series import SINGLE_MAX
    assert SINGLE_MAX == 60.0
```

- [ ] **Passo 2: rodar e ver falhar.**

Rode: `.venv/Scripts/python.exe -m pytest tests/ondemand/test_peaks_snap.py tests/ondemand/test_series.py -q`
O esperado é FAIL: o import de `TOPIC_TAIL` some, `e == 101.9` falha (hoje dá cerca de 106) e `MAX_LEN` ainda vale 65.

- [ ] **Passo 3: implementar.**

Em `snap.py`, apague a linha `TOPIC_TAIL = ...` e troque `MAX_LEN = 65.0` por `MAX_LEN = 60.0`. No `snap_clip`, troque o trecho do `search = ...` até `if s is None or e is None:` por:

```python
    search = SEARCH_TIGHT if tight else SEARCH
    starts, ends = sentence_starts(words), sentence_ends(words)
    s_hi, e_lo = peak - MIN_PRE_ROLL, peak + MIN_POST_ROLL
    s = _nearest(starts, start, start - search, min(start + search, s_hi))
    if s is None:
        s = _nearest([w["start"] for w in words], start, start - search, s_hi)
    e = None
    if tight:  # sem folga fixa: só termina a frase que estiver em andamento no fim escolhido
        after = [b for b in ends if max(end - 0.3, e_lo) <= b <= end + SEARCH]
        e = after[0] if after else None
    if e is None:
        e = _nearest(ends, end, max(end - search, e_lo), end + search)
    if e is None:
        e = _nearest([w["end"] for w in words], end, e_lo, end + search)
    if s is None or e is None:
        return None
```

No bloco `if tight and e - s < MIN_LEN:`, troque `orig_end + search` por `end + search` e apague a variável `orig_end`, que não é mais usada. Em `series.py`, troque `SINGLE_MAX = 65.0` por `SINGLE_MAX = 60.0`.

- [ ] **Passo 4: rodar a suíte inteira.**

Rode: `.venv/Scripts/python.exe -m pytest -q`
O esperado é tudo passando. Se algum teste de `test_jobs.py` depender dos 65 s, ajuste só o número esperado, nunca a lógica.

- [ ] **Passo 5: commit.**

```bash
git add src/liveclips/ondemand/snap.py src/liveclips/ondemand/series.py tests/ondemand/test_peaks_snap.py tests/ondemand/test_series.py
git commit -m "fix: fim do corte só termina a frase em andamento (sem folga fixa de 6 s) e teto de 60 s" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Tarefa 2: prompt de momentos mais curto e janela de texto menor (D3, D4)

**Arquivos:**
- Alterar: `src/liveclips/ondemand/topics.py:12-36`
- Testes: `tests/ondemand/test_topics.py`

**Interfaces:**
- Produz: `WINDOW_BEFORE = 90`, `WINDOW_AFTER = 45`. O formato de `TopicCut` e `Topic` não muda.

- [ ] **Passo 1: escrever os testes.**

Acrescente em `tests/ondemand/test_topics.py`:

```python
from liveclips.ondemand import topics as topics_mod


def test_text_window_is_ninety_before_and_fortyfive_after():
    assert (topics_mod.WINDOW_BEFORE, topics_mod.WINDOW_AFTER) == (90, 45)


def test_prompt_asks_for_the_shortest_complete_cut_and_restricts_story_mode():
    p = topics_mod.TOPICS_PROMPT
    assert "mais curto" in p.lower() and "gatilho" in p.lower()
    assert "Nunca corte o gatilho" in p
    assert "60 s" in p
    assert "etapas" in p and "se arrasta" in p


def test_general_prompts_never_name_a_streamer():
    for name in ("El Gato", "Grok", "Claude", "craude", "rato", "Xerex", "Sherex"):
        assert name not in topics_mod.TOPICS_PROMPT
```

No teste que já existe, `test_prompt_asks_for_the_whole_story_without_a_fixed_duration`, troque a verificação `"não existe duração fixa" in ...` por `"mais curto" in TOPICS_PROMPT.lower()` (o restante continua). Se algum teste montar janelas de 150 s, ajuste para os novos 90 e 45.

- [ ] **Passo 2: rodar e ver falhar.**

Rode: `.venv/Scripts/python.exe -m pytest tests/ondemand/test_topics.py -q`
O esperado é FAIL nos testes novos.

- [ ] **Passo 3: implementar.**

Em `topics.py`, troque `WINDOW_BEFORE = 150` e `WINDOW_AFTER = 90` por `WINDOW_BEFORE = 90` e `WINDOW_AFTER = 45`. No `TOPICS_PROMPT`, troque o bloco que começa em `- inicio e fim em SEGUNDOS` e vai até `Na dúvida, historia=false;` por:

```
- inicio e fim em SEGUNDOS desde o começo do vídeo: o corte MAIS CURTO que ainda conta a história
  inteira. O pico (chat/risada) quase sempre vem DEPOIS do gatilho: volte no texto até achar o que
  provocou a reação (a fala de outra pessoa, da IA, do chat ou da doação, a pergunta, o erro) e
  COMECE nela, mesmo que a parte mais engraçada venha depois. Nunca corte o gatilho; corte só o
  tempo morto antes dele. Termine logo depois da reação final e do último comentário que fecha a
  piada, sem deixar o momento "respirar". O que dá para tirar sem perder o entendimento, fica de
  fora. A maioria dos cortes fica entre 20 e 45 s; o máximo é 60 s;
- historia=true apenas quando é uma narrativa contada em etapas (vários acontecimentos em
  sequência, com virada no fim), nunca para um momento que se arrasta; aí a janela pode chegar a
  ~2 min. Na dúvida, historia=false;
```

- [ ] **Passo 4: rodar a suíte inteira.**

Rode: `.venv/Scripts/python.exe -m pytest -q`
O esperado é tudo passando.

- [ ] **Passo 5: commit.**

```bash
git add src/liveclips/ondemand/topics.py tests/ondemand/test_topics.py
git commit -m "feat: IA de momentos pede o corte mais curto (gatilho a reação), limita a história e lê 90/45 s" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Tarefa 3: Gemini que ouve o áudio e o módulo do editor (D5, D9)

**Arquivos:**
- Alterar: `src/liveclips/ai/text.py`
- Criar: `src/liveclips/ondemand/edit.py`
- Testes: `tests/ai/test_text_audio.py` (novo), `tests/ondemand/test_edit.py` (novo)

**Interfaces:**
- Consome: `snap.MAX_LEN` (60.0), `snap.MIN_LEN`, `snap.sentences` e `snap.extend_past_reaction`, além de `processing.ffmpeg.run`.
- Produz:
  - `ai.text.ask_audio_json(cfg, audio: Path, prompt: str, model_cls, db=None, gemini=_gemini_audio) -> BaseModel`, que levanta `AIUnavailable` em qualquer falha.
  - `ondemand.edit.refine_cut(cfg, audio: Path, words: list[dict], start: float, end: float, why: str, rms, work: Path, db=None, context: str = "", ask=ask_audio_json, cut=cut_audio) -> tuple[float, float] | None`. Os tempos são relativos à fonte (os mesmos da transcrição). Devolve `None` quando não dá certo.
  - `ondemand.edit.snap_to_words(words, s, e, rms=None, max_len=MAX_LEN) -> tuple[float, float] | None`.
  - As constantes `PAD_BEFORE = 30.0` e `PAD_AFTER = 20.0`, e o prompt `EDIT_PROMPT`.

- [ ] **Passo 1: escrever os testes do `ask_audio_json`.**

Crie `tests/ai/test_text_audio.py`:

```python
from pathlib import Path

import pytest
from pydantic import BaseModel

from liveclips.ai.evaluator import AIUnavailable
from liveclips.ai.text import ask_audio_json
from liveclips.core.config import load_settings


class Out(BaseModel):
    inicio: float
    fim: float


async def test_audio_answer_is_parsed(tmp_path):
    cfg = load_settings({"GEMINI_API_KEY": "k"})
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x")
    seen = {}

    async def fake(cfg, path, prompt, model_cls):
        seen["path"], seen["prompt"] = path, prompt
        return '{"inicio": 3.5, "fim": 30}'

    out = await ask_audio_json(cfg, audio, "ouça", Out, gemini=fake)
    assert (out.inicio, out.fim) == (3.5, 30.0)
    assert seen == {"path": audio, "prompt": "ouça"}


async def test_audio_without_key_or_with_error_is_unavailable(tmp_path):
    with pytest.raises(AIUnavailable):
        await ask_audio_json(load_settings({}), Path("a.mp3"), "p", Out)

    async def boom(cfg, path, prompt, model_cls):
        raise RuntimeError("503")

    with pytest.raises(AIUnavailable):
        await ask_audio_json(load_settings({"GEMINI_API_KEY": "k"}), Path("a.mp3"), "p", Out,
                             gemini=boom)
```

- [ ] **Passo 2: escrever os testes do editor.**

Crie `tests/ondemand/test_edit.py`:

```python
from pathlib import Path

import numpy as np

from liveclips.ai.evaluator import AIUnavailable
from liveclips.core.config import load_settings
from liveclips.ondemand import edit
from liveclips.ondemand.edit import EditCut, refine_cut, snap_to_words


def make_words(n_sentences=60, words_per=5):
    words, t = [], 0.0
    for s in range(n_sentences):
        for i in range(words_per):
            w = f"p{s}_{i}" + ("." if i == words_per - 1 else "")
            words.append({"word": w, "start": round(t, 2), "end": round(t + 0.5, 2)})
            t += 0.6
    return words


CFG = load_settings({"GEMINI_API_KEY": "k"})


async def fake_cut(src, start, end, dest):
    dest.write_bytes(b"mp3")
    return dest


def asker(*answers):
    calls = []

    async def ask(cfg, audio, prompt, model_cls, db=None):
        calls.append(prompt)
        a = answers[len(calls) - 1]
        if isinstance(a, Exception):
            raise a
        return EditCut(inicio=a[0], fim=a[1], motivo="x")

    ask.calls = calls
    return ask


def test_snap_to_words_never_cuts_a_word_and_respects_the_limit():
    words = make_words()
    assert snap_to_words(words, 31.0, 50.2) == (30.6, 50.3)  # inclui a palavra cortada em 31.0
    s, e = snap_to_words(words, 0.0, 170.0)
    assert e - s <= 60.0 and e in {w["end"] for w in words}
    assert snap_to_words(words, 31.0, 36.0) is None  # menos de 15 s


async def test_refine_returns_times_relative_to_the_source(tmp_path):
    words = make_words()
    ask = asker((12.0, 40.0))  # o áudio começa em 60 - 30 = 30 s
    got = await refine_cut(CFG, Path("audio.mp3"), words, 60.0, 90.0, "boa", None, tmp_path,
                           ask=ask, cut=fake_cut)
    assert got == (42.0, 70.1)
    prompt = ask.calls[0]
    assert "[0.0]" in prompt or "[0.6]" in prompt  # tempos relativos ao trecho
    assert "boa" in prompt
    assert not list(tmp_path.glob("edit_*.mp3"))  # o recorte de áudio é apagado


async def test_too_long_answer_gets_one_shorter_retry_then_is_capped(tmp_path):
    words = make_words()
    ask = asker((0.0, 75.0), (5.0, 45.0))
    got = await refine_cut(CFG, Path("a.mp3"), words, 60.0, 100.0, "longo", None, tmp_path,
                           ask=ask, cut=fake_cut)
    assert len(ask.calls) == 2 and "mais curta" in ask.calls[1]
    assert got == (34.8, 74.9)
    ask2 = asker((0.0, 75.0), (0.0, 80.0))
    s, e = await refine_cut(CFG, Path("a.mp3"), words, 60.0, 100.0, "longo", None, tmp_path,
                            ask=ask2, cut=fake_cut)
    assert e - s <= 60.0


async def test_any_failure_returns_none_so_the_old_cut_is_used(tmp_path):
    words = make_words()
    assert await refine_cut(CFG, Path("a.mp3"), words, 60.0, 90.0, "x", None, tmp_path,
                            ask=asker(AIUnavailable("503")), cut=fake_cut) is None
    assert await refine_cut(CFG, Path("a.mp3"), words, 60.0, 90.0, "x", None, tmp_path,
                            ask=asker((40.0, 10.0)), cut=fake_cut) is None  # fim antes do início

    async def broken_cut(src, start, end, dest):
        raise RuntimeError("ffmpeg")

    assert await refine_cut(CFG, Path("a.mp3"), words, 60.0, 90.0, "x", None, tmp_path,
                            ask=asker((1.0, 30.0)), cut=broken_cut) is None


async def test_reaction_after_the_last_word_is_kept(tmp_path):
    words = [w for w in make_words() if not 70.15 < w["start"] < 80.0]  # silêncio de fala depois de 70.1
    rms = np.full(200, -30.0)
    rms[71:74] = -15.0  # risada logo depois da palavra que termina em 70.1
    got = await refine_cut(CFG, Path("a.mp3"), words, 60.0, 90.0, "x", rms, tmp_path,
                           ask=asker((12.0, 40.0)), cut=fake_cut)
    assert got[1] > 70.1


def test_edit_prompt_is_generic_and_protects_the_trigger():
    p = edit.EDIT_PROMPT
    for name in ("El Gato", "Grok", "Claude", "craude", "rato", "Xerex", "Sherex"):
        assert name not in p
    assert "Nunca corte o gatilho" in p and "OUÇA" in p
    assert "automutilação" in p
```

Conferência das contas dos testes:
- `make_words` cria palavras de 0,5 s a cada 0,6 s, e a frase k vai de 3k a 3k + 2,9.
- Em 31,0, a primeira palavra cujo fim passa de 31,05 é a de 30,6 a 31,1, que contém o 31,0. O corte começa nela, para não comer a palavra. Em 50,2, a última palavra que começa antes de 50,15 é a de 49,8 a 50,3.
- No teste relativo à fonte, o recorte vai de 30 a 110 s. Então 30 + 12 = 42,0, que é uma palavra que começa exatamente em 42,0. E 30 + 40 = 70,0, cuja última palavra começa em 69,6 e termina em 70,1.
- No teste da segunda chamada, o recorte vai de 30 a 120 s. Então 30 + 5 = 35, que cai na palavra de 34,8 a 35,3. E 30 + 45 = 75, que cai na palavra de 74,4 a 74,9.
- No teste da risada, as palavras entre 70,15 e 80 s foram tiradas. Assim, depois de 70,1, a risada de 71 a 74 s estende o fim até 74,0.

Se alguma conta não bater ao implementar, recalcule com essa mesma regra (início na primeira palavra que termina depois de s + 0,05; fim na última palavra que começa antes de e − 0,05). Não mude a regra para encaixar no número.

- [ ] **Passo 3: rodar e ver falhar.**

Rode: `.venv/Scripts/python.exe -m pytest tests/ai/test_text_audio.py tests/ondemand/test_edit.py -q`
O esperado é FAIL, porque o import não existe.

- [ ] **Passo 4: implementar o `ask_audio_json` em `ai/text.py`.**

Acrescente:

```python
async def _gemini_audio(cfg, audio: Path, prompt: str, model_cls: type[BaseModel]) -> str:
    def call() -> str:
        from google.genai import types

        data = Path(audio).read_bytes()
        config = types.GenerateContentConfig(response_mime_type="application/json",
                                             response_schema=model_cls, temperature=0.2)
        keys = cfg.gemini_api_keys or ((cfg.gemini_api_key,) if cfg.gemini_api_key else ())
        errors = []
        for model in model_list(cfg.gemini_model):
            for n, key in enumerate(keys, 1):
                try:
                    part = types.Part.from_bytes(data=data, mime_type="audio/mp3")
                    resp = _gemini_client(key).models.generate_content(
                        model=model, contents=[part, prompt], config=config)
                    return resp.text
                except Exception as e:
                    errors.append(f"{model}/chave{n}: {str(e)[:100]}")
        raise RuntimeError("Gemini (áudio) falhou: " + " | ".join(errors))

    return await asyncio.to_thread(call)


async def ask_audio_json(cfg, audio: Path, prompt: str, model_cls: type[BaseModel], db=None,
                         gemini=_gemini_audio) -> BaseModel:
    """Como ask_json, mas o Gemini OUVE o áudio junto com o texto."""
    if not (cfg.gemini_api_keys or cfg.gemini_api_key):
        raise AIUnavailable("nenhuma chave do Gemini configurada")
    try:
        return model_cls.model_validate_json(await gemini(cfg, audio, prompt, model_cls))
    except Exception as e:
        log.warning("IA de áudio (Gemini) falhou: %s", str(e)[:200])
        raise AIUnavailable(str(e)[:200]) from e
```

Inclua também `from pathlib import Path` nos imports.

- [ ] **Passo 5: implementar o `ondemand/edit.py`.**

```python
"""Editor: o Gemini OUVE o trecho (com folga) e marca onde a história começa e termina.

Os tempos devolvidos são ajustados às palavras da transcrição: nunca corta no meio de uma
palavra. Qualquer falha devolve None e o corte da IA de texto continua valendo."""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from pydantic import BaseModel

from ..ai.text import ask_audio_json
from ..processing.ffmpeg import run
from .snap import MAX_LEN, MIN_LEN, extend_past_reaction, sentences

log = logging.getLogger(__name__)

PAD_BEFORE = 30.0
PAD_AFTER = 20.0

EDIT_PROMPT = """Você é editor de cortes de um perfil brasileiro de clipes (Reels, TikTok, Shorts).
OUÇA o áudio: é um trecho de live com folga antes e depois de um momento que pode virar clipe.
Abaixo vai a transcrição, com o tempo [s] de cada frase em segundos desde o começo DESTE áudio.

Marque o corte mais curto que ainda conta a história inteira:
- inicio: o GATILHO, a fala ou acontecimento que provoca tudo (pode ser de outra pessoa, de uma
  IA com quem o streamer conversa, de uma doação ou do chat). Comece nele, mesmo que a parte
  mais engraçada venha depois. Nunca corte o gatilho; corte só o tempo morto antes dele;
- fim: logo depois da reação final do streamer e do último comentário que fecha a piada, sem
  deixar o momento "respirar" e sem tempo parado depois da reação;
- o que dá para tirar sem perder o entendimento, fica de fora; no máximo {max_len:.0f} s;
- se houver fala de crise emocional séria, automutilação ou suicídio, termine ANTES dela.
Use a voz e o tom para saber quem fala e onde está a reação (risada, grito, silêncio).
Responda só o JSON: inicio e fim em segundos desde o começo deste áudio, e motivo em 1 frase.

Momento indicado pela leitura do texto: {why}"""

SHORTER = ("\n\nO corte que você marcou tem {dur:.0f} s. Marque uma versão mais curta da mesma "
           "história, com no máximo {max_len:.0f} s, mantendo o gatilho e a reação.")


class EditCut(BaseModel):
    inicio: float
    fim: float
    motivo: str = ""


async def cut_audio(src: Path, start: float, end: float, dest: Path) -> Path:
    await run("ffmpeg", "-y", "-v", "error", "-ss", f"{start:.2f}", "-i", str(src),
              "-t", f"{end - start:.2f}", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(dest),
              timeout=120)
    return dest


def build_edit_prompt(words: list[dict], lo: float, hi: float, why: str,
                      context: str = "") -> str:
    lines = [f"[{max(0.0, a - lo):.1f}] {txt}" for a, b, txt in sentences(words)
             if b >= lo and a <= hi]
    head = EDIT_PROMPT.format(max_len=MAX_LEN, why=why or "(sem descrição)")
    if context:
        head += "\n\n" + context
    return head + "\n\nTranscrição:\n" + ("\n".join(lines) or "(sem fala)")


def snap_to_words(words: list[dict], s: float, e: float, rms: np.ndarray | None = None,
                  max_len: float = MAX_LEN) -> tuple[float, float] | None:
    """Começa na primeira palavra que termina depois de `s` e termina na última que começa
    antes de `e` (nunca no meio de uma palavra), sem passar de `max_len`; a risada logo
    depois da última palavra entra."""
    inside = [w for w in words if w["end"] > s + 0.05 and w["start"] < e - 0.05]
    if not inside:
        return None
    s2 = inside[0]["start"]
    fit = [w for w in inside if w["end"] <= s2 + max_len]
    if not fit:
        return None
    e2 = min(extend_past_reaction(fit[-1]["end"], words, rms), s2 + max_len)
    if e2 - s2 < MIN_LEN:
        return None
    return round(s2, 2), round(e2, 2)


async def refine_cut(cfg, audio: Path, words: list[dict], start: float, end: float, why: str,
                     rms: np.ndarray | None, work: Path, db=None, context: str = "",
                     ask=ask_audio_json, cut=cut_audio) -> tuple[float, float] | None:
    if not words:
        return None
    lo = max(0.0, start - PAD_BEFORE)
    hi = max(end, min(end + PAD_AFTER, words[-1]["end"] + PAD_AFTER))
    clip = Path(work) / f"edit_{int(lo * 10)}.mp3"
    try:
        await cut(audio, lo, hi, clip)
        prompt = build_edit_prompt(words, lo, hi, why, context)
        ans = await ask(cfg, clip, prompt, EditCut, db=db)
        s, e = lo + ans.inicio, lo + ans.fim
        if e - s > MAX_LEN:
            ans = await ask(cfg, clip, prompt + SHORTER.format(dur=e - s, max_len=MAX_LEN),
                            EditCut, db=db)
            s, e = lo + ans.inicio, lo + ans.fim
    except Exception as ex:  # IA fora, ffmpeg, resposta inválida: fica o corte de antes
        log.warning("editor não ajustou o corte %.0f-%.0f s: %s", start, end, str(ex)[:200])
        return None
    finally:
        clip.unlink(missing_ok=True)
    if not (lo - 1 <= s < e <= hi + 1):
        log.warning("editor devolveu tempos fora do trecho: %.1f-%.1f (trecho %.1f-%.1f)",
                    s, e, lo, hi)
        return None
    return snap_to_words(words, s, e, rms)
```

- [ ] **Passo 6: rodar e ver passar.**

Rode: `.venv/Scripts/python.exe -m pytest tests/ai/test_text_audio.py tests/ondemand/test_edit.py -q`, depois `.venv/Scripts/python.exe -m pytest -q`.
O esperado é tudo passando.

- [ ] **Passo 7: commit.**

```bash
git add src/liveclips/ai/text.py src/liveclips/ondemand/edit.py tests/ai/test_text_audio.py tests/ondemand/test_edit.py
git commit -m "feat: editor em que o Gemini ouve o trecho com folga e marca do gatilho ao fim da reação" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Tarefa 4: ligar o editor ao recorte do job (D5)

**Arquivos:**
- Alterar: `src/liveclips/ondemand/jobs.py`
- Testes: `tests/ondemand/test_jobs.py`

**Interfaces:**
- Consome: `edit.refine_cut` (Tarefa 3).
- Produz:
  - `OnDemandOps.edit: Op | None = None`, um campo novo e último da dataclass.
  - O `OnDemandRunner` construído sem `ops` liga o editor de verdade. Com `ops` explícito, como nos testes, o editor só roda se `ops.edit` for definido.

- [ ] **Passo 1: escrever os testes.**

Acrescente em `tests/ondemand/test_jobs.py`:

```python
async def test_editor_moves_the_cut_and_is_cached(db, tmp_path):
    r, notes, calls = make(db, tmp_path)
    seen = []

    async def fake_edit(cfg, audio, words, start, end, why, rms, work, db=None, context=""):
        seen.append((start, end, why))
        return 31.2, 50.3

    r.ops.edit = fake_edit
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    assert (c.start_s, c.end_s) == (31.2, 50.3)
    assert seen and seen[0][2] == "boa" and seen[0][0] <= 30.0 and seen[0][1] >= 60.0
    assert any("ouvindo" in t for _, t in notes.progress)
    # rodar de novo (reinício) não chama o editor outra vez
    db.update_job(jid, state="queued")
    await r.process(db.get_job(jid))
    assert len(seen) == 1


async def test_editor_failure_keeps_the_text_cut(db, tmp_path):
    r, _, _ = make(db, tmp_path)

    async def fails(*a, **k):
        return None

    r.ops.edit = fails
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    [c] = db.job_candidates(jid)
    assert c.start_s <= 34.0 and c.end_s >= 43.0  # o mesmo corte de sempre


async def test_story_topics_skip_the_editor(db, tmp_path):
    r, _, _ = make(db, tmp_path,
                   topic=Topic(peak=60.0, start=10.0, end=115.0, why="longo", story=True))
    called = []

    async def fake_edit(*a, **k):
        called.append(1)
        return 0.0, 30.0

    r.ops.edit = fake_edit
    jid = r.enqueue("u", "", None, None)
    await r.process(db.get_job(jid))
    assert not called


def test_default_runner_turns_the_editor_on(db, tmp_path):
    from liveclips.ondemand import edit
    r = OnDemandRunner(db, load_settings({}), None, tmp_path / "j", tmp_path / "m", Notes())
    assert r.ops.edit is edit.refine_cut
```

- [ ] **Passo 2: rodar e ver falhar.**

Rode: `.venv/Scripts/python.exe -m pytest tests/ondemand/test_jobs.py -q`
O esperado é FAIL, porque `OnDemandOps` não tem `edit`.

- [ ] **Passo 3: implementar.**

Em `jobs.py`:
1. Mude o import para `from . import edit as edit_mod, ingest, longtranscribe, signals`.
2. No fim da dataclass `OnDemandOps`, acrescente `edit: Op | None = None  # editor que ouve o áudio; ligado no runner padrão`.
3. No `__init__`, troque `self.ops = ops or OnDemandOps()` por `self.ops = ops or OnDemandOps(edit=edit_mod.refine_cut)`.
4. No `process`, troque `made = await self._cuts(job, meta, source, transcript, topics, rms)` por `made = await self._cuts(job, work, meta, source, transcript, topics, rms, audio)`.
5. Mude a assinatura para `async def _cuts(self, job, work, meta, source, transcript, topics, rms, audio) -> int:`. Logo depois do bloco `if whole is None: ... continue`, acrescente:

```python
            if not t.story:
                whole = await self._edited(job, work, meta, audio, transcript, t, whole, rms)
```

6. Crie o método abaixo:

```python
    async def _edited(self, job, work, meta, audio, transcript, t, whole, rms):
        """O Gemini ouve o trecho com folga e acerta início e fim; falhou, fica `whole`."""
        if self.ops.edit is None:
            return whole
        path = work / "edits.json"
        cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        key = f"{t.start:.1f}-{t.end:.1f}"
        if key in cache:
            return tuple(cache[key])
        await self._progress(job, "edit", "🎧 a IA está ouvindo os momentos para acertar o corte…")
        context = streamer_block(self.db, meta.credit_hint, meta.channel)
        got = await self.ops.edit(self.cfg, audio, transcript.words, min(whole[0], t.start),
                                  max(whole[1], t.end), t.why, rms, work, db=self.db,
                                  context=context)
        if got is None:
            return whole
        cache[key] = list(got)
        path.write_text(json.dumps(cache), encoding="utf-8")
        return tuple(got)
```

- [ ] **Passo 4: rodar a suíte inteira.**

Rode: `.venv/Scripts/python.exe -m pytest -q`
O esperado é tudo passando.

- [ ] **Passo 5: commit.**

```bash
git add src/liveclips/ondemand/jobs.py tests/ondemand/test_jobs.py
git commit -m "feat: corte do sob demanda passa pelo editor que ouve o áudio (com cache e plano B)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Tarefa 5: reserva e só os N melhores por job (D8, núcleo)

**Arquivos:**
- Alterar: `src/liveclips/core/models.py`, `src/liveclips/core/db.py`, `src/liveclips/processing/pipeline.py`, `src/liveclips/ondemand/jobs.py`, `src/liveclips/core/config.py`, `src/liveclips/control/runtime.py`
- Testes: `tests/processing/test_pipeline.py`, `tests/ondemand/test_jobs.py`, `tests/core/test_db.py` (ou o arquivo de testes de banco que já existir), `tests/control/test_runtime.py`

**Interfaces:**
- Produz:
  - `State.RESERVE = "reserve"`.
  - `Settings.ai_top_n: int`, lido de `AI_TOP_N` com padrão 5.
  - `RuntimeSettings.top_n() -> int` e `set_top_n(value: int)`, que aceita valores de 1 a 20, guarda na chave `top_n` da tabela kv e levanta `ValueError` fora disso.
  - `OnDemandRunner.promote(job_id: int, n: int) -> int`, que devolve quantos clipes subiram (cada série conta como um).
  - `OnDemandRunner.release_reserve(job_id: int) -> str`.
  - `DB.expire_reserve(before: datetime) -> int`.

- [ ] **Passo 1: escrever os testes.**

Em `tests/control/test_runtime.py`, acrescente:

```python
def test_top_n_defaults_to_five_and_is_bounded(db):
    import pytest
    from liveclips.control.runtime import RuntimeSettings
    from liveclips.core.config import load_settings
    rt = RuntimeSettings(db, load_settings({}))
    assert rt.top_n() == 5
    rt.set_top_n(8)
    assert rt.top_n() == 8
    with pytest.raises(ValueError):
        rt.set_top_n(0)
```

Em `tests/processing/test_pipeline.py`, acrescente (usando o `make_pipeline`, o `verdict` e o `make_candidate` que já existem no arquivo; leia o `test_good_clip_awaits_approval` para copiar a forma de criar o candidato com mídia):

```python
async def test_ondemand_clip_that_passes_goes_to_the_reserve(db, tmp_path):
    p, c = make_pipeline(db, tmp_path, verdict(8.0))
    c.job_id = 7
    db.update(c)
    assert await p.tick() == 1
    got = db.get(c.id)
    assert got.state is State.RESERVE and got.ai_score == 8.0  # o job escolhe os N melhores


async def test_ondemand_clip_below_the_minimum_is_still_rejected(db, tmp_path):
    p, c = make_pipeline(db, tmp_path, verdict(5.0))
    c.job_id = 7
    db.update(c)
    await p.tick()
    assert db.get(c.id).state is State.REJECTED_AI
```

O teste `test_good_clip_awaits_approval`, que já existe, continua esperando `AWAITING_APPROVAL` para um candidato sem `job_id`.

Em `tests/ondemand/test_jobs.py`, acrescente:

```python
def _reserve(db, jid, n_clips, series=None):
    from liveclips.core.models import Candidate
    from liveclips.core.timeutil import utcnow
    ids = []
    for k, score in enumerate(n_clips):
        c = Candidate(platform="youtube", source="ondemand", clip_id=f"ondemand:{jid}:{k}",
                      clip_url="u", channel="c", created_at=utcnow(), duration=20, title="t",
                      rank=1000.0, state=State.RESERVE, job_id=jid, start_s=k * 100.0,
                      end_s=k * 100.0 + 20, ai_score=score,
                      series_id=series if k in (0, 1) and series else None)
        ids.append(db.insert_candidate(c))
    return ids


async def test_check_evaluating_sends_only_the_best_and_keeps_a_reserve(db, tmp_path):
    r, notes, _ = make(db, tmp_path)
    jid = r.enqueue("u", "", None, None)
    db.update_job(jid, state="evaluating")
    _reserve(db, jid, [7.1, 9.3, 8.0, 7.5, 8.8, 7.3, 8.5])
    await r.check_evaluating()
    by_state = {}
    for c in db.job_candidates(jid):
        by_state.setdefault(c.state, []).append(c.ai_score)
    assert sorted(by_state[State.AWAITING_APPROVAL]) == [7.5, 8.0, 8.5, 8.8, 9.3]
    assert sorted(by_state[State.RESERVE]) == [7.1, 7.3]
    assert db.get_job(jid)["state"] == "done"
    text = notes.finished[-1][2]
    assert "5 corte(s)" in text and "2 na reserva" in text


async def test_series_counts_as_one_clip_in_the_ranking(db, tmp_path):
    r, _, _ = make(db, tmp_path)
    jid = r.enqueue("u", "", None, None)
    _reserve(db, jid, [9.0, 9.0, 8.0], series="s1")
    assert r.promote(jid, 1) == 1
    states = sorted((c.series_id or "", c.state.value) for c in db.job_candidates(jid))
    assert states == [("", "reserve"), ("s1", "awaiting_approval"), ("s1", "awaiting_approval")]


async def test_release_reserve_sends_the_next_best(db, tmp_path):
    r, _, _ = make(db, tmp_path)
    jid = r.enqueue("u", "", None, None)
    _reserve(db, jid, [7.0, 8.0])
    RuntimeSettings(db, r.cfg).set_top_n(1)
    assert "1 corte(s) da reserva" in r.release_reserve(jid)
    assert [c.ai_score for c in db.job_candidates(jid)
            if c.state is State.AWAITING_APPROVAL] == [8.0]
    r.release_reserve(jid)
    assert "vazia" in r.release_reserve(jid)
```

Acrescente `from liveclips.control.runtime import RuntimeSettings` no topo do `test_jobs.py`.

No teste de banco (procure o arquivo que testa `protected_media_ids`; se não existir, crie `tests/core/test_db_reserve.py`), acrescente:

```python
from datetime import timedelta

from factories import make_candidate
from liveclips.core.models import State
from liveclips.core.timeutil import utcnow


def test_reserve_media_is_protected_and_old_reserve_expires(db):
    c = make_candidate(clip_id="ondemand:1:1", state=State.RESERVE, job_id=1)
    cid = db.insert_candidate(c)
    assert cid in db.protected_media_ids()
    assert db.expire_reserve(utcnow() - timedelta(days=7)) == 0  # ainda recente
    assert db.expire_reserve(utcnow() + timedelta(seconds=1)) == 1
    got = db.get(cid)
    assert got.state is State.DISCARDED and got.reason == "reserva expirada"
```

- [ ] **Passo 2: rodar e ver falhar.**

Rode: `.venv/Scripts/python.exe -m pytest tests/control/test_runtime.py tests/processing/test_pipeline.py tests/ondemand/test_jobs.py tests/core -q`
O esperado é FAIL.

- [ ] **Passo 3: implementar.**

1. **`models.py`:** depois de `DISCARDED`, acrescente `RESERVE = "reserve"  # IA aprovou, mas ficou fora dos N melhores do job (reserva)`.
2. **`config.py`:** acrescente `ai_top_n: int` ao lado de `ai_daily_budget` e `ai_top_n=i("AI_TOP_N", 5),` no `load_settings`. Acrescente também `AI_TOP_N=5` no `.env.example`, perto do `AI_MIN_SCORE`.
3. **`runtime.py`:**

```python
    # quantos clipes de cada live vão para a aprovação (o resto fica na reserva)
    def top_n(self) -> int:
        return int(float(self.db.kv_get("top_n", str(self.cfg.ai_top_n))))

    def set_top_n(self, value: int) -> None:
        if not 1 <= int(value) <= 20:
            raise ValueError("o número de clipes por live precisa estar entre 1 e 20")
        self.db.kv_set("top_n", str(int(value)))
```

4. **`db.py`, no `protected_media_ids`:** troque `WHERE state IN (?,?) OR` por `WHERE state IN (?,?,?) OR` e acrescente `State.RESERVE.value` logo depois de `State.APPROVED.value` na tupla. Acrescente também:

```python
    def expire_reserve(self, before: datetime) -> int:
        """Reserva parada há muito tempo vira descarte (libera o vídeo para a limpeza)."""
        cur = self.conn.execute(
            "UPDATE candidates SET state=?, reason=? WHERE state=? AND updated_at<?",
            (State.DISCARDED.value, "reserva expirada", State.RESERVE.value, before.isoformat()))
        self.conn.commit()
        return cur.rowcount
```

5. **`pipeline.py`:**
   - No `process`, troque o `else:` final da decisão por:

     ```python
             else:  # sob demanda: o job manda só os N melhores; o resto fica na reserva
                 state = State.RESERVE if c.job_id is not None else State.AWAITING_APPROVAL
                 reason = verdict.reason
     ```

   - No `_settle_orphans`, troque `(State.REJECTED_AI, State.AWAITING_APPROVAL)` por `(State.REJECTED_AI, State.AWAITING_APPROVAL, State.RESERVE)`.
   - No log do fim, troque `if state is State.AWAITING_APPROVAL:` por `if state in (State.AWAITING_APPROVAL, State.RESERVE):`.
6. **`jobs.py`:**
   - Importe `from ..control.runtime import RuntimeSettings`.
   - Acrescente `RESERVE_DAYS = 7` perto das constantes.
   - Crie os métodos:

     ```python
         def promote(self, job_id: int, n: int) -> int:
             """Manda para a aprovação os n melhores da reserva do job (série = um clipe)."""
             units: dict = {}
             for c in self.db.job_candidates(job_id):
                 if c.state is State.RESERVE:
                     units.setdefault(c.series_id or c.id, []).append(c)
             best = sorted(units.values(), key=lambda g: max(x.ai_score or 0 for x in g),
                           reverse=True)[:max(0, n)]
             for group in best:
                 for c in group:
                     c.state = State.AWAITING_APPROVAL
                     self.db.update(c)
             return len(best)

         def _reserve_units(self, job_id: int) -> int:
             return len({c.series_id or c.id for c in self.db.job_candidates(job_id)
                         if c.state is State.RESERVE})

         def release_reserve(self, job_id: int) -> str:
             n = self.promote(job_id, RuntimeSettings(self.db, self.cfg).top_n())
             if n == 0:
                 return "📦 A reserva deste job está vazia."
             left = self._reserve_units(job_id)
             return (f"📦 {n} corte(s) da reserva enviados para o #aprovação"
                     + (f" ({left} ainda na reserva)." if left else "."))
     ```

   - No `check_evaluating`, logo depois do `continue` dos candidatos ainda em avaliação, acrescente:

     ```python
                 self.promote(job["id"], RuntimeSettings(self.db, self.cfg).top_n())
                 cands = self.db.job_candidates(job["id"])
                 reserve = self._reserve_units(job["id"])
     ```

     Troque a montagem do `text = (f"{n_sent} corte(s){detail} enviado(s) para o #aprovação, " f"{len(rejected)} descartado(s) pela IA")` por:

     ```python
                 text = f"{n_sent} corte(s){detail} enviado(s) para o #aprovação"
                 if reserve:
                     text += f", {reserve} na reserva (botão 📦 Ver reserva)"
                 text += f", {len(rejected)} descartado(s) pela IA"
     ```

     `DONE_STATES` não muda: a reserva **não** conta como enviada.
   - No `run`, logo depois de `self.requeue_waiting()`, acrescente `self.db.expire_reserve(self.now_fn() - timedelta(days=RESERVE_DAYS))`.

- [ ] **Passo 4: rodar a suíte inteira.**

Rode: `.venv/Scripts/python.exe -m pytest -q`
O esperado é tudo passando. O `test_check_evaluating_closes_job_with_summary`, que já existe, põe o candidato direto em `AWAITING_APPROVAL` e deve continuar passando.

- [ ] **Passo 5: commit.**

```bash
git add -A src/liveclips tests .env.example
git commit -m "feat: só os N melhores de cada live vão para a aprovação; o resto fica na reserva" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Tarefa 6: painel com "clipes por live" e botão "Ver reserva" (D8, interface)

**Arquivos:**
- Alterar: `src/liveclips/control/panel.py`, `src/liveclips/control/discord_bot.py`
- Testes: `tests/control/test_panel.py`, `tests/control/test_panel_view.py`

**Interfaces:**
- Consome: `RuntimeSettings.top_n/set_top_n` e `OnDemandRunner.release_reserve` (Tarefa 5).
- Produz:
  - `PanelState.top_n: int` (um campo novo, sempre passado).
  - `panel.TOP_OPTIONS = (3, 5, 8, 10)` e a ação `"topn"`.
  - `discord_bot.RESERVE_JOB_PREFIX = "job:reserve:"` e `discord_bot.finished_view(job_id: int, reserve: int) -> discord.ui.View`.

- [ ] **Passo 1: escrever os testes.**

Em `tests/control/test_panel.py`:

```python
async def test_top_n_is_shown_and_changed(db):
    panel, rt = make(db)
    assert panel.state().top_n == 5 and "5 por live" in panel.state().text
    assert "8" in await panel.handle("topn", ["8"])
    assert rt.top_n() == 8
    assert "inválid" in (await panel.handle("topn", ["0"])).lower()
```

Em `tests/control/test_panel_view.py`:
- Inclua `top_n=5` no `base` de `state()`.
- Troque a verificação de ids por `assert ids == ["panel:pause", "panel:score", "panel:topn"]`.
- Acrescente:

```python
def test_topn_select_marks_current_value():
    view = build_panel_view(state(top_n=8))
    topn = next(c for c in view.children if c.custom_id == "panel:topn")
    assert next(o for o in topn.options if o.default).value == "8"


def test_finished_view_offers_the_reserve_only_when_there_is_one():
    from liveclips.control.discord_bot import RESERVE_JOB_PREFIX, finished_view
    ids = [c.custom_id for c in finished_view(12, reserve=3).children]
    assert f"{RESERVE_JOB_PREFIX}12" in ids and "job:dismiss" in ids
    assert [c.custom_id for c in finished_view(12, reserve=0).children] == ["job:dismiss"]
```

- [ ] **Passo 2: rodar e ver falhar.**

Rode: `.venv/Scripts/python.exe -m pytest tests/control -q`
O esperado é FAIL.

- [ ] **Passo 3: implementar.**

1. **`panel.py`:**
   - Acrescente `TOP_OPTIONS = (3, 5, 8, 10)` e o campo `top_n: int` no `PanelState`, depois de `min_score`.
   - No `state()`, mude a linha do texto para `f"plataformas: {...} · nota mínima {rt.min_score():g} · até {rt.top_n()} por live"` e passe `top_n=rt.top_n()`.
   - No `handle`, acrescente:

     ```python
                 if action == "topn":
                     rt.set_top_n(int(values[0]))
                     return f"🏆 Clipes por live: {rt.top_n()}"
     ```

2. **`discord_bot.py`:**
   - Importe `TOP_OPTIONS` de `.panel`.
   - No `build_panel_view`, acrescente:

     ```python
         view.add_item(discord.ui.Select(
             custom_id="panel:topn", row=2,
             options=[discord.SelectOption(label=f"até {v} clipes por live", value=str(v),
                                           default=v == s.top_n) for v in TOP_OPTIONS]))
     ```

   - Perto de `CANCEL_JOB_PREFIX`, acrescente:

     ```python
     RESERVE_JOB_PREFIX = "job:reserve:"


     def finished_view(job_id: int, reserve: int) -> discord.ui.View:
         view = discord.ui.View(timeout=None)
         if reserve:
             view.add_item(discord.ui.Button(label=f"📦 Ver reserva ({reserve})",
                                             style=discord.ButtonStyle.primary,
                                             custom_id=f"{RESERVE_JOB_PREFIX}{job_id}"))
         view.add_item(discord.ui.Button(label="Entendi (apagar thread)",
                                         style=discord.ButtonStyle.secondary,
                                         custom_id=DISMISS_THREAD_ID))
         return view
     ```

   - No `DiscordJobNotifier.finished`, troque a montagem do `view` (as linhas `view = discord.ui.View(...)` e `view.add_item(...)`) por:

     ```python
                 reserve = len({c.series_id or c.id for c in self.bot.db.job_candidates(job["id"])
                                if c.state is State.RESERVE})
                 view = finished_view(job["id"], reserve)
     ```

     Confira que `DiscordBot` tem `self.db`, que é usado em `on_interaction`.
   - No `on_interaction`, logo depois do bloco de `CANCEL_JOB_PREFIX`, acrescente:

     ```python
             if custom_id.startswith(RESERVE_JOB_PREFIX):
                 await interaction.response.defer(ephemeral=True)
                 try:
                     msg = (self.ondemand.release_reserve(
                         int(custom_id.removeprefix(RESERVE_JOB_PREFIX)))
                         if self.ondemand is not None else "Sob demanda indisponível.")
                 except Exception as e:
                     log.exception("liberar reserva falhou")
                     msg = f"Erro: {e}"
                 await interaction.followup.send(msg[:2000], ephemeral=True)
                 return
     ```

- [ ] **Passo 4: rodar a suíte inteira.**

Rode: `.venv/Scripts/python.exe -m pytest -q`
O esperado é tudo passando.

- [ ] **Passo 5: commit.**

```bash
git add src/liveclips/control tests/control
git commit -m "feat: painel escolhe quantos clipes por live e o fim do job ganha o botão Ver reserva" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Tarefa 7: critérios de nota, hashtags e quem falou (D12, D13, D14)

**Arquivos:**
- Alterar: `src/liveclips/ai/prompt.py`, `src/liveclips/ai/verdict.py`, `src/liveclips/publishing/caption.py`
- Testes: `tests/ai/test_prompt.py`, `tests/ai/test_verdict.py`, `tests/publishing/test_caption.py` (ou o arquivo que já testa `build_caption`; procure com `grep -rn build_caption tests`)

**Interfaces:**
- Produz: `verdict.PLATFORM_TAGS: frozenset[str]`. A assinatura de `build_caption` não muda.

- [ ] **Passo 1: escrever os testes.**

Em `tests/ai/test_prompt.py`:

```python
def test_general_prompt_never_names_a_streamer():
    for name in ("El Gato", "Grok", "Claude", "craude", "rato", "Xerex", "Sherex", "8 mil prints"):
        assert name not in SYSTEM_PROMPT


def test_score_criteria_and_ruler_are_explicit():
    p = SYSTEM_PROMPT
    assert "Sobe a nota" in p and "Desce a nota" in p
    assert "consequência" in p and "detalhe concreto" in p
    assert "45 s sem acontecer nada novo" in p
    assert "frase solta" in p
    assert "Régua" in p


def test_hashtags_and_speaker_rules():
    p = SYSTEM_PROMPT
    assert "NÃO use hashtag de plataforma" in p
    assert "não invente quem disse o quê" in p.lower()


def test_screen_relevant_example_is_generic():
    assert "conversa com a IA)" not in SYSTEM_PROMPT
    assert "quando é o assunto do clipe" in SYSTEM_PROMPT
```

Em `tests/ai/test_verdict.py`:

```python
def test_platform_hashtags_are_dropped():
    from liveclips.ai.verdict import parse_verdict
    raw = ('{"score": 8, "safe": true, "reason": "r", "title": "t", "caption": "c", '
           '"hashtags": ["#twitch", "TwitchBR", "#YouTube", "#Minecraft", "#humor"], '
           '"facecam": null, "series_recap": null, "subject": null, "layout": "game", '
           '"screen_relevant": null}')
    assert parse_verdict(raw).hashtags == ["#Minecraft", "#humor"]
```

No teste de legenda:

```python
def test_caption_drops_the_channel_hashtag():
    from liveclips.ai.verdict import Verdict
    from liveclips.publishing.caption import build_caption
    v = Verdict(score=8, safe=True, reason="r", title="T", caption="c",
                hashtags=["#CanalX", "#Minecraft"])
    text = build_caption(v, "youtube", "@CanalX")
    assert "#CanalX" not in text and "#Minecraft" in text
```

- [ ] **Passo 2: rodar e ver falhar.**

Rode: `.venv/Scripts/python.exe -m pytest tests/ai tests/publishing -q`
O esperado é FAIL.

- [ ] **Passo 3: implementar o prompt.**

Em `prompt.py`, no `SYSTEM_PROMPT`:

1. Troque o bloco que vai de `Exemplos reais de clipes que a comunidade adora:` até a linha `- 0-4: chato: ...` (inclusive) por:

```
Sobe a nota:
- algo acontece DE VERDADE com o streamer e tem consequência para ele (perde algo, é exposto, o plano dá errado);
- um detalhe concreto que dá vontade de repetir (um número, um nome, uma frase marcante);
- a reação dele é forte e visível ou audível;
- o clipe se entende sem ter visto a live.
Desce a nota (são tetos: valem mesmo que o resto seja bom):
- falta o gatilho (o clipe começa depois do que provocou a reação) ou falta o desfecho: no máximo 5;
- é só uma frase solta (da IA, do chat ou de uma doação) sem reação do streamer: no máximo 5;
- passa de 45 s sem acontecer nada novo: no máximo 6;
- depende de um contexto que o clipe não mostra: no máximo 4.
Régua:
- 9-10: viraliza. Gatilho e reação do streamer claros e fortes, entendidos em segundos, com consequência e desfecho. Ex.: o streamer aposta que vai ganhar, perde na última jogada e explode enquanto o chat zoa.
- 7-8: muito bom. Acontecimento claro e engraçado, a reação aparece, ritmo rápido. Ex.: uma doação zoa o streamer e ele responde indignado.
- 5-6: ok, mas fraco: a graça é pequena, demora a chegar ou falta desfecho/reação. Ex.: o streamer comenta algo curioso e ri um pouco.
- 0-4: chato: conversa morna, nada acontece, leitura de chat sem reação, menu, loading.
```

2. Apague a linha `- Sem desfecho (o clipe corta antes do momento acontecer): no máximo 5.`, porque ela já está em "Desce a nota".
3. Troque a linha de `hashtags:` por:

```
hashtags: 3 a 6 sobre o ASSUNTO do clipe (jogo, categoria, tema). NÃO use hashtag de plataforma (#twitch, #youtube, #kick, #tiktok), nem o nome ou @ do canal, nem uma categoria que não é a do clipe (#JustChatting só se for Just Chatting), nem marca ou produto que não aparece no clipe.
Quem fala: não invente quem disse o quê no título e na legenda. Use um nome só se ele aparece no vídeo, na fala ou no contexto do canal; na dúvida escreva "a IA", "o chat", "o convidado" ou "um doador".
```

4. Na linha de `screen_relevant:`, troque `texto de doação/live pix, conversa com a IA)` por `texto de doação/live pix; texto, janela ou conversa na tela quando é o assunto do clipe)`.

Os testes que já existem em `test_prompt.py` continuam valendo. Confira em especial "SE DÁ MAL", "piada interna", "setup", "Tempo morto", "Em série", "abertura/contexto de cada parte", "live pix", "Gen Z", "O CHAT NÃO PERDOOU" e "A REAÇÃO DO". Não apague essas partes.

- [ ] **Passo 4: implementar o filtro das hashtags.**

Em `verdict.py`, acrescente:

```python
PLATFORM_TAGS = frozenset({"#twitch", "#twitchbr", "#youtube", "#youtubebr", "#kick",
                           "#kickbr", "#tiktok", "#tiktokbr"})
```

No `parse_verdict`, troque a linha do `v.hashtags = ...` por:

```python
    tags = [h if h.startswith("#") else f"#{h}" for h in tags]
    v.hashtags = [h for h in tags if h.lower() not in PLATFORM_TAGS][:8]
```

Em `caption.py`, no `build_caption`, troque `tags = " ".join(verdict.hashtags)` por:

```python
    own = "#" + channel.lstrip("@").replace(" ", "").lower()
    tags = " ".join(h for h in verdict.hashtags if h.lower() != own)
```

- [ ] **Passo 5: rodar a suíte inteira.**

Rode: `.venv/Scripts/python.exe -m pytest -q`
O esperado é tudo passando.

- [ ] **Passo 6: commit.**

```bash
git add src/liveclips/ai src/liveclips/publishing tests/ai tests/publishing
git commit -m "feat: avaliador com critérios e régua genéricos, hashtags sem plataforma/canal e sem inventar quem falou" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Tarefa 8: detector de rosto YuNet (D6)

**Arquivos:**
- Criar: `src/liveclips/processing/models/face_detection_yunet_2023mar.onnx` (baixado)
- Alterar: `src/liveclips/processing/faces.py`, `pyproject.toml`
- Testes: `tests/processing/test_faces.py`

**Interfaces:**
- Produz: `faces.YUNET_MODEL: Path`. `face_boxes` mantém a assinatura e o formato de saída. Ela usa o YuNet quando o modelo existe e o Haar quando não existe.

- [ ] **Passo 1: pedir autorização e baixar o modelo.**

Pergunte ao usuário se pode baixar `face_detection_yunet_2023mar.onnx` (cerca de 230 KB). O arquivo é do repositório oficial do OpenCV, `https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx`, com licença MIT. Só depois do "sim", rode:

```bash
mkdir -p src/liveclips/processing/models
curl -L -o src/liveclips/processing/models/face_detection_yunet_2023mar.onnx https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx
```

Confira que o tamanho fica entre 200 e 260 KB. Se o usuário negar, pare a tarefa e marque-a como BLOCKED.

- [ ] **Passo 2: escrever os testes.**

Acrescente em `tests/processing/test_faces.py`:

```python
def test_yunet_model_ships_with_the_package():
    assert faces.YUNET_MODEL.exists() and faces.YUNET_MODEL.stat().st_size > 100_000


def test_yunet_finds_no_face_in_a_blank_video(tmp_path):
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    path = tmp_path / "blank.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (320, 240))
    for _ in range(20):
        out.write(np.zeros((240, 320, 3), np.uint8))
    out.release()
    assert faces.face_boxes(path, samples=3) == [[], [], []]


def test_falls_back_to_haar_without_the_model(monkeypatch, tmp_path):
    pytest.importorskip("cv2")
    monkeypatch.setattr(faces, "YUNET_MODEL", tmp_path / "nao_existe.onnx")
    assert faces._detector_kind() == "haar"
```

- [ ] **Passo 3: rodar e ver falhar.**

Rode: `.venv/Scripts/python.exe -m pytest tests/processing/test_faces.py -q`
O esperado é FAIL.

- [ ] **Passo 4: implementar.**

Em `faces.py`, acrescente `YUNET_MODEL = Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"` e `YUNET_SCORE = 0.7`. Depois troque o corpo de `face_boxes` por:

```python
def _detector_kind() -> str:
    return "yunet" if YUNET_MODEL.exists() else "haar"


def face_boxes(video: Path, samples: int = SAMPLES) -> list[list[Box]]:
    """Rostos de cada quadro amostrado (lista vazia = nenhum rosto naquele quadro).
    YuNet (pega perfil, fone e rosto pequeno); sem o modelo, o Haar antigo."""
    import cv2

    cap = cv2.VideoCapture(str(video))
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if _detector_kind() == "yunet":
            det = cv2.FaceDetectorYN.create(str(YUNET_MODEL), "", (320, 320), YUNET_SCORE)
        else:
            det = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            if det.empty():
                raise RuntimeError("cascade de rosto não carregou")
        out: list[list[Box]] = []
        for k in range(samples):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (k + 0.5) / samples))
            ok, frame = cap.read()
            if not ok:
                out.append([])
                continue
            if _detector_kind() == "yunet":
                h, w = frame.shape[:2]
                det.setInputSize((w, h))
                _, found = det.detect(frame)
                found = [] if found is None else [f[:4] for f in found]
            else:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                found = det.detectMultiScale(gray, 1.1, 5, minSize=(60, 60))
            out.append([tuple(int(v) for v in f) for f in found])
        return out
    finally:
        cap.release()
```

Em `pyproject.toml`, acrescente:

```toml
[tool.setuptools.package-data]
liveclips = ["processing/models/*.onnx"]
```

- [ ] **Passo 5: testar com o clipe real #2479 (se o arquivo existir).**

Rode (com `PYTHONIOENCODING=utf-8`):

```bash
.venv/Scripts/python.exe -c "import asyncio; from pathlib import Path; from liveclips.processing import faces; from liveclips.processing.layout import Rect; v=Path('data/media/2479/raw.mp4'); print('camera', asyncio.run(faces.face_in_crop(v, Rect(0,0,464,320)))); print('errado', asyncio.run(faces.face_in_crop(v, Rect(1400,700,500,380))))"
```

O esperado é `camera True`. Anote no relatório o resultado do `errado`, que com o Haar dava `True`. Se continuar `True`, só registre: mudar a regra de `MIN_SHARE` está fora desta tarefa. Se `data/media/2479/raw.mp4` não existir, registre isso e siga.

- [ ] **Passo 6: rodar a suíte inteira.**

Rode: `.venv/Scripts/python.exe -m pytest -q`
O esperado é tudo passando.

- [ ] **Passo 7: commit.**

```bash
git add src/liveclips/processing/faces.py src/liveclips/processing/models pyproject.toml tests/processing/test_faces.py
git commit -m "feat: checagem de rosto com YuNet (perfil, fone, rosto pequeno), Haar como plano B" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Tarefa 9: validar com a live do Sherex (critérios da spec)

Esta tarefa precisa do usuário, que reconstrói o container e manda o link no Discord. Não é feita por subagente.

- [ ] **Passo 1:** pedir ao usuário para reconstruir o container com `docker compose up -d --build app`. Depois, conferir que o código novo está lá:

```bash
docker compose exec app python -c "from liveclips.ondemand import edit, snap; print(snap.MAX_LEN, edit.PAD_BEFORE)"
```

O esperado é `60.0 30.0`.

- [ ] **Passo 2:** pedir ao usuário para mandar de novo `https://www.youtube.com/watch?v=qUZfE7NGjjI` no `#gerar-clipes`, o que cria um job novo.

- [ ] **Passo 3:** quando o job terminar, ler o banco em modo só leitura (`file:data/liveclips.db?mode=ro`, com `PYTHONIOENCODING=utf-8`). Para cada candidato do job novo, listar o estado, a nota, `start_s` e `end_s`, a duração e o começo e o fim da transcrição. Conferir nos logs (`docker compose logs app`) quantas vezes o editor falhou ("editor não ajustou").

- [ ] **Passo 4:** conferir os critérios da spec e relatar cada um ao usuário:
  - O clipe do Sherex começa na IA contando dos 28 GB, e não em "O app que tira print e grava tela".
  - O clipe do "streamer merda" (por volta de 11 732 s) inclui a fala da IA.
  - O Sherex e o "5963 prints só do rato" estão entre os 5 enviados.
  - Nenhum clipe termina no meio de uma frase nem tem mais de uns 5 s parados no fim.
  - Nenhum clipe passa de 60 s.

- [ ] **Passo 5:** registrar o resultado no fim da spec, numa seção "Resultado da validação", e fazer o commit.
