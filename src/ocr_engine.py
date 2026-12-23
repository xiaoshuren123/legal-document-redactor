# -*- coding: utf-8 -*-
"""Local OCR for scanned / hybrid PDFs.  No network calls at runtime."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class OcrBox:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    confidence: float


@lru_cache(maxsize=1)
def _rapidocr():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def ocr_image_bytes(image_bytes: bytes) -> tuple[OcrBox, ...]:
    """Run RapidOCR on a PNG/JPEG payload and return axis-aligned boxes."""
    engine = _rapidocr()
    result, _ = engine(image_bytes)
    boxes: list[OcrBox] = []
    if not result:
        return ()
    for item in result:
        # RapidOCR returns [box, text, score] where box is 4 points.
        quad, text, score = item[0], item[1], float(item[2])
        xs = [point[0] for point in quad]
        ys = [point[1] for point in quad]
        cleaned = str(text).strip()
        if not cleaned:
            continue
        boxes.append(
            OcrBox(
                text=cleaned,
                x0=min(xs),
                y0=min(ys),
                x1=max(xs),
                y1=max(ys),
                confidence=score,
            )
        )
    return tuple(boxes)


def ocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False
