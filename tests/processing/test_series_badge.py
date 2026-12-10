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
