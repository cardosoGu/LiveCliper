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
