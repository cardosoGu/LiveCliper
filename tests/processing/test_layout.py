import pytest

from liveclips.ai.verdict import FaceCam
from liveclips.processing.layout import (CAM_H, FRAME_H, FRAME_Y, GAME_H, Rect, cam_crop, cam_rect,
                                         effective_layout, framed_layout, game_crop,
                                         split_layout)


def overlaps(r: Rect, fc: FaceCam, w: int, h: int) -> bool:
    fx, fy, fw, fh = fc.x * w, fc.y * h, fc.w * w, fc.h * h
    return r.x < fx + fw and fx < r.x + r.w and r.y < fy + fh and fy < r.y + r.h


def inside(r: Rect, w: int, h: int) -> bool:
    return r.x >= 0 and r.y >= 0 and r.x + r.w <= w and r.y + r.h <= h


def test_cam_crop_fills_top_band_without_distortion():
    fc = FaceCam(x=0.0, y=0.7, w=0.25, h=0.3)  # 480x324 no canto inferior esquerdo
    r = cam_crop(fc, 1920, 1080)
    assert abs(r.w / r.h - 1080 / CAM_H) < 0.02
    assert inside(r, 1920, 1080) and r.w % 2 == 0 and r.h % 2 == 0
    assert r.h == 324 and r.y == 756  # usa a altura toda, corta as laterais
    assert r.x + r.w / 2 == 240       # centrado na webcam


def test_game_crop_avoids_facecam_and_stays_central():
    fc = FaceCam(x=0.0, y=0.7, w=0.25, h=0.3)
    r = game_crop(1920, 1080, fc, GAME_H)
    assert abs(r.w / r.h - 1080 / GAME_H) < 0.02
    assert inside(r, 1920, 1080) and not overlaps(r, fc, 1920, 1080)
    assert r.h == 1080 and r.x == 480  # empurrado só o necessário para a direita


def test_game_crop_with_wide_bottom_overlay_zooms_above_it():
    fc = FaceCam(x=0.0, y=0.75, w=1.0, h=0.25)
    r = game_crop(1920, 1080, fc, GAME_H)
    assert not overlaps(r, fc, 1920, 1080) and r.y + r.h <= 810
    assert abs(r.x + r.w / 2 - 960) <= 1


def test_game_crop_ignores_facecam_when_the_free_area_is_tiny():
    fc = FaceCam(x=0.2, y=0.2, w=0.6, h=0.6)  # 36% bem no meio
    center = game_crop(1920, 1080, None, GAME_H)
    assert game_crop(1920, 1080, fc, GAME_H) == center


def test_layout_without_facecam_is_full_screen_center_zoom():
    lay = split_layout(1920, 1080, None)
    assert lay.cam is None
    assert lay.game.h == 1080 and abs(lay.game.w / lay.game.h - 1080 / 1920) < 0.01
    assert abs(lay.game.x + lay.game.w / 2 - 960) <= 1  # zoom no centro
    assert lay.title_y == 340  # faixa no alto, abaixo da barra dos apps


def test_layout_with_facecam_puts_caption_on_the_seam():
    lay = split_layout(1920, 1080, FaceCam(x=0.78, y=0.0, w=0.22, h=0.28))
    assert lay.cam is not None and lay.caption_y == CAM_H
    assert lay.title_y > CAM_H  # a faixa fica no alto do jogo, sem tampar o rosto
    assert lay.card_y < 1520 and lay.credit_y < 1520  # fora da área que a descrição cobre


def test_framed_layout_shows_a_wide_center_crop_inside_the_safe_area():
    lay = framed_layout(1920, 1080, None)
    assert (lay.src.w, lay.src.h) == (1296, 1080) and lay.src.x == 312
    assert (lay.w, lay.h, lay.x, lay.y) == (1080, FRAME_H, 0, FRAME_Y)
    assert lay.y + lay.h < lay.caption_y < lay.card_y < 1520
    assert lay.credit_y < lay.y + lay.h  # crédito dentro do vídeo


def test_framed_layout_keeps_the_whole_portrait_video():
    lay = framed_layout(1080, 1920, None)
    assert (lay.src.w, lay.src.h) == (1080, 1920)  # nada de cabeça cortada
    assert lay.h == FRAME_H and lay.w < 1080 and lay.x == (1080 - lay.w) // 2


def test_framed_layout_of_a_webcam_fits_the_same_slot():
    cam = cam_rect(1920, 1080, FaceCam(x=0.0, y=0.05, w=0.3, h=0.4))
    lay = framed_layout(1920, 1080, cam)
    assert lay.src == cam and lay.w <= 1080 and lay.h <= FRAME_H
    assert lay.y >= FRAME_Y and lay.y + lay.h <= FRAME_Y + FRAME_H


@pytest.mark.parametrize("layout,has_cam,screen,expected", [
    ("podcast", True, True, "game"),       # reação a vídeo/live pix: a tela vale
    ("game", True, False, "cam_only"),     # tela sem importância: só a webcam
    ("podcast", True, False, "framed"),    # só câmera: a "webcam" marcada é inventada
    ("podcast", False, False, "framed"),
    ("game", False, False, "framed"),      # tela sem importância, sem webcam
    ("game", False, True, "game"),
    ("podcast", True, None, "framed"),     # veredito antigo: vale o layout
    ("game", True, None, "game"),
])
def test_effective_layout_decision_table(layout, has_cam, screen, expected):
    fc = FaceCam(x=0.0, y=0.05, w=0.3, h=0.4) if has_cam else None
    assert effective_layout(layout, fc, screen) == expected


def test_cam_rect_adds_padding_and_stays_inside_the_frame():
    r = cam_rect(1920, 1080, FaceCam(x=0.0, y=0.05, w=0.3, h=0.4))  # 576 px de largura
    assert r is not None and inside(r, 1920, 1080)
    assert r.w >= 576 and r.x == 0 and r.w % 2 == 0 and r.h % 2 == 0


def test_cam_rect_gives_up_on_tiny_webcams():
    assert cam_rect(1920, 1080, FaceCam(x=0.0, y=0.0, w=0.1, h=0.1)) is None  # 192 px
