import numpy as np

from liveclips.ondemand.peaks import pick_peaks
from liveclips.ondemand.snap import (MAX_LEN, ends_sentence, extend_past_reaction,
                                     sentences, snap_clip)


def make_words(n_sentences=40, words_per=5, gap=0.1, word_len=0.5):
    """Frases de 5 palavras, a última termina com ponto; cada frase dura ~3 s."""
    words, t = [], 0.0
    for s in range(n_sentences):
        for i in range(words_per):
            w = f"p{s}_{i}" + ("." if i == words_per - 1 else "")
            words.append({"word": w, "start": round(t, 2), "end": round(t + word_len, 2)})
            t += word_len + gap
    return words


def test_pick_peaks_respects_separation():
    s = np.zeros(1000)
    s[100], s[150], s[500] = 1.0, 0.9, 0.8
    assert pick_peaks(s, max_peaks=5, min_separation=90, smooth=1) == [100, 500]


def test_ends_sentence_ignores_ellipsis():
    assert ends_sentence("gente.") and ends_sentence("sério?")
    assert not ends_sentence("então...") and not ends_sentence("mas")


def test_snap_lands_on_sentence_edges_without_cutting_words():
    words = make_words()
    clip = snap_clip(words, peak=40.0, start=31.3, end=55.2)
    assert clip is not None
    s, e = clip
    starts = {w["start"] for w in words}
    ends = {w["end"] for w in words}
    assert s in starts and e in ends  # nunca no meio de uma palavra
    first = next(w for w in words if w["start"] == s)
    prev = words[words.index(first) - 1]
    assert ends_sentence(prev["word"])  # começa logo depois de um ponto
    last = next(w for w in words if w["end"] == e)
    assert ends_sentence(last["word"])
    assert s <= 40.0 - 6 and e >= 40.0 + 3


def test_snap_caps_length_around_the_peak():
    words = make_words(n_sentences=60)
    s, e = snap_clip(words, peak=90.0, start=10.0, end=170.0)
    assert e - s <= MAX_LEN and s <= 84.0 and e >= 93.0


def test_snap_returns_none_when_too_short_or_no_words():
    assert snap_clip([], 10.0, 0.0, 20.0) is None
    assert snap_clip(make_words(n_sentences=3), peak=5.0, start=0.0, end=9.0) is None


def test_reaction_extends_end_until_volume_drops():
    words = [{"word": "olha.", "start": 0.0, "end": 10.0},
             {"word": "depois", "start": 30.0, "end": 30.5}]
    rms = np.full(60, -30.0)
    rms[10:14] = -15.0  # risada de 4 s depois da fala
    assert extend_past_reaction(10.0, words, rms) == 14.0
    assert extend_past_reaction(10.0, words, None) == 10.0


def test_sentences_group_words():
    sents = sentences(make_words(n_sentences=2))
    assert len(sents) == 2 and sents[0][2].endswith(".")


def test_reaction_never_enters_contiguous_next_word():
    words = [{"word": "olha.", "start": 0.0, "end": 10.0},
             {"word": "entao", "start": 10.0, "end": 10.6}]
    rms = np.full(60, -30.0)
    rms[10:20] = -18.0
    assert extend_past_reaction(10.0, words, rms) == 10.0


def test_reaction_does_not_stretch_end_without_laughter():
    words = [{"word": "olha.", "start": 0.0, "end": 10.4},
             {"word": "depois", "start": 30.0, "end": 30.5}]
    rms = np.full(60, -30.0)
    rms[10] = -15.0  # ainda é a fala que acabou de terminar
    assert extend_past_reaction(10.4, words, rms) == 10.4


def test_tight_snap_keeps_the_whole_topic_window_up_to_the_platform_limit():
    """Sem teto de duração: quem decide início e fim é a história escolhida pela IA."""
    words = make_words(n_sentences=60)  # frases de ~3 s
    s, e = snap_clip(words, peak=90.0, start=60.0, end=120.0)
    assert s <= 60.0 + 3.0 and e >= 119.0 and e - s <= MAX_LEN  # ~1 minuto inteiro
    s, e = snap_clip(words, peak=90.0, start=40.0, end=170.0)  # janela absurda: só o limite
    assert e - s <= MAX_LEN and s <= 90.0 - 6.0 and e >= 93.0


def test_tight_snap_keeps_the_trigger_that_comes_long_before_the_peak():
    """O gatilho (a fala que causou a reação) vem antes do pico do chat: não pode ser cortado."""
    words = make_words(n_sentences=60)
    s, e = snap_clip(words, peak=90.0, start=60.0, end=100.0)  # gatilho 30 s antes do pico
    assert s <= 63.0, (s, e)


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


def test_story_mode_keeps_the_wide_window():
    words = make_words(n_sentences=60)
    s, e = snap_clip(words, peak=90.0, start=40.0, end=150.0, tight=False, max_len=116.0)
    assert e - s > 65.0


def _assert_sentence_aligned(words, s, e):
    assert s in {w["start"] for w in words} and e in {w["end"] for w in words}
    assert ends_sentence(next(w for w in words if w["end"] == e)["word"])


def test_tight_never_drops_short_windows_below_the_floor():
    words = make_words(n_sentences=60)
    for peak, start, end in [(40.0, 31.3, 55.2), (48.0, 40.0, 70.0), (110.4, 101.0, 120.0)]:
        clip = snap_clip(words, peak=peak, start=start, end=end)
        assert clip is not None, (peak, start, end)
        s, e = clip
        assert e - s >= 15.0 and s <= peak - 6.0 and e >= peak + 3.0
        _assert_sentence_aligned(words, s, e)


def test_tight_floor_gives_up_when_no_end_reaches_min_len():
    words = make_words(n_sentences=3)  # só ~9 s de fala: nenhum fim chega a 15 s
    assert snap_clip(words, peak=4.0, start=0.0, end=9.0) is None

