# -*- coding: utf-8 -*-
"""H2 invariant: characters outside confirmed redaction spans stay identical."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MutationReport:
    ok: bool
    mutation_rate: float
    mutated_chars: int
    compared_chars: int
    detail: str = ""


def verify_no_unrelated_mutation(
    source: str,
    redacted: str,
    spans: list[tuple[int, int]] | tuple[tuple[int, int], ...],
    replacements: list[str] | tuple[str, ...] | None = None,
) -> MutationReport:
    """Prove that every character outside redaction spans is unchanged.

    ``spans`` are source offsets. ``replacements`` are the strings written in
    place of those spans, in the same order after sorting by start.
    """
    ordered = sorted(
        [(start, end, index) for index, (start, end) in enumerate(spans)],
        key=lambda item: item[0],
    )
    if replacements is None:
        replacements = [""] * len(spans)
    if len(replacements) != len(spans):
        return MutationReport(False, 1.0, 1, 1, "replacement_count_mismatch")

    rebuilt: list[str] = []
    cursor = 0
    compared = 0
    mutated = 0
    redacted_cursor = 0
    for start, end, original_index in ordered:
        if start < cursor or end > len(source) or start >= end:
            return MutationReport(False, 1.0, 1, 1, "invalid_span")
        untouched = source[cursor:start]
        compared += len(untouched)
        expected_slice = redacted[redacted_cursor:redacted_cursor + len(untouched)]
        if expected_slice != untouched:
            mutated += sum(1 for left, right in zip(expected_slice, untouched) if left != right)
            mutated += abs(len(expected_slice) - len(untouched))
            return MutationReport(
                False,
                1.0 if compared == 0 else mutated / max(1, compared),
                mutated,
                compared,
                "untouched_region_changed",
            )
        rebuilt.append(untouched)
        replacement = replacements[original_index]
        rebuilt.append(replacement)
        redacted_cursor += len(untouched) + len(replacement)
        cursor = end
    tail = source[cursor:]
    compared += len(tail)
    if redacted[redacted_cursor:] != tail:
        mutated += abs(len(redacted[redacted_cursor:]) - len(tail)) or 1
        return MutationReport(False, mutated / max(1, compared), mutated, compared, "tail_changed")
    return MutationReport(True, 0.0, 0, compared, "identical_outside_spans")
