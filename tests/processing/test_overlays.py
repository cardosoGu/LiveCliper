from liveclips.processing.overlays import (banner_ass, follow_ass, follow_times, torn_path,
                                         wrap_title)


def _dialogues(ass: str) -> list[str]:
    return [ln for ln in ass.splitlines() if ln.startswith("Dialogue")]


def test_wrap_title_drops_emoji_and_limits_lines():
    assert wrap_title("Ele vai conseguir sair dessa? 😱") == ["Ele vai conseguir", "sair dessa?"]
    assert len(wrap_title("uma frase muito comprida " * 5)) == 3


def test_banner_is_a_torn_red_strip_with_white_title():
    ass = banner_ass("o peixe escapou kkkk", 311, 20.0)
    strip, *lines = _dialogues(ass)
    assert "&H1C1CD8&" in strip and r"\p1" in strip and r"\pos(540,311)" in strip
    assert [ln.split("}")[-1] for ln in lines] == ["O PEIXE ESCAPOU", "KKKK"]
    assert all("0:00:20.00" in ln for ln in _dialogues(ass))
    assert "Montserrat Black" in ass


def test_banner_edges_are_torn_and_always_the_same():
    assert torn_path(890, 170) == torn_path(890, 170)
    ys = {int(v) for v in torn_path(890, 170).replace("m ", "").replace("l ", "").split()[1::2]}
    assert len(ys) > 10  # borda irregular, não um retângulo


def test_banner_fades_only_when_it_leaves_before_the_end():
    assert r"\fad(120,400)" in banner_ass("oi", 340, 5.4)
    assert r"\fad(120,0)" in banner_ass("oi", 311, 30.0, fade_out=False)


def test_banner_with_nothing_to_write():
    assert banner_ass("🔥", 311, 5.0) is None


def test_follow_times_after_the_hook_and_before_the_next_part_card():
    assert follow_times(30.0) == (6.0, 9.2)
    start, off = follow_times(8.0)
    assert off <= 8.0 and start >= 1.0
    start, off = follow_times(9.0, next_part=True)
    assert off <= 9.0 - 1.5
    assert follow_times(4.0) is None  # curto demais


def test_follow_card_has_name_and_click():
    ass = follow_ass("fenix.clipes", 1462, 6.0, 9.2, avatar=True)
    assert "fenix.clipes" in ass and "SEGUIR" in ass and "SEGUINDO" in ass
    assert "0:00:06.00" in ass and "0:00:09.20" in ass


def test_follow_card_without_logo_draws_the_initial():
    with_logo = follow_ass("fenix.clipes", 1462, 6.0, 9.2, avatar=True)
    without = follow_ass("fenix.clipes", 1462, 6.0, 9.2, avatar=False)
    assert "}F" in without and "}F\n" not in with_logo
