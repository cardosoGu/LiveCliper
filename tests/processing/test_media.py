import os
import shutil
import time
from pathlib import Path

import pytest

from liveclips.core.credits import credit_text
from liveclips.processing.subtitles import build_cues, cues_to_ass
from liveclips.processing.cleanup import cleanup_media
from liveclips.processing.ffmpeg import (FONT, build_filter, extract_frames, probe_duration,
                                         render_vertical, run)


def test_credit_text_sanitizes():
    assert credit_text("twitch", "gaules") == "twitch.tv/gaules"
    assert credit_text("kick", "x';rm -rf:/") == "kick.com/xrm-rf"


def test_build_filter_with_and_without_subtitles():
    with_srt = build_filter("twitch.tv/a", "/data/1/subs.ass")
    assert "subtitles=filename='/data/1/subs.ass'[v]" in with_srt
    assert "text='twitch.tv/a'" in with_srt
    assert with_srt.endswith("[v]")
    without = build_filter("twitch.tv/a", None)
    assert "subtitles" not in without and "[cred]null[v]" in without


def test_cleanup_removes_only_old_dirs(tmp_path: Path):
    old, new = tmp_path / "1", tmp_path / "2"
    old.mkdir()
    new.mkdir()
    past = time.time() - 50 * 3600
    os.utime(old, (past, past))
    assert cleanup_media(tmp_path) == 1
    assert not old.exists() and new.exists()


needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or not Path(FONT).exists(),
    reason="ffmpeg/fonte não disponíveis (roda no Docker)")


@needs_ffmpeg
async def test_render_vertical_and_frames(tmp_path: Path):
    src = tmp_path / "in.mp4"
    await run("ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=4:size=1280x720:rate=30",
              "-f", "lavfi", "-i", "sine=duration=4", "-shortest", str(src))
    srt = tmp_path / "s.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nteste\n", encoding="utf-8")
    out = await render_vertical(src, tmp_path / "v.mp4", "twitch.tv/teste", srt)
    dims = await run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                     "stream=width,height", "-of", "csv=p=0", str(out))
    assert dims.strip() == "1080,1920"
    assert 3.5 < await probe_duration(out) < 4.5
    frames = await extract_frames(src, tmp_path / "frames", 8)
    assert len(frames) == 8
    fewer = await extract_frames(src, tmp_path / "frames", 3)  # mesma pasta, outro clipe
    assert len(fewer) == 3  # nada de frames que sobraram da extração anterior


def test_wrap_title():
    from liveclips.processing.overlays import wrap_title

    assert wrap_title("Ele caiu do prédio 😂") == ["Ele caiu do prédio"]
    assert wrap_title("Aula de biologia virou experimento maluco") == [
        "Aula de biologia", "virou experimento", "maluco"]
    assert len(wrap_title("um dois tres quatro cinco seis sete oito nove dez onze doze treze")) == 3
    assert wrap_title("🔥🔥") == []


def test_split_filter_with_facecam_stacks_cam_and_game():
    from liveclips.ai.verdict import FaceCam
    from liveclips.processing.ffmpeg import split_filter
    from liveclips.processing.layout import split_layout

    lay = split_layout(1920, 1080, FaceCam(x=0.0, y=0.7, w=0.25, h=0.3))
    g = split_filter(lay, "twitch.tv/a", "/w/subs_final.ass", "/w/title.ass")
    assert f"[c0]{lay.cam.crop()},scale=1080:768" in g
    assert f"[g0]{lay.game.crop()},scale=1080:1152" in g
    assert "vstack=inputs=2" in g and "boxblur" not in g
    assert "text='twitch.tv/a'" in g and f"y={lay.credit_y}" in g
    assert g.index("subs_final.ass") < g.index("title.ass") and g.endswith("[v]")


def test_split_filter_without_facecam():
    from liveclips.processing.ffmpeg import split_filter
    from liveclips.processing.layout import split_layout

    g = split_filter(split_layout(1920, 1080, None), "twitch.tv/a", None, None)
    assert "scale=1080:1920" in g and "vstack" not in g
    assert "boxblur" not in g and "subtitles" not in g


def test_framed_filter_puts_the_video_over_a_blurred_background():
    from liveclips.processing.ffmpeg import framed_filter
    from liveclips.processing.layout import framed_layout

    lay = framed_layout(1920, 1080, None)
    g = framed_filter(lay, "twitch.tv/a", "/w/subs_final.ass", "/w/title.ass")
    assert "boxblur" in g and f"{lay.src.crop()},scale=1080:900" in g
    assert "overlay=0:390" in g and f"y={lay.credit_y}" in g and g.endswith("[v]")


