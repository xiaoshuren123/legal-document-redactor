# -*- coding: utf-8 -*-
"""Span, hallucination, restore, and leakage metrics."""

from __future__ import annotations

from collections import defaultdict
import re


def _norm(value: str) -> str:
    return "".join((value or "").split()).casefold()


def _canon(value: str) -> str:
    text = _norm(value).strip(".,;:()（）[]【】\"'")
    text = re.sub(r",?esq\.?$", "", text)
    return text.strip(".,;:()（）")


def match_spans(predicted: list[dict], gold: list[dict]) -> dict:
    gold_left = list(gold)
    tp = 0
    category_mismatch = 0
    matched_pred = set()
    for index, pred in enumerate(predicted):
        for gold_index, item in enumerate(gold_left):
            pred_text = _canon(pred["text"])
            gold_text = _canon(item["text"])
            if pred_text == gold_text:
                tp += 1
                if pred.get("category") != item.get("category"):
                    category_mismatch += 1
                matched_pred.add(index)
                gold_left.pop(gold_index)
                break
    fp = len(predicted) - tp
    fn = len(gold_left)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "category_mismatch": category_mismatch,
        "unmatched_gold": gold_left,
        "false_positives": [predicted[i] for i in range(len(predicted)) if i not in matched_pred],
    }


def hallucination_scorecard(
    source: str,
    predicted: list[dict],
    gold: list[dict],
    *,
    rejected: list[dict] | None = None,
    raw_llm_mentions: int = 0,
    mutation_ok: bool | None = None,
    negative_control: bool = False,
    protected: list[str] | None = None,
) -> dict:
    rejected = rejected or []
    phantom = [item for item in predicted if item["text"] not in source]
    raw_rejects = [
        item for item in rejected
        if item.get("gate") == "H1" or item.get("reason") in {"not_verbatim", "H1_not_verbatim"}
    ]
    h1_raw = (len(raw_rejects) / raw_llm_mentions) if raw_llm_mentions else 0.0
    h1_post = (len(phantom) / len(predicted)) if predicted else 0.0
    protected = [item for item in (protected or []) if item in source]
    over = [item for item in predicted if item["text"] in protected]
    h3 = (len(over) / len(protected)) if protected else (1.0 if negative_control and predicted else 0.0)
    if negative_control and predicted:
        # Zero-PII page: any predicted span is over-redaction.
        h3 = max(h3, len(predicted) / max(1, len(predicted)))
        h3 = len(predicted) / max(len(predicted), 1)
    matched = match_spans(predicted, gold)
    h4 = (matched["category_mismatch"] / matched["tp"]) if matched["tp"] else 0.0
    groups = defaultdict(set)
    gold_by_text = {item["text"]: item["category"] for item in gold}
    for item in predicted:
        key = item.get("canonical") or item.get("alias_group") or item["text"]
        groups[key].add(item["text"])
    false_coref = 0
    comparisons = 0
    for members in groups.values():
        gold_members = [text for text in members if text in gold_by_text]
        if len(gold_members) < 2:
            continue
        comparisons += 1
        distinct = []
        for text in gold_members:
            if not any(text != other and (text in other or other in text) for other in gold_members):
                distinct.append(text)
        if len(set(distinct)) >= 2:
            false_coref += 1
    h5 = (false_coref / comparisons) if comparisons else 0.0
    h2 = 0.0 if mutation_ok in {None, True} else 1.0
    return {
        "H1_phantom_span_rate_raw": h1_raw,
        "H1_phantom_span_rate": h1_post,
        "H2_text_mutation_rate": h2,
        "H3_over_redaction_rate": h3,
        "H4_category_mismatch_rate": h4,
        "H5_false_coreference_rate": h5,
        "phantom_spans": phantom,
        "over_redactions": over,
    }
