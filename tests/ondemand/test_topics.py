import pytest

from liveclips.ai.evaluator import AIUnavailable
from liveclips.ai.text import ask_json
from liveclips.core.config import load_settings
from liveclips.ondemand import topics as topics_mod
from liveclips.ondemand.topics import (TOPICS_PROMPT, TopicCut, TopicsAnswer, build_topics_prompt,
                                       choose_topics, fmt_time, parse_topics)

WORDS = [{"word": "olha.", "start": 100.0, "end": 100.5},
         {"word": "que", "start": 200.0, "end": 200.3},
         {"word": "história.", "start": 200.4, "end": 201.0}]


def test_fmt_time():
    assert fmt_time(75) == "1:15" and fmt_time(3725) == "1:02:05"


def test_prompt_has_windows_per_peak_and_instructions():
    p = build_topics_prompt("Podpah #1", WORDS, [110, 210], "foca no convidado")
    assert "Pico 0" in p and "Pico 1" in p and "foca no convidado" in p
    assert "[1:40] olha." in p and "[3:20] que história." in p


def test_parse_topics_merges_overlaps_and_drops_rejected():
    ans = TopicsAnswer(cortes=[
        TopicCut(pico=0, manter=True, inicio=90, fim=140, motivo="a"),
        TopicCut(pico=1, manter=True, inicio=130, fim=180, motivo="b"),
        TopicCut(pico=2, manter=False, inicio=300, fim=350, motivo="c"),
        TopicCut(pico=9, manter=True, inicio=0, fim=10, motivo="pico inexistente")])
    [t] = parse_topics(ans, [100, 150, 320])
    assert (t.start, t.end, t.peak) == (90, 180, 100)


def test_peak_outside_range_is_clamped():
    [t] = parse_topics(TopicsAnswer(cortes=[TopicCut(pico=0, manter=True, inicio=200,
                                                     fim=260, motivo="x")]), [100])
    assert 206 <= t.peak <= 257


async def test_choose_topics_uses_the_injected_ai():
    async def ask(cfg, prompt, model_cls, db=None):
        assert model_cls is TopicsAnswer
        return TopicsAnswer(cortes=[TopicCut(pico=0, manter=True, inicio=90, fim=140,
                                             motivo="ok")])

    topics = await choose_topics(load_settings({}), "t", WORDS, [110], "", ask=ask)
    assert len(topics) == 1
    assert await choose_topics(load_settings({}), "t", WORDS, [], "", ask=ask) == []


async def test_ask_json_parses_and_raises_when_gemini_fails():
    cfg = load_settings({"GEMINI_API_KEY1": "g"})

    async def good(cfg, prompt, model_cls):
        return '{"cortes": []}'

    assert (await ask_json(cfg, "p", TopicsAnswer, gemini=good)).cortes == []

    async def bad(cfg, prompt, model_cls):
        raise RuntimeError("429")

    with pytest.raises(AIUnavailable):
        await ask_json(cfg, "p", TopicsAnswer, gemini=bad)


async def test_ask_json_bad_json_is_bad_answer_not_unavailable():
    from liveclips.ai.evaluator import AIBadAnswer
    cfg = load_settings({"GEMINI_API_KEY1": "g"})

    async def garbage(cfg, prompt, model_cls):
        return "não é json"

    with pytest.raises(AIBadAnswer):
        await ask_json(cfg, "p", TopicsAnswer, gemini=garbage)

    async def wrong_shape(cfg, prompt, model_cls):
        return '{"cortes": "x"}'

    with pytest.raises(AIBadAnswer):
        await ask_json(cfg, "p", TopicsAnswer, gemini=wrong_shape)


def test_story_flag_is_kept_and_merged():
    ans = TopicsAnswer(cortes=[
        TopicCut(pico=0, manter=True, inicio=90, fim=140, motivo="a"),
        TopicCut(pico=1, manter=True, inicio=130, fim=180, motivo="b", historia=True)])
    [t] = parse_topics(ans, [100, 150])
    assert t.story is True


def test_prompt_asks_for_the_whole_story_without_a_fixed_duration():
    p = build_topics_prompt("x", WORDS, [110], "")
    assert "ASSUNTO COMPLETO" not in p and "historia" in p
    assert "15 a 35 s" not in p and "Alvo:" not in p        # sem duração-alvo
    assert "DEPOIS do gatilho" in p                          # o pico vem depois do que causou a reação
    assert "mais curto" in TOPICS_PROMPT.lower()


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


def test_prompt_without_context_is_identical_to_the_default():
    p = build_topics_prompt("t", WORDS, [110], "x")
    assert p == build_topics_prompt("t", WORDS, [110], "x", context="")
    assert "CONTEXTO DO CANAL" not in p


def test_topics_prompt_includes_channel_context_before_taste():
    p = build_topics_prompt("t", WORDS, [110], "", taste="GOSTO DO ADMIN — x",
                            context="CONTEXTO DO CANAL — El Gato")
    assert p.index("CONTEXTO DO CANAL") < p.index("GOSTO DO ADMIN")


async def test_choose_topics_passes_context_to_the_prompt():
    seen = []

    async def ask(cfg, prompt, schema, db=None):
        seen.append(prompt)
        return TopicsAnswer(cortes=[])

    await choose_topics(load_settings({}), "t", WORDS, [110], "", ask=ask,
                        context="CONTEXTO DO CANAL — El Gato")
    assert "CONTEXTO DO CANAL — El Gato" in seen[0]
