# -*- coding: utf-8 -*-
"""End-to-end ZH/EN/bilingual acceptance benchmark for Track A."""

from __future__ import annotations

from collections import defaultdict
import json
import os
from pathlib import Path
import resource
import time
import traceback

from docx import Document
from openpyxl import Workbook
import pymupdf
from PIL import Image, ImageDraw, ImageFont

from benchmarks.non_llm.gold import GOLD_DOCUMENTS
from src.engine.grouping import build_groups
from src.engine.pipeline import build_review_session, recognize_text
from src.engine.recognizer import get_default_recognizer
from src.pdf_workflow import extract_pdf_text, load_pdf_document
from src.review import OccurrenceStatus, ReplacementMode, ReviewAction
from src.workflow_registry import _doc_blocks, export_reviewed, load_document, restore_reviewed


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "benchmarks" / "non_llm" / "output"


def _rss_mb() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Linux reports kilobytes.
    return usage / 1024.0


def _prf(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
    }


def _match(gold, predicted):
    gold_set = {(category, text) for category, text in gold}
    pred_set = {(item.category, item.text) for item in predicted}
    # Soft match: same text regardless of category still counts for recall of the span.
    gold_texts = {text.rstrip(".") for _category, text in gold}
    pred_texts = {item.text.rstrip(".") for item in predicted}
    tp = len(gold_texts & pred_texts)
    fp = len(pred_texts - gold_texts)
    fn = len(gold_texts - pred_texts)
    category_tp = len(gold_set & pred_set)
    return tp, fp, fn, category_tp, gold_texts, pred_texts


def _confirm(session):
    pending = [item.id for item in session.occurrences if item.status is OccurrenceStatus.PENDING]
    if pending:
        session.decide(ReviewAction.CONFIRM, pending)
    elif not session.occurrences:
        session.confirm_no_candidates()


def _write_txt(path: Path, text: str):
    path.write_text(text, encoding="utf-8")


def _write_docx(path: Path, text: str):
    document = Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    document.save(path)


def _write_xlsx(path: Path, text: str):
    workbook = Workbook()
    sheet = workbook.active
    for index, line in enumerate(text.splitlines(), 1):
        sheet.cell(index, 1, line)
    workbook.save(path)


def _write_digital_pdf(path: Path, text: str):
    pdf = pymupdf.open()
    page = pdf.new_page()
    fontfile = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    try:
        page.insert_font(fontname="noto", fontfile=fontfile)
        fontname = "noto"
    except Exception:
        fontname = "china-s"
    y = 72
    for line in text.splitlines():
        page.insert_text((72, y), line, fontsize=11, fontname=fontname)
        y += 16
        if y > 760:
            page = pdf.new_page()
            y = 72
    pdf.save(path)
    pdf.close()


