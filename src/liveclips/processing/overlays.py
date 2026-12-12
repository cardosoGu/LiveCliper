"""Camadas desenhadas por cima do vídeo, em ASS: a faixa do título e o cartão de seguir.
Sem FFmpeg nem imagens (a não ser o avatar, sobreposto no render), para testar fácil."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass
from pathlib import Path

from .layout import CANVAS_W

TITLE_FONT = "Montserrat Black"  # cai para Montserrat/DejaVu se não houver
RED, WHITE = "&H1C1CD8&", "&HFFFFFF&"  # ASS usa BGR
_EMOJI = re.compile("[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F\u200D]")

BANNER_W = 890
CARD_SECONDS = 3.2
CARD_AT = 6.0          # depois do gancho
CARD_MIN_CLIP = 5.0    # clipe mais curto que isso fica sem cartão
AVATAR_X, AVATAR_SIZE = 237, 100
_CURSOR = "m 0 0 l 0 60 l 15 46 l 26 70 l 38 65 l 27 42 l 47 42"


@dataclass(frozen=True)
class Follow:
    """Canal mostrado no cartão de seguir. Sem a imagem, o cartão usa a inicial do nome."""
    handle: str
    logo: Path


def wrap_title(title: str, max_chars: int = 18, max_lines: int = 3) -> list[str]:
    """Quebra o título em até 3 linhas curtas, sem emoji (a fonte não desenha emoji)."""
    words = _EMOJI.sub("", title).split()
    lines: list[str] = []
    cur = ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > max_chars:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(".,!?") + "…"
    return lines


def _clean(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")")


def _time(t: float) -> str:
    cs = round(max(t, 0.0) * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def _event(layer: int, start: float, end: float, style: str, text: str) -> str:
    return f"Dialogue: {layer},{_time(start)},{_time(end)},{style},,0,0,0,,{text}"


def _document(events: list[str]) -> str:
    fmt = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
           "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
           "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]", fmt,
        f"Style: T,{TITLE_FONT},78,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,"
        "-1,0,0,0,100,100,0,0,1,0,3,5,0,0,0,1",
        "Style: D,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,"  # só desenhos (\\p)
        "0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        *events, ""])


def torn_path(w: int, h: int, jag: int = 7, seed: int = 3) -> str:
    """Retângulo w x h com as quatro bordas rasgadas. A semente fixa mantém o desenho igual."""
    r = random.Random(seed)
    pts: list[tuple[int, int]] = []
    x = 0
    while x < w:                                  # topo
        pts.append((x, r.randint(-jag, jag)))
        x += r.randint(10, 34)
    y = 0
    while y < h:                                  # direita
        pts.append((w + r.randint(-jag * 2, jag * 2), y))
        y += r.randint(10, 24)
    x = w
    while x > 0:                                  # base
        pts.append((x, h + r.randint(-jag, jag)))
        x -= r.randint(10, 34)
    y = h
    while y > 0:                                  # esquerda
        pts.append((r.randint(-jag * 2, jag * 2), y))
        y -= r.randint(10, 24)
    dx, dy = min(p[0] for p in pts), min(p[1] for p in pts)  # \\an5 centra a partir do zero
    pts = [(px - dx, py - dy) for px, py in pts]
    return f"m {pts[0][0]} {pts[0][1]} l " + " ".join(f"{px} {py}" for px, py in pts[1:])


def banner_ass(title: str, center_y: int, end: float, *, fade_out: bool = True) -> str | None:
    """Faixa vermelha rasgada com o título em branco, do começo até `end`. None sem texto."""
    lines = [_clean(ln.upper()) for ln in wrap_title(title)]
    if not lines:
        return None
    size, step = (78, 74) if len(lines) < 3 else (66, 62)
    longest = max(len(ln) for ln in lines)
    if longest > 20:  # palavra enorme: encolhe para caber na faixa
        size = size * 20 // longest
    pop = ("\\fscx60\\fscy60\\t(0,180,\\fscx108\\fscy108)\\t(180,280,\\fscx100\\fscy100)"
           f"\\fad(120,{400 if fade_out else 0})")
    strip = torn_path(BANNER_W, len(lines) * step + 22)
    events = [_event(1, 0, end, "D",
                     f"{{\\an5\\pos({CANVAS_W // 2},{center_y}){pop}\\c{RED}\\p1}}{strip}{{\\p0}}")]
    top = center_y - step * (len(lines) - 1) // 2
    events += [_event(3, 0, end, "T",
                      f"{{\\an5\\pos({CANVAS_W // 2},{top + i * step}){pop}\\fs{size}}}{ln}")
               for i, ln in enumerate(lines)]
    return _document(events)


def follow_times(duration: float, next_part: bool = False) -> tuple[float, float] | None:
    """(entrada, saída) do cartão: depois do gancho; antes do aviso de próxima parte (1,5 s).
    Clipe curto adianta; curto demais, sem cartão."""
    limit = duration - (1.5 if next_part else 0.0)
    if limit < CARD_MIN_CLIP:
        return None
    start = round(min(CARD_AT, limit - CARD_SECONDS), 2)
    return start, round(start + CARD_SECONDS, 2)


def _rounded(w: int, h: int, r: int) -> str:
    k = round(r * 0.45)
    return (f"m {r} 0 l {w - r} 0 b {w - k} 0 {w} {k} {w} {r} l {w} {h - r} "
            f"b {w} {h - k} {w - k} {h} {w - r} {h} l {r} {h} b {k} {h} 0 {h - k} 0 {h - r} "
            f"l 0 {r} b 0 {k} {k} 0 {r} 0")


def follow_ass(handle: str, y: int, start: float, off: float, *, avatar: bool) -> str:
    """Cartão com o nome do canal e uma seta clicando em SEGUIR. `avatar=True`: o espaço da
    foto fica livre (o render sobrepõe a imagem); senão desenha a inicial."""
    click = round(start + 1.4, 2)

    def slide(x: int) -> str:
        return f"\\move({x},{y + 40},{x},{y},0,250)\\fad(200,250)"

    def box(layer, a, b, path, anim, color, extra=""):
        return _event(layer, a, b, "D", f"{{\\an5{anim}\\c{color}{extra}\\p1}}{path}{{\\p0}}")

    def text(layer, a, b, tags, value):
        return _event(layer, a, b, "T", f"{{{tags}\\shad0}}{value}")

    tap = f"\\pos(742,{y})\\t(0,80,\\fscx90\\fscy90)\\t(80,200,\\fscx100\\fscy100)\\fad(0,250)"
    name = _clean(handle)
    size = min(46, 46 * 14 // max(len(name), 1))
    arrow = f"\\c{WHITE}\\bord3\\3c&H101010&\\p1}}{_CURSOR}{{\\p0}}"
    events = [
        box(5, start, off, _rounded(630, 124, 62), slide(540), "&H141414&", "\\1a&H38&"),
        text(7, start, off, f"\\an4{slide(362)}\\fs{size}", name),
        box(6, start, click, _rounded(190, 72, 36), slide(742), RED),
        text(8, start, click, f"\\an5{slide(742)}\\fs34", "SEGUIR"),
        box(6, click, off, _rounded(190, 72, 36), tap, "&H5A5A5A&"),
        text(8, click, off, f"\\an5{tap}\\fs29", "SEGUINDO"),
        _event(9, start + 0.6, click, "D",
               f"{{\\an7\\move(870,{y + 110},760,{y + 6},0,600){arrow}"),
        _event(9, click, off, "D", f"{{\\an7\\pos(760,{y + 6})\\fad(0,250){arrow}"),
    ]
    if not avatar:
        center = AVATAR_X + AVATAR_SIZE // 2
        events += [box(6, start, off, _rounded(AVATAR_SIZE, AVATAR_SIZE, AVATAR_SIZE // 2),
                       slide(center), RED),
                   text(7, start, off, f"\\an5{slide(center)}\\fs56", name[:1].upper())]
    return _document(events)
