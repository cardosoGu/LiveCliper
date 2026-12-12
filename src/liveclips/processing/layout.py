"""Cálculo dos recortes do vertical 9:16 (sem FFmpeg, fácil de testar).

Com tela: webcam ampliada em cima (1080x768, 40%) e jogo embaixo (1080x1152, 60%), recortado no
centro e sem a webcam; sem webcam, jogo em tela cheia com zoom no centro.
Sem tela (ou tela sem importância): o vídeo, largo, entre bordas desfocadas ("enquadrado").
As posições evitam o topo (y < 220) e a base (y > 1520), que os apps cobrem com botões e descrição.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..ai.verdict import FaceCam

CANVAS_W, CANVAS_H = 1080, 1920
CAM_H = 768                  # 40% de cima
GAME_H = CANVAS_H - CAM_H    # 60% de baixo
SEAM_Y = CAM_H               # emenda: onde a legenda fica
FULL_CAPTION_Y = 1280        # legenda sem webcam (terço de baixo, longe do título)
MIN_GAME_FRACTION = 0.5      # recorte do jogo menor que isso (de altura) → ignora a webcam

# Posições (centro vertical) nos clipes com tela
SPLIT_TITLE_Y = 990          # com webcam: no alto do jogo, abaixo da legenda e sem tampar o rosto
FULL_TITLE_Y = 340
GAME_CARD_Y = 1430           # cartão de seguir
GAME_CREDIT_Y = 1505         # topo do texto do crédito

# Enquadrado: espaço do vídeo e o que vai em volta
FRAME_Y, FRAME_H = 390, 900
FRAME_TITLE_Y = 311
FRAME_CAPTION_Y = 1352
FRAME_CARD_Y = 1462


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    def crop(self) -> str:
        return f"crop={self.w}:{self.h}:{self.x}:{self.y}"


@dataclass(frozen=True)
class Layout:
    cam: Rect | None   # recorte da webcam no vídeo original (None = tela cheia)
    game: Rect         # recorte do jogo no vídeo original
    caption_y: int     # centro vertical da legenda na tela 1080x1920
    title_y: int       # centro vertical da faixa do título
    card_y: int = GAME_CARD_Y
    credit_y: int = GAME_CREDIT_Y


def _even(v: float) -> int:
    return max(2, int(v) // 2 * 2)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(v, hi))


def _fit(region: tuple[float, float, float, float], aspect: float,
         cx: float, cy: float) -> Rect:
    """Maior retângulo com a proporção `aspect` (w/h) dentro de `region`,
    o mais perto possível do ponto (cx, cy)."""
    rx, ry, rw, rh = region
    if rw / rh > aspect:
        h = rh
        w = rh * aspect
    else:
        w = rw
        h = rw / aspect
    w, h = _even(min(w, rw)), _even(min(h, rh))
    x = _clamp(cx - w / 2, rx, rx + rw - w)
    y = _clamp(cy - h / 2, ry, ry + rh - h)
    return Rect(int(x), int(y), w, h)


def facecam_pixels(fc: FaceCam, src_w: int, src_h: int) -> tuple[float, float, float, float]:
    return fc.x * src_w, fc.y * src_h, fc.w * src_w, fc.h * src_h


def cam_crop(fc: FaceCam, src_w: int, src_h: int) -> Rect:
    """Recorte da webcam com a proporção da faixa de cima (1080:768), centrado nela:
    corta as sobras (geralmente as laterais) para preencher sem distorcer."""
    px, py, pw, ph = facecam_pixels(fc, src_w, src_h)
    return _fit((px, py, pw, ph), CANVAS_W / CAM_H, px + pw / 2, py + ph / 2)


def game_crop(src_w: int, src_h: int, fc: FaceCam | None, out_h: int) -> Rect:
    """Recorte do jogo na proporção 1080:out_h, o mais central possível e sem a webcam.
    Testa as quatro áreas livres em volta da webcam e fica com a maior."""
    aspect = CANVAS_W / out_h
    cx, cy = src_w / 2, src_h / 2
    center = _fit((0, 0, src_w, src_h), aspect, cx, cy)
    if fc is None:
        return center
    px, py, pw, ph = facecam_pixels(fc, src_w, src_h)
    free = [(0, 0, px, src_h), (px + pw, 0, src_w - px - pw, src_h),
            (0, 0, src_w, py), (0, py + ph, src_w, src_h - py - ph)]
    options = [_fit(r, aspect, cx, cy) for r in free if r[2] >= 16 and r[3] >= 16]
    if not options:
        return center
    best = max(options, key=lambda r: (r.w * r.h,
                                       -abs(r.x + r.w / 2 - cx) - abs(r.y + r.h / 2 - cy)))
    return best if best.h >= center.h * MIN_GAME_FRACTION else center


def split_layout(src_w: int, src_h: int, fc: FaceCam | None) -> Layout:
    if fc is None:
        return Layout(None, game_crop(src_w, src_h, None, CANVAS_H), FULL_CAPTION_Y, FULL_TITLE_Y)
    return Layout(cam_crop(fc, src_w, src_h), game_crop(src_w, src_h, fc, GAME_H),
                  SEAM_Y, SPLIT_TITLE_Y)


MIN_CAM_WIDTH_PX = 400  # webcam mais estreita que isso ficaria borrada ampliada para 1080
CAM_ONLY_PAD = 0.06     # respiro em volta da webcam


def cam_rect(src_w: int, src_h: int, fc: FaceCam) -> Rect | None:
    """Recorte da webcam com respiro, para mostrar só ela. None se for pequena demais."""
    px, py, pw, ph = facecam_pixels(fc, src_w, src_h)
    if pw < MIN_CAM_WIDTH_PX:
        return None
    padx, pady = pw * CAM_ONLY_PAD, ph * CAM_ONLY_PAD
    x0, y0 = max(0.0, px - padx), max(0.0, py - pady)
    x1, y1 = min(float(src_w), px + pw + padx), min(float(src_h), py + ph + pady)
    return Rect(int(x0) // 2 * 2, int(y0) // 2 * 2, _even(x1 - x0), _even(y1 - y0))


@dataclass(frozen=True)
class Framed:
    """Vídeo inteiro numa área do meio; atrás, ele mesmo desfocado."""
    src: Rect          # recorte no vídeo original
    x: int             # posição e tamanho na tela 1080x1920
    y: int
    w: int
    h: int
    caption_y: int = FRAME_CAPTION_Y
    title_y: int = FRAME_TITLE_Y
    card_y: int = FRAME_CARD_Y

    @property
    def credit_y(self) -> int:  # dentro do vídeo, rente à base
        return self.y + self.h - 44


def framed_layout(src_w: int, src_h: int, cam: Rect | None) -> Framed:
    """`cam` = mostrar só a webcam. Sem ela: o meio do quadro, quase quadrado (6:5). Vídeo em
    pé ou quadrado entra inteiro, para não cortar cabeça."""
    aspect = CANVAS_W / FRAME_H
    if cam is not None:
        src = cam
    elif src_w / src_h > aspect:
        src = _fit((0, 0, src_w, src_h), aspect, src_w / 2, src_h / 2)
    else:
        src = Rect(0, 0, _even(src_w), _even(src_h))
    scale = min(CANVAS_W / src.w, FRAME_H / src.h)
    w, h = _even(round(src.w * scale)), _even(round(src.h * scale))
    return Framed(src, (CANVAS_W - w) // 2, FRAME_Y + (FRAME_H - h) // 2, w, h)


def effective_layout(layout: str, facecam: FaceCam | None, screen_relevant: bool | None) -> str:
    """Enquadramento a partir do veredito da IA: "game" (tela cheia ou dividida), "cam_only"
    (só a webcam) ou "framed" (só câmera: o quadro largo entre bordas).
    `screen_relevant=None` (veredito antigo) segue o `layout`.
    "podcast" quer dizer que o quadro inteiro é a câmera: com a tela irrelevante, uma webcam
    marcada junto é invenção da IA e é ignorada."""
    camera = layout == "podcast"
    if screen_relevant is None:
        return "framed" if camera else "game"
    if screen_relevant:
        return "framed" if camera and facecam is None else "game"
    return "framed" if camera or facecam is None else "cam_only"
