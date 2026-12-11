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


async def test_audio_bad_json_is_bad_answer_not_unavailable(tmp_path):
    from liveclips.ai.evaluator import AIBadAnswer

    async def garbage(cfg, path, prompt, model_cls):
        return "isso não é json"

    cfg = load_settings({"GEMINI_API_KEY": "k"})
    with pytest.raises(AIBadAnswer):
        await ask_audio_json(cfg, Path("a.mp3"), "p", Out, gemini=garbage)

    async def empty(cfg, path, prompt, model_cls):
        return None  # resp.text vazio

    with pytest.raises(AIBadAnswer):
        await ask_audio_json(cfg, Path("a.mp3"), "p", Out, gemini=empty)
