"""Edição de vídeo com FFmpeg: áudio, vertical 9:16 (tela dividida), prévia e frames."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..ai.verdict import FaceCam
from .faces import face_in_crop
from .layout import (CAM_H, GAME_H, Framed, Layout, cam_rect, effective_layout, framed_layout,
                     split_layout)
from .overlays import (AVATAR_SIZE, AVATAR_X, TITLE_FONT, Follow, banner_ass, follow_ass,
                       follow_times)
from .subtitles import anchor_ass

log = logging.getLogger(__name__)

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


class MediaError(Exception):
    pass


async def run(*cmd: str, timeout: float = 300) -> str:
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise MediaError(f"{cmd[0]}: tempo esgotado")
    except asyncio.CancelledError:  # job cancelado: não deixa o yt-dlp/ffmpeg órfão
        proc.kill()
        raise
    if proc.returncode != 0:
        raise MediaError(f"{cmd[0]} falhou ({proc.returncode}): "
                         f"{err.decode(errors='ignore')[-500:]}")
    return out.decode(errors="ignore")


async def probe_duration(path: Path) -> float:
    out = await run("ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=nw=1:nk=1", str(path))
    return float(out.strip())


async def probe_dimensions(path: Path) -> tuple[int, int]:
    out = await run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                    "stream=width,height", "-of", "csv=p=0", str(path))
    w, h = out.strip().splitlines()[0].split(",")[:2]
    return int(w), int(h)


def build_filter(credit: str, srt_path: str | None) -> str:
    parts = [
        "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=20:2[bg]",
        "[0:v]scale=1080:-2[fg]",
        "[bg][fg]overlay=(W-w)/2:(H-h)/2[base]",
        f"[base]drawtext=fontfile={FONT}:text='{credit}':fontcolor=white:fontsize=38:"
        "x=(w-text_w)/2:y=h-170:box=1:boxcolor=black@0.55:boxborderw=12[cred]",
    ]
    if srt_path:  # arquivo .ass: estilo, tamanho e posição vêm do próprio arquivo
        parts.append(f"[cred]subtitles=filename='{srt_path}'[v]")
    else:
        parts.append("[cred]null[v]")
    return ";".join(parts)


async def render_vertical(src: Path, dst: Path, credit: str,
                          srt_path: Path | None = None) -> Path:
    await run(
        "ffmpeg", "-y", "-i", str(src),
        "-filter_complex", build_filter(credit, str(srt_path) if srt_path else None),
        "-map", "[v]", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", "30",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart", "-t", "90", str(dst),
        timeout=600,
    )
    return dst


TITLE_END = 5.4      # nos clipes com tela a faixa sai cedo, para liberar o jogo
MAX_SECONDS = 90.0
YELLOW = "&H0000D4FF&"  # ASS usa BGR


NEXT_CARD_SECONDS = 1.5
# Selo "PARTE N/M": abaixo da barra do app (o topo, y<~190, fica sob "Seguindo | Para você" no
# TikTok/Reels) e acima do bloco do título (2 linhas, centrado em y=384, começa em ~280).
SERIES_BADGE_Y = 215
SERIES_SIZE = 72


def _ass_time(t: float) -> str:
    cs = round(max(t, 0.0) * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def series_ass(part: int, parts: int, duration: float,
               badge_y: int = SERIES_BADGE_Y) -> str:
    """ASS da série: "PARTE N/M" no topo o clipe todo e, se houver próxima parte,
    "VEJA A PARTE N+1 NO PERFIL" no centro nos últimos 1,5 s. Sem emoji (a fonte não desenha)."""
    end = _ass_time(duration)
    events = [f"Dialogue: 2,0:00:00.00,{end},Series,,0,0,0,,"
              f"{{\\an5\\pos(540,{badge_y})\\c{YELLOW}}}PARTE {part}/{parts}"]
    if part < parts:
        start = _ass_time(max(0.0, duration - NEXT_CARD_SECONDS))
        events.append(f"Dialogue: 2,{start},{end},Series,,0,0,0,,"
                      f"{{\\an5\\pos(540,960)\\fad(250,0)}}VEJA A PARTE {part + 1} NO PERFIL")
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Series,{TITLE_FONT},{SERIES_SIZE},&H00FFFFFF,&H00FFFFFF,&H00000000,&HA0000000,"
        "-1,0,0,0,100,100,0,0,1,6,4,5,40,40,0,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        *events, ""])


def _tail(parts: list[str], credit: str, credit_y: int, subs: str | None, title: str | None,
          extra_ass: list[str] | None) -> str:
    """Final comum dos grafos: crédito, legenda, título e camadas extras sobre `[base]`."""
    parts.append(f"[base]drawtext=fontfile={FONT}:text='{credit}':fontcolor=white@0.9:"
                 f"fontsize=28:x=(w-text_w)/2:y={credit_y}:box=1:boxcolor=black@0.45:"
                 "boxborderw=8[cred]")
    last = "cred"
    layers = [("subs", subs), ("ttl", title)]
    layers += [(f"x{i}", p) for i, p in enumerate(extra_ass or [])]
    for name, path in layers:
        if path:
            parts.append(f"[{last}]subtitles=filename='{path}'[{name}]")
            last = name
    parts.append(f"[{last}]null[v]")
    return ";".join(parts)


def split_filter(lay: Layout, credit: str, subs: str | None, title: str | None,
                 extra_ass: list[str] | None = None) -> str:
    """Grafo dos clipes com tela. `subs`, `title` e `extra_ass` são caminhos de arquivos .ass
    (camadas extras, como a da série e a do cartão, vêm depois do título)."""
    if lay.cam is not None:
        parts = ["[0:v]split=2[c0][g0]",
                 f"[c0]{lay.cam.crop()},scale=1080:{CAM_H},setsar=1[cam]",
                 f"[g0]{lay.game.crop()},scale=1080:{GAME_H},setsar=1[game]",
                 "[cam][game]vstack=inputs=2,fps=30[base]"]
    else:
        parts = [f"[0:v]{lay.game.crop()},scale=1080:1920,setsar=1,fps=30[base]"]
    return _tail(parts, credit, lay.credit_y, subs, title, extra_ass)


def framed_filter(lay: Framed, credit: str, subs: str | None, title: str | None,
                  extra_ass: list[str] | None = None) -> str:
    """Só câmera: o vídeo largo no meio, sobre ele mesmo desfocado e escurecido. O desfoque é
    feito pequeno e ampliado, que é bem mais rápido."""
    parts = ["[0:v]split=2[b0][c0]",
             "[b0]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=10:4,"
             "scale=1080:1920,setsar=1,colorchannelmixer=rr=0.45:gg=0.45:bb=0.45[bg]",
             f"[c0]{lay.src.crop()},scale={lay.w}:{lay.h},setsar=1[cam]",
             f"[bg][cam]overlay={lay.x}:{lay.y},fps=30[base]"]
    return _tail(parts, credit, lay.credit_y, subs, title, extra_ass)


def with_avatar(graph: str, card_y: int, start: float, off: float) -> str:
    """Sobrepõe a foto do canal (segunda entrada do FFmpeg), redonda, junto com o cartão."""
    r = (AVATAR_SIZE - 1) / 2
    y = card_y - AVATAR_SIZE // 2
    return (graph.removesuffix("[v]") + "[base];"
            f"[1:v]crop='min(iw,ih)':'min(iw,ih)',scale={AVATAR_SIZE}:{AVATAR_SIZE},format=rgba,"
            f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*lte(hypot(X-{r},Y-{r}),{r})',"
            f"fade=t=in:st={start:.2f}:d=0.2:alpha=1,"
            f"fade=t=out:st={off - 0.25:.2f}:d=0.25:alpha=1[av];"
            f"[base][av]overlay={AVATAR_X}:'{y}+40*max(0,1-(t-{start:.2f})/0.25)':"
            f"enable='between(t,{start:.2f},{off:.2f})':eof_action=pass[v]")


async def render_split(src: Path, dst: Path, credit: str, subs_path: Path | None,
                       title: str, facecam: FaceCam | None, *,
                       series: tuple[int, int] | None = None, layout: str = "game",
                       screen_relevant: bool | None = None,
                       follow: Follow | None = None) -> Path:
    """Vertical final. Com tela: webcam em cima e jogo embaixo (ou tela cheia). Só câmera: o
    vídeo entre bordas desfocadas. Em ambos: faixa do título, legenda, crédito e cartão."""
    src_w, src_h = await probe_dimensions(src)
    duration = min(await probe_duration(src), MAX_SECONDS)
    mode = effective_layout(layout, facecam, screen_relevant)
    cam = None
    if mode == "cam_only":
        cam = cam_rect(src_w, src_h, facecam)
        if cam is None:
            mode = "game"  # webcam pequena demais para ampliar sem borrar
    lay = split_layout(src_w, src_h, facecam) if mode == "game" else framed_layout(src_w, src_h, cam)
    # onde se espera ver o streamer: a webcam. Jogo em tela cheia não é conferido (personagens
    # também têm rosto), nem o quadro largo de câmera (mostra quase tudo)
    region = cam if cam is not None else (lay.cam if mode == "game" else None)
    if region is not None and not await face_in_crop(src, region):
        # o recorte errou o streamer: mostra o quadro sem recortar a webcam
        log.warning("rosto do streamer fora do recorte; ignorando a webcam")
        if mode == "game":
            lay = split_layout(src_w, src_h, None)
        else:
            lay = framed_layout(src_w, src_h, None)
    framed = isinstance(lay, Framed)

    def layer(name: str, text: str) -> str:
        path = dst.with_name(name)
        path.write_text(text, encoding="utf-8")
        return path.as_posix()

    subs = None
    if subs_path and Path(subs_path).exists():
        subs = layer("subs_final.ass", anchor_ass(Path(subs_path).read_text(encoding="utf-8"),
                                                  540, lay.caption_y))
    ttl = None
    end = duration if framed else min(TITLE_END, duration)
    banner = banner_ass(title, lay.title_y, end, fade_out=end < duration) if title else None
    if banner:
        ttl = layer("title.ass", banner)
    extra: list[str] = []
    if series:
        # enquadrado, o topo é da faixa: o selo desce para dentro do vídeo
        badge_y = lay.y + 70 if framed else SERIES_BADGE_Y
        extra.append(layer("series.ass", series_ass(series[0], series[1], duration, badge_y)))
    avatar, times = None, None
    if follow and follow.handle:
        times = follow_times(duration, next_part=bool(series) and series[0] < series[1])
    if times:
        avatar = follow.logo if follow.logo.is_file() else None
        extra.append(layer("follow.ass", follow_ass(follow.handle, lay.card_y, *times,
                                                    avatar=avatar is not None)))
    paths = (subs, ttl)
    graph = (framed_filter(lay, credit, *paths, extra_ass=extra) if framed
             else split_filter(lay, credit, *paths, extra_ass=extra))
    inputs = ["-i", str(src)]
    if avatar:
        inputs += ["-loop", "1", "-framerate", "30", "-t", f"{duration:.2f}", "-i", str(avatar)]
        graph = with_avatar(graph, lay.card_y, *times)
    await run(
        "ffmpeg", "-y", *inputs, "-filter_complex", graph,
        "-map", "[v]", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", "30",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart", "-t", f"{MAX_SECONDS:.0f}", str(dst), timeout=900)
    return dst


async def render_final(src: Path, dst: Path, credit: str, subs_path: Path | None,
                       title: str, facecam: FaceCam | None, *,
                       series: tuple[int, int] | None = None, layout: str = "game",
                       screen_relevant: bool | None = None,
                       follow: Follow | None = None) -> Path:
    """Render dos clipes aprovados. Se a tela dividida falhar, cai no layout antigo
    (jogo no centro com fundo desfocado) para não perder o clipe."""
    try:
        return await render_split(src, dst, credit, subs_path, title, facecam,
                                  series=series, layout=layout,
                                  screen_relevant=screen_relevant, follow=follow)
    except MediaError as e:
        log.warning("render dividido falhou, usando o layout simples: %s", e)
        return await render_vertical(src, dst, credit, subs_path)


async def make_preview(src: Path, dst: Path) -> Path:
    """Versão leve (720p, bitrate limitado) para caber no limite de 10 MB do Discord."""
    await run("ffmpeg", "-y", "-i", str(src), "-vf", "scale=-2:1280",
              "-c:v", "libx264", "-preset", "veryfast", "-b:v", "1200k",
              "-maxrate", "1500k", "-bufsize", "3000k", "-c:a", "aac", "-b:a", "96k",
              "-movflags", "+faststart", "-t", "60", str(dst), timeout=300)
    return dst


async def extract_frames(src: Path, out_dir: Path, n: int = 8) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("frame_*.jpg"):  # nunca misturar frames de outro clipe
        old.unlink()
    duration = await probe_duration(src)
    fps = n / max(duration, 1.0)
    await run("ffmpeg", "-y", "-i", str(src), "-vf", f"fps={fps:.4f},scale=-2:720",
              "-frames:v", str(n), str(out_dir / "frame_%02d.jpg"))
    return sorted(out_dir.glob("frame_*.jpg"))
