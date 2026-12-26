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


def _categories_compatible(left: str | None, right: str | None) -> bool:
    if left == right:
        return True
    return {left, right} <= {"COMPANY", "ORG"}


def match_overlap(predicted: list[dict], gold: list[dict], *, min_iou: float = 0.5) -> dict:
    """A gold mention is hit when a prediction overlaps it or contains it."""
    gold_hit = set()
    pred_hit = set()
    category_mismatch = 0
    for gi, item in enumerate(gold):
        best = None
        best_iou = 0.0
        for pi, pred in enumerate(predicted):
            if "start" not in pred or "start" not in item:
                continue
            inter = max(0, min(pred["end"], item["end"]) - max(pred["start"], item["start"]))
            union = max(pred["end"], item["end"]) - min(pred["start"], item["start"])
            iou = inter / union if union else 0.0
            contained = pred["start"] <= item["start"] and item["end"] <= pred["end"]
            if (iou >= min_iou or contained) and iou >= best_iou:
                best = pi
                best_iou = max(iou, 0.5 if contained else iou)
        if best is not None:
            gold_hit.add(gi)
            pred_hit.add(best)
            if not _categories_compatible(predicted[best].get("category"), item.get("category")):
                category_mismatch += 1
    tp = len(gold_hit)
    fp = len(predicted) - len(pred_hit)
    fn = len(gold) - tp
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
        "unmatched_gold": [gold[i] for i in range(len(gold)) if i not in gold_hit],
        "false_positives": [predicted[i] for i in range(len(predicted)) if i not in pred_hit],
    }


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
                if not _categories_compatible(pred.get("category"), item.get("category")):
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


def coreference_score(predicted: list[dict], gold: list[dict]) -> dict:
    """H5 split/merge scoring against gold cluster ids.

    A merge error joins mentions of two different gold clusters under one
    predicted canonical. A split error gives mentions of one gold cluster
    more than one predicted canonical. Mentions without a gold cluster id
    are ignored.
    """
    gold_by_span = []
    for item in gold:
        if item.get("cluster_id") and "start" in item and "end" in item:
            gold_by_span.append(item)
    matched = []
    for pred in predicted:
        canonical = pred.get("canonical") or pred.get("alias_group") or pred.get("text")
        for item in gold_by_span:
            if pred.get("start") == item.get("start") and pred.get("end") == item.get("end"):
                matched.append((item["cluster_id"], canonical, pred.get("text")))
                break
            if _canon(pred.get("text") or "") == _canon(item.get("text") or ""):
                matched.append((item["cluster_id"], canonical, pred.get("text")))
                break
    merge_errors = 0
    split_errors = 0
    by_canonical: dict[str, set[str]] = defaultdict(set)
    by_cluster: dict[str, set[str]] = defaultdict(set)
    for cluster_id, canonical, _text in matched:
        by_canonical[canonical].add(cluster_id)
        by_cluster[cluster_id].add(canonical)
    merge_errors = sum(1 for clusters in by_canonical.values() if len(clusters) > 1)
    split_errors = sum(1 for canonicals in by_cluster.values() if len(canonicals) > 1)
    compared = max(1, len(by_cluster))
    return {
        "H5_merge_errors": merge_errors,
        "H5_split_errors": split_errors,
        "H5_merge_rate": merge_errors / max(1, len(by_canonical)),
        "H5_split_rate": split_errors / compared,
        "H5_false_coreference_rate": (merge_errors + split_errors) / compared,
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
