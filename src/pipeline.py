# -*- coding: utf-8 -*-
"""Track B end-to-end pipeline: load, hybrid recognize, review, redact, restore."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
import hashlib

from .dictionaries import DictionarySet
from .docx_extras import apply_comment_replacements, load_comment_blocks, scrub_docx_metadata
from .hybrid_recognition import HybridHit, fuse_entities
from .local_llm.coreference import canonical_map
from .pdf_workflow import export_reviewed_pdf, load_pdf_document, pdf_text_leaks, restore_pdf_text
from .presets import RedactionPreset, get_preset
from .review import (
    DocumentBlock,
    EntityGroup,
    EntityOccurrence,
    OccurrenceStatus,
    ReplacementMode,
    ReviewAction,
    ReviewSession,
    SourceLocation,
    expand_recognized_values_to_exact_occurrences,
    generate_internal_token,
)
from .txt_workflow import load_txt_document, export_reviewed_txt, restore_reviewed_txt
from .docx_workflow import load_docx_document, export_reviewed_docx, restore_reviewed_docx
from .xlsx_workflow import load_xlsx_document, export_reviewed_xlsx, restore_reviewed_xlsx
from .crypto import decrypt_mapping_any


_ALIAS_PREFIX = {
    "PERSON": "当事人",
    "COMPANY": "公司",
    "ORG": "机构",
    "ADDRESS": "地址",
    "MONEY": "金额",
    "ID_CARD": "证件号",
    "PASSPORT": "护照",
    "PHONE": "电话",
    "TEL": "固话",
    "BANK_CARD": "账号",
    "BANK_NAME": "开户行",
    "CONTRACT_NO": "合同编号",
    "CASE_NO": "案号",
    "USCC": "信用代码",
    "EMAIL": "邮箱",
    "ZIP_CODE": "邮编",
    "DATE": "日期",
    "PATENT": "专利号",
    "TRADEMARK": "商标号",
    "SOFTWARE_COPYRIGHT": "软著",
    "CUSTOM": "自定义",
}

_MARKER_PREFIX = {
    "PERSON": "P",
    "COMPANY": "C",
    "ORG": "O",
    "ADDRESS": "A",
    "MONEY": "M",
    "ID_CARD": "I",
    "PASSPORT": "I",
    "PHONE": "T",
    "TEL": "T",
    "BANK_CARD": "B",
    "EMAIL": "E",
    "CONTRACT_NO": "N",
    "CASE_NO": "N",
    "USCC": "U",
}


@dataclass
class LoadedDocument:
    path: Path
    blocks: tuple[DocumentBlock, ...]
    sha256: str
    format: str
    extra: dict = field(default_factory=dict)


@dataclass
class DetectionResult:
    document: LoadedDocument
    session: ReviewSession
    hits: tuple[HybridHit, ...]
    languages: tuple[str, ...]
    llm_model: str | None
    llm_latency_s: float


def load_any(path: str | Path) -> LoadedDocument:
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    data = file_path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if suffix == ".txt":
        document = load_txt_document(file_path)
        return LoadedDocument(file_path, (document.block,), document.sha256, "txt")
    if suffix == ".docx":
        document = load_docx_document(file_path)
        comments = load_comment_blocks(file_path)
        return LoadedDocument(file_path, document.blocks + comments, document.sha256, "docx")
    if suffix == ".xlsx":
        document = load_xlsx_document(file_path)
        return LoadedDocument(file_path, document.blocks, document.sha256, "xlsx")
    if suffix == ".pdf":
        document = load_pdf_document(file_path)
        return LoadedDocument(
            file_path,
            document.blocks,
            document.sha256,
            "pdf",
            extra={"scanned": document.scanned, "ocr_boxes": document.ocr_boxes},
        )
    raise ValueError(f"Track B 暂不支持该格式：{suffix}")


def detect_document(
    path: str | Path,
    *,
    use_llm: bool = True,
    adapter=None,
    dictionaries: DictionarySet | None = None,
    preset: RedactionPreset | None = None,
) -> DetectionResult:
    preset = preset or get_preset("ai_review")
    loaded = load_any(path)
    occurrences: list[EntityOccurrence] = []
    all_hits: list[HybridHit] = []
    languages: set[str] = set()
    llm_model = None
    llm_latency = 0.0
    counter = 0
    # Concatenate blocks so the local LLM sees cross-paragraph legal context once.
    pieces: list[str] = []
    spans: list[tuple[DocumentBlock, int, int]] = []
    cursor = 0
    for block in loaded.blocks:
        start = cursor
        pieces.append(block.text)
        cursor += len(block.text)
        spans.append((block, start, cursor))
        pieces.append("\n")
        cursor += 1
    full_text = "".join(pieces)
    fused = fuse_entities(
        full_text,
        use_llm=use_llm,
        adapter=adapter,
        dictionaries=dictionaries,
        include_dates=preset.include_dates,
        include_money=preset.include_money,
    )
    languages.update(fused.languages)
    if fused.llm is not None:
        llm_model = fused.llm.model
        llm_latency += fused.llm.latency_s
    for hit in fused.hits:
        entity = hit.entity
        owner = None
        for block, start, end in spans:
            if entity.start >= start and entity.end <= end:
                owner = (block, start)
                break
        if owner is None:
            continue
        block, block_start = owner
        local_start = entity.start - block_start
        local_end = entity.end - block_start
        if local_end > len(block.text) or block.text[local_start:local_end] != entity.text:
            continue
        counter += 1
        origin = "ner" if any(source.startswith("local-llm") for source in hit.provenance) else "rule"
        occurrences.append(
            EntityOccurrence(
                id=f"auto-{counter:04d}",
                text=entity.text,
                category=entity.category if entity.category != "CUSTOM" else "CUSTOM",
                location=SourceLocation(
                    format=block.format,
                    block_id=block.id,
                    path=block.path,
                    start=local_start,
                    end=local_end,
                ),
                sources=hit.provenance,
                origin=origin,
            )
        )
        all_hits.append(hit)
    expanded = expand_recognized_values_to_exact_occurrences(loaded.blocks, occurrences)
    session = ReviewSession(list(loaded.blocks), list(expanded))
    return DetectionResult(
        document=loaded,
        session=session,
        hits=tuple(all_hits),
        languages=tuple(sorted(languages)),
        llm_model=llm_model,
        llm_latency_s=llm_latency,
    )


def confirm_all(session: ReviewSession) -> None:
    pending = [
        item.id
        for item in session.occurrences
        if item.status is OccurrenceStatus.PENDING
    ]
    if pending:
        session.decide(ReviewAction.CONFIRM, pending)
    elif not session.occurrences:
        session.confirm_no_candidates()


def _alias_for(category: str, index: int) -> str:
    prefix = _ALIAS_PREFIX.get(category, "实体")
    if index < 26:
        suffix = chr(ord("A") + index)
    else:
        suffix = str(index + 1)
    return f"{prefix}{suffix}"


def build_groups(
    session: ReviewSession,
    *,
    mode: ReplacementMode,
    shared_aliases: dict[tuple[str, str], str] | None = None,
    source_text: str = "",
) -> tuple[EntityGroup, ...]:
    confirmed = [item for item in session.occurrences if item.status is OccurrenceStatus.CONFIRMED]
    if not confirmed:
        return ()
    canon = canonical_map(source_text)
    grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
    order: list[tuple[str, str]] = []
    merge_aliases = mode is ReplacementMode.MARKED_ALIAS
    for item in confirmed:
        identity = canon.get(item.text, item.text) if merge_aliases else item.text
        occ_key = (item.category, identity)
        if occ_key not in grouped:
            order.append(occ_key)
        grouped[occ_key].append(item.id)

    shared_aliases = shared_aliases if shared_aliases is not None else {}
    used_tokens: set[str] = set()
    used_aliases: set[str] = set(shared_aliases.values())
    counters: dict[str, int] = defaultdict(int)
    groups = []
    source_text = source_text or "\n".join(block.text for block in session.blocks)
    for index, key in enumerate(order, 1):
        category, canonical = key
        alias = shared_aliases.get(key)
        if alias is None:
            counters[category] += 1
            alias = _alias_for(category, counters[category] - 1)
            while alias in used_aliases or alias in source_text:
                counters[category] += 1
                alias = _alias_for(category, counters[category] - 1)
            shared_aliases[key] = alias
        used_aliases.add(alias)
        token = generate_internal_token(category, source_text, used_tokens)
        used_tokens.add(token)
        marker = ""
        if mode is ReplacementMode.MARKED_ALIAS:
            prefix = _MARKER_PREFIX.get(category, "X")
            marker = f"{prefix}{index:02d}"
        groups.append(
            EntityGroup(
                id=f"group-{index:04d}",
                category=category,
                display_alias=alias,
                internal_token=token,
                occurrence_ids=tuple(grouped[key]),
                replacement_mode=mode,
                marker=marker,
            )
        )
    return tuple(groups)


def export_detected(
    detection: DetectionResult,
    *,
    output_path: str | Path,
    mapping_path: str | Path,
    password: str,
    preset: RedactionPreset | None = None,
    shared_aliases: dict[tuple[str, str], str] | None = None,
    auto_confirm: bool = True,
) -> dict:
    preset = preset or get_preset("ai_review")
    session = detection.session
    if auto_confirm:
        confirm_all(session)
    source_text = "\n".join(block.text for block in detection.document.blocks)
    groups = build_groups(
        session,
        mode=preset.replacement_mode,
        shared_aliases=shared_aliases,
        source_text=source_text,
    )
    output = Path(output_path)
    mapping = Path(mapping_path)
    fmt = detection.document.format
    source = detection.document.path

    if fmt == "txt":
        # TXT workflow requires session.blocks == (txt block,)
        export_reviewed_txt(
            source_path=source,
            output_path=output,
            mapping_path=mapping,
            session=session,
            groups=groups,
            password=password,
            allow_alias_originals=True,
        )
    elif fmt == "docx":
        body_blocks = tuple(block for block in detection.document.blocks if not block.id.startswith("docx-comment-"))
        body_ids = {block.id for block in body_blocks}
        body_occurrences = [item for item in session.occurrences if item.location.block_id in body_ids]
        body_session = ReviewSession(list(body_blocks), body_occurrences)
        if auto_confirm:
            confirm_all(body_session)
        body_groups = []
        for group in groups:
            ids = tuple(oid for oid in group.occurrence_ids if session.get(oid).location.block_id in body_ids)
            if ids:
                body_groups.append(
                    EntityGroup(
                        id=group.id,
                        category=group.category,
                        display_alias=group.display_alias,
                        internal_token=group.internal_token,
                        occurrence_ids=ids,
                        replacement_mode=group.replacement_mode,
                        marker=group.marker,
                    )
                )
        export_reviewed_docx(
            source_path=source,
            output_path=output,
            mapping_path=mapping,
            session=body_session,
            groups=body_groups,
            password=password,
            allow_alias_originals=True,
        )
        comment_repls: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
        for group in groups:
            for oid in group.occurrence_ids:
                item = session.get(oid)
                if item.location.block_id.startswith("docx-comment-"):
                    comment_repls[item.location.block_id].append(
                        (item.location.start, item.location.end, group.emitted_text)
                    )
        apply_comment_replacements(output, comment_repls)
        scrub_docx_metadata(output)
    elif fmt == "xlsx":
        export_reviewed_xlsx(
            source_path=source,
            output_path=output,
            mapping_path=mapping,
            session=session,
            groups=groups,
            password=password,
            allow_alias_originals=True,
        )
    elif fmt == "pdf":
        export_reviewed_pdf(
            source_path=source,
            output_path=output,
            session=session,
            groups=groups,
            blackout=preset.mask_style == "blackout",
        )
        # Persist a sidecar mapping using the TXT encrypt path via a temp txt session.
        _write_pdf_mapping(detection, groups, mapping, password)
    else:
        raise ValueError(f"无法导出格式：{fmt}")

    originals = []
    for group in groups:
        for oid in group.occurrence_ids:
            originals.append(session.get(oid).text)
    residual = residual_scan(output, originals, fmt)
    return {
        "output": str(output),
        "mapping": str(mapping),
        "groups": len(groups),
        "originals": originals,
        "residual": residual,
    }


def _write_pdf_mapping(detection: DetectionResult, groups, mapping_path: Path, password: str) -> None:
    from .crypto import encrypt_mapping_current
    from .review import MappingData, MappingGroup, MappingOccurrence

    mapping_groups = []
    for group in groups:
        occurrences = []
        for oid in group.occurrence_ids:
            item = detection.session.get(oid)
            occurrences.append(
                MappingOccurrence(
                    block_id=item.location.block_id,
                    format=item.location.format,
                    path=item.location.path,
                    source_start=item.location.start,
                    source_end=item.location.end,
                    original=item.text,
                    output_start=0,
                    output_end=len(group.emitted_text),
                )
            )
        mapping_groups.append(
            MappingGroup(
                group_id=group.id,
                token=group.internal_token,
                display_alias=group.display_alias,
                category=group.category,
                occurrences=tuple(occurrences),
                replacement_mode=group.replacement_mode,
                marker=group.marker,
                replacement_text=group.emitted_text,
            )
        )
    schema = 2 if all(group.replacement_mode is ReplacementMode.LEGACY_TOKEN for group in groups) else 3
    payload = encrypt_mapping_current(
        MappingData(tuple(mapping_groups), schema_version=schema),
        document={"name": detection.document.path.name, "format": "pdf"},
        password=password,
    )
    mapping_path.write_bytes(payload)


def residual_scan(path: Path, originals: list[str], fmt: str) -> list[str]:
    leaked = []
    if fmt == "pdf":
        return pdf_text_leaks(path, originals)
    if fmt == "txt":
        text = path.read_text(encoding="utf-8-sig")
    elif fmt == "docx":
        from .handlers.docx_blocks import load_docx_blocks

        text = "\n".join(block.text for block in load_docx_blocks(str(path)))
        comments = load_comment_blocks(path)
        text += "\n" + "\n".join(block.text for block in comments)
    elif fmt == "xlsx":
        document = load_xlsx_document(path)
        text = "\n".join(block.text for block in document.blocks)
    else:
        text = path.read_text(encoding="utf-8", errors="ignore")
    for value in originals:
        if value and value in text:
            leaked.append(value)
    return leaked


def restore_any(
    *,
    masked_path: str | Path,
    mapping_path: str | Path,
    output_path: str | Path,
    password: str,
) -> Path:
    masked = Path(masked_path)
    output = Path(output_path)
    suffix = masked.suffix.lower()
    if suffix == ".txt":
        restore_reviewed_txt(
            masked_path=masked,
            mapping_path=mapping_path,
            output_path=output,
            password=password,
        )
        return output
    if suffix == ".docx":
        restore_reviewed_docx(
            masked_path=masked,
            mapping_path=mapping_path,
            output_path=output,
            password=password,
        )
        return output
    if suffix == ".xlsx":
        restore_reviewed_xlsx(
            masked_path=masked,
            mapping_path=mapping_path,
            output_path=output,
            password=password,
        )
        return output
    if suffix == ".pdf":
        envelope = decrypt_mapping_any(Path(mapping_path).read_bytes(), password)
        restored = restore_pdf_text(masked, envelope.mapping)
        output.write_text(restored, encoding="utf-8")
        return output
    raise ValueError(f"无法还原格式：{suffix}")
