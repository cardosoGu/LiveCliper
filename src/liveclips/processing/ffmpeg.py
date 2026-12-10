"""Edição de vídeo com FFmpeg: áudio, vertical 9:16 (tela dividida), prévia e frames."""
from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from ..ai.verdict import FaceCam
from .faces import face_in_crop
from .layout import (CAM_H, GAME_H, CamOnly, Layout, cam_only_layout, effective_layout,
                     podcast_layout, split_layout)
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


_EMOJI = re.compile("[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F\u200D]")
TITLE_FONT = "Montserrat Black"  # cai para Montserrat/DejaVu se não houver
TITLE_SIZE = 86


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


TITLE_COLORS = ["&H00FFFFFF&", "&H0000D4FF&"]  # branco, amarelo (ASS usa BGR)
# Tempos do título-gancho (s): entra com "pop", fica e sai junto com o desfoque.
POP_END = 0.3
HOLD_END = 5.0
TITLE_END = 5.4
BLUR_DARKEN = 0.45  # brilho que sobra na área desfocada (escurece ~55%)


def _ms(t: float) -> int:
    return int(round(t * 1000))


def title_ass(title: str, center_y: int) -> str | None:
    """ASS do título-gancho animado: entra com "pop" (escala 60% -> 108% -> 100% em 0,3 s),
    fica até 5 s e some com fade até 5,4 s. Montserrat Black, contorno e sombra, linhas
    alternando branco e amarelo. None se o título ficar vazio."""
    lines = [ln.upper().replace("\\", "").replace("{", "(").replace("}", ")")
             for ln in wrap_title(title)]
    if not lines:
        return None
    text = "\\N".join(f"{{\\c{TITLE_COLORS[i % 2]}}}{ln}" for i, ln in enumerate(lines))
    peak = _ms(POP_END * 2 / 3)
    anim = (f"{{\\an5\\pos(540,{center_y})\\fad(120,{_ms(TITLE_END - HOLD_END)})"
            f"\\fscx60\\fscy60\\t(0,{peak},\\fscx108\\fscy108)"
            f"\\t({peak},{_ms(POP_END)},\\fscx100\\fscy100)}}")
    cs = round(TITLE_END * 100)
    end = f"0:00:{cs // 100:02}.{cs % 100:02}"
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Title,{TITLE_FONT},{TITLE_SIZE},&H00FFFFFF,&H00FFFFFF,&H00000000,&HA0000000,"
        "-1,0,0,0,100,100,0,0,1,8,6,5,40,40,0,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 1,0:00:00.00,{end},Title,,0,0,0,,{anim}{text}", ""])


NEXT_CARD_SECONDS = 1.5
# Selo "PARTE N/M": abaixo da barra do app (o topo, y<~190, fica sob "Seguindo | Para você" no
# TikTok/Reels) e acima do bloco do título (2 linhas, centrado em y=384, começa em ~280).
SERIES_BADGE_Y = 215
SERIES_SIZE = 72


