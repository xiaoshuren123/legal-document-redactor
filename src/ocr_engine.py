# -*- coding: utf-8 -*-
"""Local OCR for scanned and hybrid PDFs. No cloud OCR APIs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OcrBox:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    page: int
    confidence: float = 1.0


def ocr_image_bytes(image_bytes: bytes, *, page: int = 0) -> list[OcrBox]:
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        RapidOCR = None

    boxes: list[OcrBox] = []
    if RapidOCR is not None:
        engine = RapidOCR()
        result, _ = engine(image_bytes)
        for item in result or []:
            quad, text, score = item[0], item[1], float(item[2]) if len(item) > 2 else 1.0
            xs = [point[0] for point in quad]
            ys = [point[1] for point in quad]
            if text and str(text).strip():
                boxes.append(
                    OcrBox(
                        text=str(text).strip(),
                        x0=min(xs),
                        y0=min(ys),
                        x1=max(xs),
                        y1=max(ys),
                        page=page,
                        confidence=score,
                    )
                )
        if boxes:
            return boxes

    # Tesseract fallback
    try:
        import io
        from PIL import Image
        import pytesseract
    except ImportError as exc:
        raise RuntimeError("本地 OCR 不可用：需要 RapidOCR 或 Tesseract。") from exc

    image = Image.open(io.BytesIO(image_bytes))
    data = pytesseract.image_to_data(image, lang="chi_sim+eng", output_type=pytesseract.Output.DICT)
    n = len(data["text"])
    for i in range(n):
        text = (data["text"][i] or "").strip()
        if not text:
            continue
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        boxes.append(OcrBox(text=text, x0=x, y0=y, x1=x + w, y1=y + h, page=page, confidence=float(data["conf"][i]) / 100.0))
    return boxes


def ocr_pdf(path: str | Path, *, dpi: int = 144) -> tuple[list[OcrBox], str]:
    import pymupdf

    document = pymupdf.open(path)
    boxes: list[OcrBox] = []
    texts: list[str] = []
    try:
        for index, page in enumerate(document):
            pix = page.get_pixmap(dpi=dpi)
            page_boxes = ocr_image_bytes(pix.tobytes("png"), page=index)
            boxes.extend(page_boxes)
            texts.append(" ".join(box.text for box in page_boxes))
    finally:
        document.close()
    return boxes, "\n".join(texts)
