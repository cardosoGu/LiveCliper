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