def _ass_time(t: float) -> str:
    cs = round(max(t, 0.0) * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def series_ass(part: int, parts: int, duration: float) -> str:
    """ASS da série: "PARTE N/M" no topo o clipe todo e, se houver próxima parte,
    "VEJA A PARTE N+1 NO PERFIL" no centro nos últimos 1,5 s. Sem emoji (a fonte não desenha)."""
    end = _ass_time(duration)
    events = [f"Dialogue: 2,0:00:00.00,{end},Series,,0,0,0,,"
              f"{{\\an5\\pos(540,{SERIES_BADGE_Y})\\c{TITLE_COLORS[1]}}}PARTE {part}/{parts}"]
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


def _blur_chain(label_in: str, label_out: str, height: int) -> str:
    """Faixa de cima desfocada e escurecida, que entra suave com o título e some com ele.
    Só os primeiros segundos passam pelo boxblur (trim); depois o overlay deixa passar."""
    k = BLUR_DARKEN
    return (f"[{label_in}]trim=end={TITLE_END + 0.1:.1f},crop=1080:{height}:0:0,"
            f"boxblur=28:3,colorchannelmixer=rr={k}:gg={k}:bb={k},format=yuva420p,"
            f"fade=t=in:st=0:d={POP_END}:alpha=1,"
            f"fade=t=out:st={HOLD_END}:d={TITLE_END - HOLD_END:.1f}:alpha=1[{label_out}]")


def _tail(parts: list[str], credit: str, subs: str | None, title: str | None,
          extra_ass: list[str] | None) -> str:
    """Final comum dos grafos: crédito, legenda, título e camadas extras sobre `[base]`."""
    parts.append(f"[base]drawtext=fontfile={FONT}:text='{credit}':fontcolor=white@0.9:"
                 "fontsize=34:x=(w-text_w)/2:y=h-110:box=1:boxcolor=black@0.45:"
                 "boxborderw=10[cred]")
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
    """Grafo do vertical final. `subs`, `title` e `extra_ass` são caminhos de arquivos .ass
    (camadas extras, como a da série, vêm depois do título)."""
    parts: list[str] = []
    if lay.cam is not None:
        parts += ["[0:v]split=2[c0][g0]",
                  f"[c0]{lay.cam.crop()},scale=1080:{CAM_H},setsar=1[cam]",
                  f"[g0]{lay.game.crop()},scale=1080:{GAME_H},setsar=1[game]"]
        if title:
            parts += ["[cam]split=2[cama][camb]", _blur_chain("camb", "blur", CAM_H),
                      "[cama][blur]overlay=0:0:eof_action=pass[camf]"]
        else:
            parts.append("[cam]null[camf]")
        parts.append("[camf][game]vstack=inputs=2,fps=30[base]")
    else:
        parts.append(f"[0:v]{lay.game.crop()},scale=1080:1920,setsar=1,fps=30[full]")
        if title:
            parts += ["[full]split=2[fa][fb]", _blur_chain("fb", "blur", lay.blur_h),
                      "[fa][blur]overlay=0:0:eof_action=pass[base]"]
        else:
            parts.append("[full]null[base]")
    return _tail(parts, credit, subs, title, extra_ass)


def cam_only_filter(lay: CamOnly, credit: str, subs: str | None, title: str | None,
                    extra_ass: list[str] | None = None) -> str:
    """Só a webcam: ampliada para 1080 de largura, centrada sobre o quadro desfocado e escurecido."""
    head = ["[0:v]split=2[b0][c0]",
            "[b0]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            "boxblur=40:4,colorchannelmixer=rr=0.55:gg=0.55:bb=0.55[bg]",
            f"[c0]{lay.cam.crop()},scale=1080:-2,setsar=1[cam]",
            "[bg][cam]overlay=0:(H-h)/2,fps=30[base]"]
    return _tail(head, credit, subs, title, extra_ass)


async def render_split(src: Path, dst: Path, credit: str, subs_path: Path | None,
                       title: str, facecam: FaceCam | None, *,
                       series: tuple[int, int] | None = None, layout: str = "game",
                       subject: FaceCam | None = None,
                       screen_relevant: bool | None = None) -> Path:
    """Vertical final: webcam em cima e jogo embaixo (ou jogo em tela cheia sem webcam),
    legenda na emenda, crédito no rodapé e título-gancho animado com desfoque."""
    src_w, src_h = await probe_dimensions(src)
    mode = effective_layout(layout, facecam, screen_relevant)
    cam_only = (cam_only_layout(src_w, src_h, facecam)
                if mode == "cam_only" and facecam is not None else None)
    if mode == "cam_only" and cam_only is None:
        mode = "game"  # webcam pequena demais para ampliar sem borrar
    lay = (podcast_layout(src_w, src_h, subject) if mode == "podcast"
           else split_layout(src_w, src_h, facecam))
    caption_y = cam_only.caption_y if cam_only else lay.caption_y
    title_y = cam_only.title_y if cam_only else lay.title_y
    # onde se espera ver o streamer: a webcam (split/cam_only) ou a coluna do podcast;
    # jogo em tela cheia não é conferido (personagens do jogo também têm rosto)
    region = cam_only.cam if cam_only else (lay.cam if lay.cam is not None
                                            else (lay.game if mode == "podcast" else None))
    if region is not None and not await face_in_crop(src, region):
        # o recorte errou o streamer: tela cheia, mas ainda com título, legenda e selo
        log.warning("rosto do streamer fora do recorte; usando a tela cheia")
        cam_only = None
        lay = split_layout(src_w, src_h, None)
        caption_y, title_y = lay.caption_y, lay.title_y
    subs = None
    if subs_path and Path(subs_path).exists():
        subs = dst.with_name("subs_final.ass")
        subs.write_text(anchor_ass(Path(subs_path).read_text(encoding="utf-8"),
                                   540, caption_y), encoding="utf-8")
    ttl = None
    ass = title_ass(title, title_y) if title else None
    if ass:
        ttl = dst.with_name("title.ass")
        ttl.write_text(ass, encoding="utf-8")
    extra: list[str] = []
    if series:
        ser = dst.with_name("series.ass")
        ser.write_text(series_ass(series[0], series[1], await probe_duration(src)),
                       encoding="utf-8")
        extra.append(ser.as_posix())
    paths = (subs.as_posix() if subs else None, ttl.as_posix() if ttl else None)
    graph = (cam_only_filter(cam_only, credit, *paths, extra_ass=extra) if cam_only
             else split_filter(lay, credit, *paths, extra_ass=extra))
    await run(
        "ffmpeg", "-y", "-i", str(src), "-filter_complex", graph,
        "-map", "[v]", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", "30",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart", "-t", "90", str(dst), timeout=900)
    return dst


async def render_final(src: Path, dst: Path, credit: str, subs_path: Path | None,
                       title: str, facecam: FaceCam | None, *,
                       series: tuple[int, int] | None = None, layout: str = "game",
                       subject: FaceCam | None = None,
                       screen_relevant: bool | None = None) -> Path:
    """Render dos clipes aprovados. Se a tela dividida falhar, cai no layout antigo
    (jogo no centro com fundo desfocado) para não perder o clipe."""
    try:
        return await render_split(src, dst, credit, subs_path, title, facecam,
                                  series=series, layout=layout, subject=subject,
                                  screen_relevant=screen_relevant)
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