def _write_scanned_pdf(path: Path, text: str):
    font_path = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    font = ImageFont.truetype(font_path, 28)
    image = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(image)
    y = 60
    for line in text.splitlines():
        draw.text((60, y), line, fill="black", font=font)
        y += 42
    png = path.with_suffix(".png")
    image.save(png)
    pdf = pymupdf.open()
    page = pdf.new_page(width=595, height=842)
    page.insert_image(page.rect, filename=str(png))
    pdf.save(path)
    pdf.close()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    recognizer = get_default_recognizer()
    recognizer.healthcheck()

    totals = {"tp": 0, "fp": 0, "fn": 0}
    by_lang = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    by_cat = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    per_doc = []
    latencies = []
    residual_failures = []
    restore_failures = []
    format_failures = []
    alias_map = {}
    alias_conflicts = 0
    shared_aliases = {}

    formats = ("txt", "docx", "xlsx", "pdf", "scanned_pdf")

    for doc in GOLD_DOCUMENTS:
        started = time.perf_counter()
        predicted = recognize_text(doc["text"], recognizer=recognizer, require_model=True)
        latency = time.perf_counter() - started
        latencies.append(latency)
        tp, fp, fn, _category_tp, gold_texts, pred_texts = _match(doc["entities"], predicted)
        totals["tp"] += tp
        totals["fp"] += fp
        totals["fn"] += fn
        by_lang[doc["language"]]["tp"] += tp
        by_lang[doc["language"]]["fp"] += fp
        by_lang[doc["language"]]["fn"] += fn
        gold_by_text = {text: category for category, text in doc["entities"]}
        pred_by_text = {item.text: item.category for item in predicted}
        for text, category in gold_by_text.items():
            if text in pred_by_text:
                by_cat[category]["tp"] += 1
            else:
                by_cat[category]["fn"] += 1
        for text, category in pred_by_text.items():
            if text not in gold_by_text:
                by_cat[category]["fp"] += 1
        per_doc.append(
            {
                "id": doc["id"],
                "language": doc["language"],
                "latency_sec": round(latency, 3),
                "metrics": _prf(tp, fp, fn),
                "missed": sorted(gold_texts - pred_texts),
                "extra": sorted(pred_texts - gold_texts),
            }
        )

        for fmt in formats:
            work = OUT / f"{doc['id']}.{fmt}"
            try:
                if fmt == "txt":
                    source = work.with_suffix(".txt")
                    _write_txt(source, doc["text"])
                elif fmt == "docx":
                    source = work.with_suffix(".docx")
                    _write_docx(source, doc["text"])
                elif fmt == "xlsx":
                    source = work.with_suffix(".xlsx")
                    _write_xlsx(source, doc["text"])
                elif fmt == "pdf":
                    source = work.with_suffix(".pdf")
                    _write_digital_pdf(source, doc["text"])
                else:
                    source = work.with_suffix(".scan.pdf")
                    _write_scanned_pdf(source, doc["text"])

                loaded = load_document(str(source if fmt != "scanned_pdf" else source))
                review = build_review_session(
                    _doc_blocks(loaded), recognizer=recognizer, require_model=True
                )
                _confirm(review.session)
                mode = (
                    ReplacementMode.NATURAL_ALIAS
                    if source.suffix == ".pdf"
                    else ReplacementMode.MARKED_ALIAS
                )
                groups = build_groups(
                    review.session,
                    replacement_mode=mode,
                    shared_aliases=shared_aliases,
                )
                for group in groups:
                    originals = {
                        review.session.get(occ_id).text for occ_id in group.occurrence_ids
                    }
                    for original in originals:
                        key = (group.category, original)
                        if key in alias_map and alias_map[key] != group.display_alias:
                            alias_conflicts += 1
                        alias_map[key] = group.display_alias
                output = source.with_name(source.stem + ".redacted" + source.suffix)
                mapping = source.with_name(source.stem + ".mapping.enc")
                if output.exists():
                    output.unlink()
                if mapping.exists():
                    mapping.unlink()
                export_reviewed(
                    source_path=str(source),
                    output_path=str(output),
                    mapping_path=str(mapping),
                    session=review.session,
                    groups=groups,
                    password="BenchmarkPass123!",
                )
                confirmed = [
                    item.text
                    for item in review.session.occurrences
                    if item.status is OccurrenceStatus.CONFIRMED
                ]
                if source.suffix == ".pdf":
                    leaked_text = extract_pdf_text(output)
                else:
                    leaked_text = "\n".join(block.text for block in _doc_blocks(load_document(str(output))))
                leaked = [value for value in confirmed if value and value in leaked_text]
                if leaked:
                    residual_failures.append({"file": str(output), "leaked": leaked[:8]})
                if fmt != "scanned_pdf":
                    restored = source.with_name(source.stem + ".restored" + source.suffix)
                    if restored.exists():
                        restored.unlink()
                    restore_reviewed(
                        masked_path=str(output),
                        mapping_path=str(mapping),
                        output_path=str(restored),
                        password="BenchmarkPass123!",
                    )
                    if source.suffix == ".txt":
                        if restored.read_text(encoding="utf-8") != source.read_text(encoding="utf-8"):
                            restore_failures.append(str(source))
                    elif source.suffix == ".pdf":
                        restored_text = extract_pdf_text(restored)
                        missing = [value for value in confirmed if value not in restored_text]
                        if missing:
                            restore_failures.append(str(source))
                    else:
                        original_text = "\n".join(block.text for block in _doc_blocks(load_document(str(source))))
                        restored_text = "\n".join(block.text for block in _doc_blocks(load_document(str(restored))))
                        if original_text != restored_text:
                            restore_failures.append(str(source))
            except Exception as exc:  # noqa: BLE001
                format_failures.append(
                    {
                        "doc": doc["id"],
                        "format": fmt,
                        "error": f"{type(exc).__name__}: {exc}",
                        "trace": traceback.format_exc(limit=4),
                    }
                )

    report = {
        "model": {
            "gliner": "urchade/gliner_multi-v2.1",
            "chinese": "uer/roberta-base-finetuned-cluener2020-chinese",
            "runtime": getattr(recognizer, "runtime", "unknown"),
        },
        "overall": _prf(**totals),
        "by_language": {key: _prf(**value) for key, value in by_lang.items()},
        "by_category": {key: _prf(**value) for key, value in by_cat.items()},
        "documents": per_doc,
        "latency_sec_avg": round(sum(latencies) / len(latencies), 3) if latencies else None,
        "latency_sec_p95": round(sorted(latencies)[int(0.95 * (len(latencies) - 1))], 3) if latencies else None,
        "peak_rss_mb": round(_rss_mb(), 1),
        "alias_conflicts": alias_conflicts,
        "residual_failures": residual_failures,
        "restore_failures": restore_failures,
        "format_failures": format_failures,
        "residual_leakage_rate": 0.0 if not residual_failures else round(len(residual_failures), 4),
        "restore_accuracy": 1.0 if not restore_failures else 0.0,
    }
    (OUT / "benchmark_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not format_failures and not residual_failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
