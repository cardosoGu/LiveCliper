import logging
from pathlib import Path

import pytest

from liveclips.processing import faces
from liveclips.processing.layout import Rect

CROP = Rect(100, 0, 300, 600)


def test_share_inside_counts_frames_with_a_face_inside_the_crop():
    assert faces.share_inside([[], []], CROP) is None
    assert faces.share_inside([[(150, 100, 60, 60)], [(900, 100, 60, 60)]], CROP) == 0.5
    assert faces.share_inside([[(900, 100, 60, 60), (150, 100, 60, 60)]], CROP) == 1.0


async def test_face_outside_the_crop_is_rejected(monkeypatch):
    monkeypatch.setattr(faces, "face_boxes", lambda v, samples=4: [[(900, 100, 60, 60)]] * 4)
    assert await faces.face_in_crop(Path("x.mp4"), CROP) is False


async def test_one_face_inside_the_crop_is_enough_even_if_game_characters_outvote_it(monkeypatch):
    """Caso real (#2479): o rosto dele só é achado em 1 de 4 quadros e o personagem do jogo
    (rosto de verdade para o detector) aparece nos outros: não pode virar "tela cheia"."""
    frames = [[(150, 100, 60, 60)], [(900, 100, 60, 60)], [(900, 100, 60, 60), (800, 300, 60, 60)],
              [(900, 100, 60, 60)]]
    monkeypatch.setattr(faces, "face_boxes", lambda v, samples=faces.SAMPLES: frames)
    assert await faces.face_in_crop(Path("x.mp4"), CROP) is True


async def test_no_face_or_detector_failure_trusts_the_ai(monkeypatch):
    monkeypatch.setattr(faces, "face_boxes", lambda v, samples=4: [[]] * 4)
    assert await faces.face_in_crop(Path("x.mp4"), CROP) is True

    def boom(v, samples=4):
        raise RuntimeError("sem opencv")

    monkeypatch.setattr(faces, "face_boxes", boom)
    assert await faces.face_in_crop(Path("x.mp4"), CROP) is True


async def test_unexpected_detector_error_warns_and_trusts_the_ai(monkeypatch, caplog):
    def boom(v, samples=4):
        raise AttributeError("detector quebrado")

    monkeypatch.setattr(faces, "face_boxes", boom)
    with caplog.at_level(logging.WARNING, logger=faces.log.name):
        assert await faces.face_in_crop(Path("x.mp4"), CROP) is True
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_opencv_cascade_is_available():
    cv2 = pytest.importorskip("cv2")
    assert hasattr(cv2, "CascadeClassifier")
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    assert not det.empty()


def test_yunet_model_ships_with_the_package():
    assert faces.YUNET_MODEL.exists() and faces.YUNET_MODEL.stat().st_size > 100_000


def test_yunet_finds_no_face_in_a_blank_video(tmp_path):
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    path = tmp_path / "blank.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (320, 240))
    for _ in range(20):
        out.write(np.zeros((240, 320, 3), np.uint8))
    out.release()
    assert faces.face_boxes(path, samples=3) == [[], [], []]


def test_falls_back_to_haar_without_the_model(monkeypatch, tmp_path):
    pytest.importorskip("cv2")
    monkeypatch.setattr(faces, "YUNET_MODEL", tmp_path / "nao_existe.onnx")
    assert faces._detector_kind() == "haar"