def test_avatar_is_overlaid_only_while_the_card_is_on_screen():
    from liveclips.processing.ffmpeg import with_avatar

    g = with_avatar("[0:v]null[v]", 1462, 6.0, 9.2)
    assert g.startswith("[0:v]null[base]") and "[1:v]" in g
    assert "between(t,6.00,9.20)" in g and g.endswith("[v]")


@needs_ffmpeg
@pytest.mark.parametrize("with_cam", [True, False])
async def test_render_split_real_ffmpeg(tmp_path: Path, with_cam):
    from liveclips.ai.verdict import FaceCam
    from liveclips.processing.ffmpeg import extract_frames, render_split

    src = tmp_path / "in.mp4"
    await run("ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=8:size=1920x1080:rate=30",
              "-f", "lavfi", "-i", "sine=duration=8", "-shortest", str(src))
    subs = tmp_path / "subs.ass"
    subs.write_text(cues_to_ass(build_cues([{"word": "olha", "start": 0.5, "end": 1.0}]),
                                1920, 1080), encoding="utf-8")
    fc = FaceCam(x=0.0, y=0.7, w=0.25, h=0.3) if with_cam else None
    out = await render_split(src, tmp_path / "final.mp4", "twitch.tv/teste", subs,
                             "Ele vai conseguir?", fc)
    dims = await run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                     "stream=width,height", "-of", "csv=p=0", str(out))
    assert dims.strip() == "1080,1920"
    assert 7.5 < await probe_duration(out) < 8.5  # o vídeo inteiro, sem cortar no desfoque
    frames = await run("ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
                       "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(out))
    assert int(frames.strip()) >= 235  # ~30 fps até o fim: nada congelado
    assert len(await extract_frames(out, tmp_path / "f", 4)) == 4


# Os testes de render real só rodam onde há FFmpeg (a imagem Docker). A imagem não tem pytest
# e o .dockerignore exclui tests/, então rode assim (workdir da imagem: /app):
#   docker compose run --rm -v ./tests:/app/tests app sh -c \
#     "pip install pytest pytest-asyncio && python -m pytest tests/processing/test_media.py -v"
async def _real_render(tmp_path: Path, size: str, **kwargs):
    from liveclips.processing.ffmpeg import render_split

    src = tmp_path / "in.mp4"
    await run("ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc=duration=8:size={size}:rate=30",
              "-f", "lavfi", "-i", "sine=duration=8", "-shortest", str(src))
    subs = tmp_path / "subs.ass"
    subs.write_text(cues_to_ass(build_cues([{"word": "olha", "start": 0.5, "end": 1.0}]),
                                1920, 1080), encoding="utf-8")
    fc = kwargs.pop("facecam", None)
    out = await render_split(src, tmp_path / "final.mp4", "twitch.tv/teste", subs,
                             "Ele vai conseguir?", fc, **kwargs)
    dims = await run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                     "stream=width,height", "-of", "csv=p=0", str(out))
    assert dims.strip() == "1080,1920"
    assert 7.5 < await probe_duration(out) < 8.5
    return out


@needs_ffmpeg
@pytest.mark.parametrize("size", ["1920x1080", "1080x1920"])
async def test_render_split_real_ffmpeg_framed(tmp_path: Path, size):
    await _real_render(tmp_path, size, layout="podcast", screen_relevant=False)


@needs_ffmpeg
@pytest.mark.parametrize("has_logo", [True, False])
async def test_render_split_real_ffmpeg_follow_card(tmp_path: Path, has_logo):
    from liveclips.processing.overlays import Follow

    logo = tmp_path / "logo.png"
    if has_logo:
        await run("ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=orange:s=300x300",
                  "-frames:v", "1", str(logo))
    out = await _real_render(tmp_path, "1920x1080", follow=Follow("fenix.clipes", logo),
                             series=(1, 2), layout="podcast", screen_relevant=False)
    assert (out.parent / "follow.ass").exists()


@needs_ffmpeg
async def test_render_split_real_ffmpeg_cam_only(tmp_path: Path):
    from liveclips.ai.verdict import FaceCam

    # webcam de 0.3 * 1920 = 576 px de largura (>= 400): amplia sobre fundo desfocado
    await _real_render(tmp_path, "1920x1080",
                       facecam=FaceCam(x=0.0, y=0.05, w=0.3, h=0.4), screen_relevant=False)


@needs_ffmpeg
async def test_render_split_real_ffmpeg_series_badge(tmp_path: Path):
    await _real_render(tmp_path, "1920x1080", series=(1, 2))


def test_cleanup_keeps_protected_dirs(tmp_path: Path):
    keep, drop = tmp_path / "1", tmp_path / "2"
    keep.mkdir()
    drop.mkdir()
    past = time.time() - 50 * 3600
    for d in (keep, drop):
        os.utime(d, (past, past))
    assert cleanup_media(tmp_path, protected=lambda: {1}) == 1
    assert keep.exists() and not drop.exists()


