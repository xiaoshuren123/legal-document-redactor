"""Private, stateless recovery material for the trusted document gateway.

The caller must authenticate and encrypt the complete mapping before storage.
PDF glyph removal cannot be inverted. Bind a snapshot to the exact cleaned PDF.
Word never needs a snapshot: retain the selected strings and per-run lengths.
"""
from __future__ import annotations

from bisect import bisect_right
from hashlib import sha256
from itertools import accumulate
import json
import re
import secrets
import struct

from .reviewed_documents import (
    DocumentError, _MAX_BYTES, _require, _save_word, _word_blocks,
    export_document, read_document,
)

MAX_MAPPING = 13 << 20
_PDF = struct.Struct(">4sH32s32s")
_MARK = re.compile(r"〔R([a-f0-9]{16})-([1-9][0-9]{0,3})〕")


def export_reversible(data: bytes, fmt: str, masks: list[dict]) -> tuple[bytes, bytes]:
    """No recognition here. Work exclusively from the user's reviewed offsets."""
    _require(type(masks) is list and 0 < len(masks) <= 2000, "invalid_mask")
    _require(type(data) is bytes and 0 < len(data) <= _MAX_BYTES, "document_limit")
    if fmt == "pdf":
        masked = export_document(data, fmt, masks)
        header = _PDF.pack(b"PDF1", len(masks), sha256(masked).digest(), sha256(data).digest())
        return masked, header + data
    _require(fmt == "docx" and data.startswith(b"PK\x03\x04"))
    try:
        masked, mapping = _mask_word(data, masks)
        _require(len(mapping) <= MAX_MAPPING, "document_limit")
        return masked, mapping
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("invalid_document") from None


def restore_document(data: bytes, fmt: str, mapping: bytes) -> tuple[bytes, int]:
    _require(type(mapping) is bytes and 0 < len(mapping) <= MAX_MAPPING, "document_limit")
    _require(type(data) is bytes and 0 < len(data) <= _MAX_BYTES, "document_limit")
    try:
        if fmt == "pdf":
            magic, count, masked_hash, original_hash = _PDF.unpack_from(mapping)
            original = mapping[_PDF.size:]
            _require(magic == b"PDF1" and 0 < count <= 2000 and data.startswith(b"%PDF-")
                     and sha256(data).digest() == masked_hash and sha256(original).digest() == original_hash)
            read_document(original, "pdf")
            return original, count
        _require(fmt == "docx" and data.startswith(b"PK\x03\x04"))
        return _restore_word(data, json.loads(mapping.decode("utf-8")))
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("invalid_recovery") from None


def _fragments(ends, start, end):
    """Run index and local slice of each non-empty portion of [start, end)."""
    index = bisect_right(ends, start)
    while start < end:
        left = ends[index - 1] if index else 0
        stop = min(ends[index], end)
        if stop > start:
            yield index, start - left, stop - left
        start = stop
        index += 1


def _rewrite(paragraph, edits):
    # Spread each marker across the affected runs. If a later editor merged
    # these runs, use the style at the start of the edited marker.
    runs = paragraph.runs
    texts = [run.text for run in runs]
    ends = list(accumulate(map(len, texts)))
    _require("".join(texts) == paragraph.text)
    expected = list(paragraph.text)
    modified = set()
    for start, end, replacement, widths in reversed(edits):
        expected[start:end] = replacement
        fragments = list(_fragments(ends, start, end))
        if len(widths) != len(fragments):
            widths = [len(replacement)] + [0] * (len(fragments) - 1)
        cursor = 0
        for (i, left, right), width in zip(fragments, widths):
            texts[i] = texts[i][:left] + replacement[cursor:cursor + width] + texts[i][right:]
            cursor += width
            modified.add(i)
    for i in modified:
        runs[i].text = texts[i]
    _require(paragraph.text == "".join(expected), "redaction_verification_failed")


def _verified(parts, rels, paragraphs):
    result = _save_word(parts, rels)
    reopened = read_document(result, "docx")
    _require({item["id"]: item["text"] for item in reopened} ==
             {key: p.text for key, p in paragraphs.items()}, "redaction_verification_failed")
    return result


def _mask_word(data, masks):
    parts, rels, blocks, paragraphs = _word_blocks(data)
    targets = blocks.selections(masks)
    nonce = secrets.token_hex(8)
    groups = {}
    ordinal = 0
    for key, paragraph in paragraphs.items():
        text = paragraph.text
        _require("〔R" not in text)
        if key not in targets:
            continue
        ends = list(accumulate(len(run.text) for run in paragraph.runs))
        entries, edits = [], []
        for start, end in targets[key]:
            ordinal += 1
            marker = f"〔R{nonce}-{ordinal}〕"
            lengths = [b - a for _, a, b in _fragments(ends, start, end)]
            fragments = min(len(lengths), len(marker))
            # Keep at least one character of the marker in each affected run.
            widths = [1] * (fragments - 1) + [len(marker) - fragments + 1]
            entries.append([ordinal, text[start:end], lengths, start])
            edits.append((start, end, marker, widths))
        _rewrite(paragraph, edits)
        groups[key] = {"entries": entries, "context": _context(paragraph.text)}
    return _verified(parts, rels, paragraphs), json.dumps(
        {"schema": "docx-1", "nonce": nonce, "groups": groups}, ensure_ascii=False,
    ).encode("utf-8")


def _context(text):
    return sha256(_MARK.sub("", text).encode("utf-8")).hexdigest()


def _restore_word(data, mapping):
    parts, rels, _, paragraphs = _word_blocks(data)
    _require(mapping["schema"] == "docx-1" and re.fullmatch("[a-f0-9]{16}", mapping["nonce"]))
    groups = mapping["groups"]
    _require(type(groups) is dict and groups and groups.keys() <= paragraphs.keys())
    seen = set()
    total_length = 0
    for key, paragraph in paragraphs.items():
        text = paragraph.text
        group = groups.get(key)
        if group is None:
            _require("〔R" not in text)
            continue
        matches = list(_MARK.finditer(text))
        entries = group["entries"]
        _require(0 < len(entries) == len(matches) == text.count("〔R"))
        # If the non-marker text hasn't changed, catch moves even within one
        # paragraph. With edits, the paragraph and order must still match.
        unchanged = _context(text) == group["context"]
        shift, edits = 0, []
        for match, (ordinal, original, lengths, start) in zip(matches, entries):
            _require(match.group(1) == mapping["nonce"] and int(match.group(2)) == ordinal
                     and ordinal not in seen and len(seen) < 2000)
            _require(not unchanged or match.start() + shift == start)
            _require(type(original) is str and original.strip() and "〔R" not in original
                     and all(type(x) is int and x > 0 for x in lengths) and sum(lengths) == len(original))
            total_length += len(original)
            _require(total_length <= 120_000, "document_limit")
            edits.append((*match.span(), original, lengths))
            shift += len(original) - len(match.group())
            seen.add(ordinal)
        _rewrite(paragraph, edits)
    _require(seen == set(range(1, len(seen) + 1)) and seen)
    return _verified(parts, rels, paragraphs), len(seen)
