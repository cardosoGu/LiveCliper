"""Confere, antes de renderizar, se o rosto do streamer cabe no recorte escolhido pela IA."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from .layout import Rect

log = logging.getLogger(__name__)

Box = tuple[int, int, int, int]  # x, y, w, h em pixels do vídeo original
SAMPLES = 10
# Basta UM quadro com rosto dentro do recorte. O detector perde o streamer (fone, cabeça baixa,
# câmera pequena) e acha "rostos" de personagens do jogo: exigir maioria jogava fora recortes certos.
MIN_SHARE = 0.01
YUNET_MODEL = Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"
YUNET_SCORE = 0.7


def _detector_kind() -> str:
    return "yunet" if YUNET_MODEL.exists() else "haar"


def face_boxes(video: Path, samples: int = SAMPLES) -> list[list[Box]]:
    """Rostos de cada quadro amostrado (lista vazia = nenhum rosto naquele quadro).
    YuNet (pega perfil, fone e rosto pequeno); sem o modelo, o Haar antigo."""
    import cv2

    cap = cv2.VideoCapture(str(video))
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if _detector_kind() == "yunet":
            det = cv2.FaceDetectorYN.create(str(YUNET_MODEL), "", (320, 320), YUNET_SCORE)
        else:
            det = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            if det.empty():
                raise RuntimeError("cascade de rosto não carregou")
        out: list[list[Box]] = []
        for k in range(samples):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (k + 0.5) / samples))
            ok, frame = cap.read()
            if not ok:
                out.append([])
                continue
            if _detector_kind() == "yunet":
                h, w = frame.shape[:2]
                det.setInputSize((w, h))
                _, found = det.detect(frame)
                found = [] if found is None else [f[:4] for f in found]
            else:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                found = det.detectMultiScale(gray, 1.1, 5, minSize=(60, 60))
            out.append([tuple(int(v) for v in f) for f in found])
        return out
    finally:
        cap.release()


def share_inside(frames: list[list[Box]], crop: Rect) -> float | None:
    """Fração dos quadros com rosto em que algum rosto tem o centro dentro de `crop`.
    None se nenhum rosto foi detectado (não dá para opinar)."""
    with_faces = [f for f in frames if f]
    if not with_faces:
        return None
    hit = sum(any(crop.x <= x + w / 2 <= crop.x + crop.w and crop.y <= y + h / 2 <= crop.y + crop.h
                  for x, y, w, h in f) for f in with_faces)
    return hit / len(with_faces)


async def face_in_crop(video: Path, crop: Rect, min_share: float = MIN_SHARE) -> bool:
    """False só quando há rostos no vídeo e (quase) nenhum cai dentro do recorte."""
    try:
        frames = await asyncio.to_thread(face_boxes, video)
    except ImportError as e:
        log.info("checagem de rosto indisponível (sem OpenCV): %s", e)
        return True
    except Exception:  # vídeo ilegível, detector quebrado…: confia na IA, mas avisa
        log.warning("checagem de rosto falhou; confiando na IA", exc_info=True)
        return True
    share = share_inside(frames, crop)
    if share is not None and share < min_share:
        log.warning("rosto fora do recorte %s em %s (%.0f%% dos quadros)", crop, video, share * 100)
        return False
    return True