def test_series_ass_part_label_and_next_part_card():
    from liveclips.processing.ffmpeg import series_ass

    ass = series_ass(1, 3, 40.0)
    assert "PARTE 1/3" in ass and "VEJA A PARTE 2 NO PERFIL" in ass
    assert "0:00:38.50" in ass and "0:00:40.00" in ass and r"\fad(" in ass
    last = series_ass(3, 3, 40.0)
    assert "PARTE 3/3" in last and "VEJA A PARTE" not in last


def test_split_filter_with_extra_ass_layer_adds_second_subtitles():
    from liveclips.processing.ffmpeg import split_filter
    from liveclips.processing.layout import split_layout

    lay = split_layout(1920, 1080, None)
    g = split_filter(lay, "twitch.tv/a", "/w/subs_final.ass", "/w/title.ass",
                     extra_ass=["/w/series.ass"])
    assert g.count("subtitles=") == 3
    assert g.index("title.ass") < g.index("series.ass") and g.endswith("[v]")


async def test_cleanup_loop_reads_protected_in_the_loop_thread(tmp_path: Path):
    import asyncio
    import threading

    from liveclips.processing.cleanup import cleanup_loop

    seen = []
    main = threading.get_ident()

    def protected():
        seen.append(threading.get_ident())
        return set()

    task = asyncio.create_task(cleanup_loop(tmp_path, protected=protected))
    await asyncio.sleep(0.2)
    task.cancel()
    assert seen and seen[0] == main


async def test_render_split_face_check_failure_keeps_title_and_series_badge(tmp_path: Path, monkeypatch):
    """Rosto fora do recorte: refaz em tela cheia (sem recorte de webcam) mantendo título e selo,
    em vez de levantar e perder os dois no layout simples."""
    from liveclips.ai.verdict import FaceCam
    from liveclips.processing import ffmpeg as ff
    from liveclips.processing.ffmpeg import split_filter
    from liveclips.processing.layout import split_layout

    calls: list[tuple] = []

    async def fake_run(*args, **kw):
        calls.append(args)

    async def fake_dims(_src):
        return 1920, 1080

    async def fake_duration(_src):
        return 20.0

    async def no_face(_src, _region):
        return False

    monkeypatch.setattr(ff, "run", fake_run)
    monkeypatch.setattr(ff, "probe_dimensions", fake_dims)
    monkeypatch.setattr(ff, "probe_duration", fake_duration)
    monkeypatch.setattr(ff, "face_in_crop", no_face)

    dst = tmp_path / "final.mp4"
    cam = FaceCam(x=0.0, y=0.05, w=0.3, h=0.4)
    await ff.render_split(tmp_path / "raw.mp4", dst, "credito", None, "O CHAT NÃO PERDOOU", cam,
                          series=(1, 2))

    assert len(calls) == 1
    graph = calls[0][calls[0].index("-filter_complex") + 1]
    ttl = (tmp_path / "title.ass").as_posix()
    ser = (tmp_path / "series.ass").as_posix()
    assert (tmp_path / "title.ass").exists() and (tmp_path / "series.ass").exists()
    assert graph == split_filter(split_layout(1920, 1080, None), "credito", None, ttl,
                                 extra_ass=[ser])


async def test_render_split_camera_only_skips_face_check_and_keeps_the_banner(tmp_path: Path, monkeypatch):
    """Só câmera: mostra o quadro largo; um quadro sem rosto (mar, peixe) não pode dar zoom."""
    from liveclips.processing import ffmpeg as ff

    calls: list[tuple] = []

    async def fake_run(*args, **kw):
        calls.append(args)

    async def fake_dims(_src):
        return 1920, 1080

    async def fake_duration(_src):
        return 20.0

    async def no_face(_src, _region):
        raise AssertionError("não devia conferir rosto")

    monkeypatch.setattr(ff, "run", fake_run)
    monkeypatch.setattr(ff, "probe_dimensions", fake_dims)
    monkeypatch.setattr(ff, "probe_duration", fake_duration)
    monkeypatch.setattr(ff, "face_in_crop", no_face)

    await ff.render_split(tmp_path / "raw.mp4", tmp_path / "final.mp4", "credito", None,
                          "O PEIXE", None, layout="podcast", screen_relevant=False)

    graph = calls[0][calls[0].index("-filter_complex") + 1]
    assert "crop=1296:1080:312:0" in graph
    assert "0:00:20.00" in (tmp_path / "title.ass").read_text(encoding="utf-8")  # faixa fixa
