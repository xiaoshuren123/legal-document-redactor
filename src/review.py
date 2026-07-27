# -*- coding: utf-8 -*-
"""人工复核、精确位置替换与严格还原的领域层。

本模块不依赖 GUI 或具体文档解析器。格式处理器只需把可编辑文本暴露为
``DocumentBlock``，后续所有人工决定和替换都绑定到 ``SourceLocation``。
"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field, replace
from enum import Enum
import re
import secrets
import uuid
from typing import Iterable, Sequence


class OccurrenceStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    CONFLICT = "conflict"


class ReviewAction(str, Enum):
    CONFIRM = "confirm"
    REJECT = "reject"
    ADD_MANUAL = "add_manual"
    CHANGE_CATEGORY = "change_category"
    ADJUST_BOUNDARY = "adjust_boundary"
    CONFIRM_EMPTY = "confirm_empty"


class ReplacementMode(str, Enum):
    """脱敏文件中实际写入的文本形态。"""

    LEGACY_TOKEN = "legacy_token"
    NATURAL_ALIAS = "natural_alias"
    MARKED_ALIAS = "marked_alias"


@dataclass(frozen=True)
class SourceLocation:
    format: str
    block_id: str
    path: str
    start: int
    end: int

    def __post_init__(self) -> None:
        if not self.format or not self.block_id or not self.path:
            raise ValueError("SourceLocation 的格式、block_id 和 path 不能为空。")
        if self.start < 0 or self.end <= self.start:
            raise ValueError("位置区间必须满足 0 <= start < end。")


@dataclass(frozen=True)
class DocumentBlock:
    id: str
    format: str
    path: str
    text: str

    def __post_init__(self) -> None:
        if not self.id or not self.format or not self.path:
            raise ValueError("DocumentBlock 的 id、格式和 path 不能为空。")
        if not isinstance(self.text, str):
            raise TypeError("DocumentBlock.text 必须是字符串。")

    def slice(self, location: SourceLocation) -> str:
        if (
            location.block_id != self.id
            or location.format != self.format
            or location.path != self.path
        ):
            raise ValueError("SourceLocation 不属于当前 DocumentBlock。")
        if location.end > len(self.text):
            raise ValueError("SourceLocation 超出 DocumentBlock 文本范围。")
        return self.text[location.start : location.end]


@dataclass(frozen=True)
class EntityOccurrence:
    id: str
    text: str
    category: str
    location: SourceLocation
    sources: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    confidence: float | None = None
    status: OccurrenceStatus = OccurrenceStatus.PENDING
    origin: str = "rule"
    review_note_code: str | None = None
    group_id: str | None = None

    def __post_init__(self) -> None:
        if not self.id or not self.text or not self.category:
            raise ValueError("Occurrence 的 id、text 和 category 不能为空。")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("confidence 必须位于 0 到 1 之间。")


@dataclass(frozen=True)
class ManualOccurrence(EntityOccurrence):
    status: OccurrenceStatus = OccurrenceStatus.CONFIRMED
    origin: str = field(default="manual", init=False)
    sources: tuple[str, ...] = field(default=("manual",), init=False)


@dataclass(frozen=True)
class ReviewDecision:
    id: str
    action: ReviewAction
    occurrence_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.id or not self.occurrence_ids:
            raise ValueError("ReviewDecision 必须包含 id 和 occurrence_ids。")
        if len(set(self.occurrence_ids)) != len(self.occurrence_ids):
            raise ValueError("ReviewDecision 不得包含重复 occurrence id。")


@dataclass(frozen=True)
class EntityGroup:
    id: str
    category: str
    display_alias: str
    internal_token: str
    occurrence_ids: tuple[str, ...]
    replacement_mode: ReplacementMode = ReplacementMode.LEGACY_TOKEN
    marker: str = ""

    def __post_init__(self) -> None:
        if not all((self.id, self.category, self.display_alias, self.internal_token)):
            raise ValueError("EntityGroup 的必要字段不能为空。")
        if not self.occurrence_ids:
            raise ValueError("EntityGroup 至少需要一个 occurrence。")
        if len(set(self.occurrence_ids)) != len(self.occurrence_ids):
            raise ValueError("EntityGroup 不得包含重复 occurrence id。")
        mode = ReplacementMode(self.replacement_mode)
        if mode is ReplacementMode.MARKED_ALIAS:
            if re.fullmatch(r"[A-Z]\d{2,}", self.marker) is None:
                raise ValueError("标识假名必须使用类似 P01 的只读标识。")
        elif self.marker:
            raise ValueError("仅标识假名模式可以设置 marker。")
        if mode is not ReplacementMode.LEGACY_TOKEN:
            if not self.display_alias.strip():
                raise ValueError("替换假名不能为空。")
            if any(ord(char) < 32 for char in self.display_alias):
                raise ValueError("替换假名不能包含控制字符。")
            if "〔" in self.display_alias or "〕" in self.display_alias:
                raise ValueError("替换假名不能包含系统保留标识括号。")

    @property
    def emitted_text(self) -> str:
        mode = ReplacementMode(self.replacement_mode)
        if mode is ReplacementMode.LEGACY_TOKEN:
            return self.internal_token
        if mode is ReplacementMode.NATURAL_ALIAS:
            return self.display_alias
        return f"{self.display_alias}〔{self.marker}〕"


@dataclass(frozen=True)
class MappingOccurrence:
    block_id: str
    format: str
    path: str
    source_start: int
    source_end: int
    original: str
    output_start: int | None = None
    output_end: int | None = None


@dataclass(frozen=True)
class MappingGroup:
    group_id: str
    token: str
    display_alias: str
    category: str
    occurrences: tuple[MappingOccurrence, ...]
    replacement_mode: ReplacementMode = ReplacementMode.LEGACY_TOKEN
    marker: str = ""
    replacement_text: str = ""

    @property
    def emitted_text(self) -> str:
        return self.replacement_text or self.token

    @property
    def original_values(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.original for item in self.occurrences))


@dataclass(frozen=True)
class MappingData:
    groups: tuple[MappingGroup, ...]
    schema_version: int = 2

    def __post_init__(self) -> None:
        if self.schema_version not in (2, 3):
            raise ValueError("当前仅支持 mapping schema v2/v3。")
        tokens = [group.token for group in self.groups]
        if len(tokens) != len(set(tokens)):
            raise ValueError("映射中存在重复 Token。")
        replacements = [group.emitted_text for group in self.groups]
        if len(replacements) != len(set(replacements)):
            raise ValueError("映射中存在重复替换文本。")
        if self.schema_version == 3:
            modes = {ReplacementMode(group.replacement_mode) for group in self.groups}
            if ReplacementMode.LEGACY_TOKEN in modes or len(modes) > 1:
                raise ValueError("mapping schema v3 不能混用不同替换模式。")
            aliases = [group.display_alias for group in self.groups]
            if len(aliases) != len(set(aliases)):
                raise ValueError("mapping schema v3 中存在重复替换假名。")
            markers = [group.marker for group in self.groups if group.marker]
            if len(markers) != len(set(markers)):
                raise ValueError("mapping schema v3 中存在重复标识。")
            for group in self.groups:
                mode = ReplacementMode(group.replacement_mode)
                expected = (
                    group.display_alias
                    if mode is ReplacementMode.NATURAL_ALIAS
                    else f"{group.display_alias}〔{group.marker}〕"
                )
                if group.replacement_text != expected:
                    raise ValueError("mapping schema v3 的替换文本与模式不一致。")
                for item in group.occurrences:
                    if (
                        item.output_start is None
                        or item.output_end is None
                        or item.output_start < 0
                        or item.output_end - item.output_start != len(expected)
                    ):
                        raise ValueError("mapping schema v3 的输出区间无效。")


@dataclass(frozen=True)
class ReplacementResult:
    blocks: tuple[DocumentBlock, ...]
    mapping: MappingData


@dataclass(frozen=True)
class BestEffortDiagnostic:
    group_id: str
    alias: str
    expected_count: int
    actual_count: int

    @property
    def missing_count(self) -> int:
        return max(0, self.expected_count - self.actual_count)

    @property
    def extra_count(self) -> int:
        return max(0, self.actual_count - self.expected_count)


@dataclass(frozen=True)
class BestEffortRestoreResult:
    blocks: tuple[DocumentBlock, ...]
    diagnostics: tuple[BestEffortDiagnostic, ...]
    has_risk: bool = True


class ReviewSession:
    """内存中的复核会话；所有状态变化均留下 ``ReviewDecision``。"""

    def __init__(
        self,
        blocks: Iterable[DocumentBlock],
        occurrences: Iterable[EntityOccurrence] = (),
    ) -> None:
        self._blocks = tuple(blocks)
        self._block_by_id = _unique_by_id(self._blocks, "DocumentBlock")
        self._occurrences: dict[str, EntityOccurrence] = {}
        for item in occurrences:
            self._add_occurrence(item)
        self._decisions: list[ReviewDecision] = []
        self._empty_review_confirmed = False
        self._undo_stack: list[tuple[dict, list, bool]] = []
        self._redo_stack: list[tuple[dict, list, bool]] = []

    @property
    def blocks(self) -> tuple[DocumentBlock, ...]:
        return self._blocks

    @property
    def occurrences(self) -> tuple[EntityOccurrence, ...]:
        return tuple(self._occurrences.values())

    @property
    def decisions(self) -> tuple[ReviewDecision, ...]:
        return tuple(self._decisions)

    @property
    def is_review_complete(self) -> bool:
        """所有候选都已有最终人工决定时返回 True。"""
        if not self._occurrences:
            return self._empty_review_confirmed
        return all(
            item.status in (OccurrenceStatus.CONFIRMED, OccurrenceStatus.REJECTED)
            for item in self._occurrences.values()
        )

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def undo(self) -> None:
        if not self._undo_stack:
            raise ValueError("没有可撤销的复核操作。")
        self._redo_stack.append(self._snapshot())
        self._restore_snapshot(self._undo_stack.pop())

    def redo(self) -> None:
        if not self._redo_stack:
            raise ValueError("没有可重做的复核操作。")
        self._undo_stack.append(self._snapshot())
        self._restore_snapshot(self._redo_stack.pop())

    def confirm_no_candidates(self) -> ReviewDecision:
        if self._occurrences:
            raise ValueError("存在候选时不能确认零候选检查。")
        if self._empty_review_confirmed:
            raise ValueError("零候选检查已经确认。")
        self._record_undo()
        self._empty_review_confirmed = True
        decision = ReviewDecision(
            _new_id("decision"),
            ReviewAction.CONFIRM_EMPTY,
            ("document",),
        )
        self._decisions.append(decision)
        return decision

    def get(self, occurrence_id: str) -> EntityOccurrence:
        try:
            return self._occurrences[occurrence_id]
        except KeyError as exc:
            raise ValueError(f"不存在 occurrence：{occurrence_id}") from exc

    def decide(
        self, action: ReviewAction, occurrence_ids: Iterable[str]
    ) -> ReviewDecision:
        action = ReviewAction(action)
        if action not in (ReviewAction.CONFIRM, ReviewAction.REJECT):
            raise ValueError("decide 仅接受 confirm 或 reject。")
        ids = tuple(occurrence_ids)
        if not ids:
            raise ValueError("至少选择一个 occurrence。")
        if len(ids) != len(set(ids)):
            raise ValueError("复核选择中存在重复 occurrence id。")
        selected = [self.get(occurrence_id) for occurrence_id in ids]
        self._record_undo()
        status = (
            OccurrenceStatus.CONFIRMED
            if action is ReviewAction.CONFIRM
            else OccurrenceStatus.REJECTED
        )
        for occurrence_id, current in zip(ids, selected):
            self._occurrences[occurrence_id] = replace(current, status=status)
        decision = ReviewDecision(_new_id("decision"), action, ids)
        self._decisions.append(decision)
        return decision

    def change_category(
        self,
        occurrence_id: str,
        new_category: str,
    ) -> ReviewDecision:
        if not new_category:
            raise ValueError("新类别不能为空。")
        current = self.get(occurrence_id)
        if current.category == new_category:
            raise ValueError("新类别不能与当前类别相同。")
        self._record_undo()
        self._occurrences[occurrence_id] = replace(
            current,
            category=new_category,
            status=OccurrenceStatus.CONFIRMED,
            origin="manual",
            sources=tuple(dict.fromkeys((*current.sources, "manual"))),
        )
        decision = ReviewDecision(
            _new_id("decision"),
            ReviewAction.CHANGE_CATEGORY,
            (occurrence_id,),
        )
        self._decisions.append(decision)
        return decision

    def adjust_boundary(
        self,
        occurrence_id: str,
        new_location: SourceLocation,
    ) -> ReviewDecision:
        current = self.get(occurrence_id)
        if (
            new_location.format,
            new_location.block_id,
            new_location.path,
        ) != (
            current.location.format,
            current.location.block_id,
            current.location.path,
        ):
            raise ValueError("边界调整必须保留在原 DocumentBlock 内。")
        if new_location == current.location:
            raise ValueError("新边界不能与当前边界相同。")
        original = self._block_for(new_location).slice(new_location)
        if not original.strip():
            raise ValueError("调整后的边界不得为空白。")
        self._record_undo()
        self._occurrences[occurrence_id] = replace(
            current,
            text=original,
            location=new_location,
            status=OccurrenceStatus.CONFIRMED,
            origin="manual",
            sources=tuple(dict.fromkeys((*current.sources, "manual"))),
        )
        decision = ReviewDecision(
            _new_id("decision"),
            ReviewAction.ADJUST_BOUNDARY,
            (occurrence_id,),
        )
        self._decisions.append(decision)
        return decision

    def merge_rescan_candidates(
        self,
        candidates: Iterable[EntityOccurrence],
    ) -> tuple[EntityOccurrence, ...]:
        """把复扫新增候选并入会话；已存在的精确候选不重复添加。"""
        existing_keys = {
            (item.location, item.category, item.text)
            for item in self._occurrences.values()
        }
        prepared: list[EntityOccurrence] = []
        conflicting_existing_ids: set[str] = set()
        reserved_ids = set(self._occurrences)
        for item in candidates:
            key = (item.location, item.category, item.text)
            if key in existing_keys:
                continue
            block = self._block_for(item.location)
            if block.slice(item.location) != item.text:
                raise ValueError("复扫候选与源文档位置快照不一致。")
            occurrence_id = item.id
            if occurrence_id in reserved_ids:
                occurrence_id = _new_id("rescan")
            overlaps = [
                current
                for current in self._occurrences.values()
                if current.status is not OccurrenceStatus.REJECTED
                and current.location.block_id == item.location.block_id
                and not (
                    current.location.end <= item.location.start
                    or current.location.start >= item.location.end
                )
            ]
            status = OccurrenceStatus.CONFLICT if overlaps else OccurrenceStatus.PENDING
            conflicting_existing_ids.update(current.id for current in overlaps)
            prepared.append(
                replace(
                    item,
                    id=occurrence_id,
                    status=status,
                )
            )
            existing_keys.add(key)
            reserved_ids.add(occurrence_id)

        if not prepared:
            return ()
        self._record_undo()
        self._empty_review_confirmed = False
        for occurrence_id in conflicting_existing_ids:
            self._occurrences[occurrence_id] = replace(
                self._occurrences[occurrence_id],
                status=OccurrenceStatus.CONFLICT,
            )
        for item in prepared:
            self._occurrences[item.id] = item
        return tuple(prepared)

    def merge_residual_matches(
        self,
        residuals: Iterable[object],
    ) -> tuple[EntityOccurrence, ...]:
        """将输出复扫命中的原文映射回全部精确源位置并并入会话。"""
        candidates = []
        for residual in residuals:
            text = getattr(residual, "text", "")
            category = getattr(residual, "category", "")
            if not text or not category:
                raise ValueError("残留候选必须包含文本和类别。")
            for location in locate_exact(self._blocks, text):
                candidates.append(
                    EntityOccurrence(
                        id=_new_id("residual"),
                        text=text,
                        category=category,
                        location=location,
                        sources=("residual_scan",),
                        origin="rule",
                    )
                )
        return self.merge_rescan_candidates(candidates)

    def _snapshot(self) -> tuple[dict, list, bool]:
        return (
            dict(self._occurrences),
            list(self._decisions),
            self._empty_review_confirmed,
        )

    def _restore_snapshot(
        self,
        snapshot: tuple[dict, list, bool],
    ) -> None:
        occurrences, decisions, empty_review_confirmed = snapshot
        self._occurrences = dict(occurrences)
        self._decisions = list(decisions)
        self._empty_review_confirmed = empty_review_confirmed

    def _record_undo(self) -> None:
        self._undo_stack.append(self._snapshot())
        self._redo_stack.clear()

    def add_manual(
        self,
        *,
        category: str,
        locations: Sequence[SourceLocation],
        occurrence_ids: Sequence[str] | None = None,
        group_id: str | None = None,
    ) -> tuple[ManualOccurrence, ...]:
        if not category or not locations:
            raise ValueError("人工补录必须包含类别和至少一个位置。")
        ids = (
            tuple(occurrence_ids)
            if occurrence_ids is not None
            else tuple(_new_id("manual") for _ in locations)
        )
        if len(ids) != len(locations):
            raise ValueError("occurrence_ids 数量必须与 locations 一致。")
        if len(ids) != len(set(ids)):
            raise ValueError("人工补录 occurrence id 不得重复。")
        duplicated = [occurrence_id for occurrence_id in ids if occurrence_id in self._occurrences]
        if duplicated:
            raise ValueError(f"重复 occurrence id：{duplicated[0]}")

        created: list[ManualOccurrence] = []
        for occurrence_id, item_location in zip(ids, locations):
            block = self._block_for(item_location)
            original = block.slice(item_location)
            if not original.strip():
                raise ValueError("人工补录不得选择空白文本。")
            manual = ManualOccurrence(
                id=occurrence_id,
                text=original,
                category=category,
                location=item_location,
                languages=(),
                confidence=None,
                group_id=group_id,
            )
            created.append(manual)

        self._record_undo()
        for manual in created:
            self._occurrences[manual.id] = manual

        decision = ReviewDecision(
            _new_id("decision"),
            ReviewAction.ADD_MANUAL,
            tuple(item.id for item in created),
        )
        self._decisions.append(decision)
        return tuple(created)

    def _block_for(self, location: SourceLocation) -> DocumentBlock:
        try:
            return self._block_by_id[location.block_id]
        except KeyError as exc:
            raise ValueError(f"位置引用未知 block：{location.block_id}") from exc

    def _add_occurrence(self, item: EntityOccurrence) -> None:
        if item.id in self._occurrences:
            raise ValueError(f"重复 occurrence id：{item.id}")
        block = self._block_for(item.location)
        actual = block.slice(item.location)
        if actual != item.text:
            raise ValueError(
                f"occurrence {item.id} 的原文快照与 SourceLocation 不一致。"
            )
        self._occurrences[item.id] = item


def locate_exact(
    blocks: Iterable[DocumentBlock], value: str
) -> tuple[SourceLocation, ...]:
    """列出非重叠的精确同值命中位置，调用方再明确选择作用范围。"""
    if not value:
        raise ValueError("搜索值不能为空。")
    locations: list[SourceLocation] = []
    for block in blocks:
        cursor = 0
        while True:
            start = block.text.find(value, cursor)
            if start < 0:
                break
            end = start + len(value)
            locations.append(
                SourceLocation(block.format, block.id, block.path, start, end)
            )
            cursor = end
    return tuple(locations)


def expand_recognized_values_to_exact_occurrences(
    blocks: Iterable[DocumentBlock],
    occurrences: Iterable[EntityOccurrence],
) -> tuple[EntityOccurrence, ...]:
    """把已识别敏感值扩展到文档内全部不重叠的精确同值位置。"""
    block_tuple = tuple(blocks)
    original = tuple(occurrences)
    if not original:
        return ()

    block_order = {block.id: index for index, block in enumerate(block_tuple)}
    existing_keys = {
        (item.location.block_id, item.location.start, item.location.end, item.category, item.text)
        for item in original
    }
    occupied = [item.location for item in original]
    used_ids = {item.id for item in original}
    expanded = list(original)
    templates = {}
    for item in original:
        templates.setdefault((item.category, item.text), item)

    counter = 0
    for (category, value), template in templates.items():
        for location in locate_exact(block_tuple, value):
            key = (location.block_id, location.start, location.end, category, value)
            if key in existing_keys:
                continue
            if any(
                current.block_id == location.block_id
                and location.start < current.end
                and location.end > current.start
                for current in occupied
            ):
                continue
            counter += 1
            occurrence_id = f"exact-{counter:06d}"
            while occurrence_id in used_ids:
                counter += 1
                occurrence_id = f"exact-{counter:06d}"
            expanded.append(
                replace(
                    template,
                    id=occurrence_id,
                    location=location,
                    sources=tuple(dict.fromkeys((*template.sources, "exact_value"))),
                )
            )
            existing_keys.add(key)
            occupied.append(location)
            used_ids.add(occurrence_id)

    return tuple(sorted(
        expanded,
        key=lambda item: (
            block_order[item.location.block_id],
            item.location.start,
            item.location.end,
            item.category,
        ),
    ))


_TOKEN_PATTERN = re.compile(r"\[\[LDMP_[A-Z0-9_]+_[A-F0-9]{8,}\]\]")


def generate_internal_token(
    category: str,
    source_text: str,
    used_tokens: set[str] | frozenset[str],
) -> str:
    """生成未自然存在于原文、且未被会话使用的唯一 InternalToken。"""
    normalized = re.sub(r"[^A-Z0-9_]+", "_", category.upper()).strip("_")
    if not normalized:
        raise ValueError("category 无法生成合法 Token。")
    for _ in range(1024):
        token = f"[[LDMP_{normalized}_{secrets.token_hex(4).upper()}]]"
        if token not in source_text and token not in used_tokens:
            return token
    raise RuntimeError("无法在安全重试次数内生成唯一 Token。")


def apply_location_replacements(
    blocks: Iterable[DocumentBlock],
    occurrences: Iterable[EntityOccurrence],
    groups: Iterable[EntityGroup],
) -> ReplacementResult:
    """仅按已确认 occurrence 的精确区间替换，并生成 mapping schema v2。"""
    block_tuple = tuple(blocks)
    block_by_id = _unique_by_id(block_tuple, "DocumentBlock")
    occurrence_by_id = _unique_by_id(tuple(occurrences), "EntityOccurrence")
    group_tuple = tuple(groups)

    modes = {ReplacementMode(group.replacement_mode) for group in group_tuple}
    if len(modes) > 1:
        raise ValueError("同一次导出不能混用不同替换模式。")

    tokens = [group.internal_token for group in group_tuple]
    if len(tokens) != len(set(tokens)):
        raise ValueError("不同 EntityGroup 使用了重复 Token。")
    source_text = "\n".join(block.text for block in block_tuple)
    for token in tokens:
        if _TOKEN_PATTERN.fullmatch(token) is None:
            raise ValueError(f"非法 InternalToken：{token}")
        if token in source_text:
            raise ValueError("InternalToken 已自然存在于原文。")
    emitted_texts = [group.emitted_text for group in group_tuple]
    if len(emitted_texts) != len(set(emitted_texts)):
        raise ValueError("不同主体不得使用相同的替换假名。")
    readable_groups = [
        group
        for group in group_tuple
        if ReplacementMode(group.replacement_mode) is not ReplacementMode.LEGACY_TOKEN
    ]
    aliases = [group.display_alias for group in readable_groups]
    if len(aliases) != len(set(aliases)):
        raise ValueError("不同主体不得使用重复的替换假名。")
    markers = [group.marker for group in readable_groups if group.marker]
    if len(markers) != len(set(markers)):
        raise ValueError("不同主体的标识不得重复。")
    for group in readable_groups:
        if ReplacementMode(group.replacement_mode) is not ReplacementMode.LEGACY_TOKEN:
            if group.emitted_text in source_text:
                raise ValueError("替换假名或完整标识已自然存在于原文。")

    edits_by_block: dict[str, list[tuple[SourceLocation, str, EntityOccurrence]]] = defaultdict(list)
    assigned_occurrences: set[str] = set()
    mapping_groups: list[MappingGroup] = []
    block_order = {block.id: index for index, block in enumerate(block_tuple)}

    for group in group_tuple:
        mapping_occurrences: list[MappingOccurrence] = []
        for occurrence_id in group.occurrence_ids:
            if occurrence_id in assigned_occurrences:
                raise ValueError(f"occurrence 被分配到多个 group：{occurrence_id}")
            try:
                item = occurrence_by_id[occurrence_id]
            except KeyError as exc:
                raise ValueError(f"group 引用了未知 occurrence：{occurrence_id}") from exc
            if item.status is not OccurrenceStatus.CONFIRMED:
                raise ValueError(f"未确认 occurrence 不得替换：{occurrence_id}")
            if item.category != group.category:
                raise ValueError(f"group 与 occurrence 类别不一致：{occurrence_id}")
            if (
                ReplacementMode(group.replacement_mode)
                is not ReplacementMode.LEGACY_TOKEN
                and group.display_alias == item.text
            ):
                raise ValueError("替换假名不能与真实原文相同。")
            try:
                block = block_by_id[item.location.block_id]
            except KeyError as exc:
                raise ValueError(f"occurrence 引用了未知 block：{occurrence_id}") from exc
            if block.slice(item.location) != item.text:
                raise ValueError(f"替换前原文快照不一致：{occurrence_id}")
            edits_by_block[block.id].append((item.location, group.emitted_text, item))
            mapping_occurrences.append(
                MappingOccurrence(
                    block_id=block.id,
                    format=block.format,
                    path=block.path,
                    source_start=item.location.start,
                    source_end=item.location.end,
                    original=item.text,
                )
            )
            assigned_occurrences.add(occurrence_id)

        mapping_occurrences.sort(
            key=lambda item: (block_order[item.block_id], item.source_start, item.source_end)
        )
        mapping_groups.append(
            MappingGroup(
                group_id=group.id,
                token=group.internal_token,
                display_alias=group.display_alias,
                category=group.category,
                occurrences=tuple(mapping_occurrences),
                replacement_mode=ReplacementMode(group.replacement_mode),
                marker=group.marker,
                replacement_text=(
                    ""
                    if ReplacementMode(group.replacement_mode)
                    is ReplacementMode.LEGACY_TOKEN
                    else group.emitted_text
                ),
            )
        )

    output: list[DocumentBlock] = []
    for block in block_tuple:
        edits = sorted(edits_by_block.get(block.id, ()), key=lambda item: item[0].start)
        previous_end = -1
        for item_location, _, _ in edits:
            if item_location.start < previous_end:
                raise ValueError(f"block {block.path} 存在重叠确认区间。")
            previous_end = item_location.end

        text = block.text
        for item_location, emitted_text, _ in reversed(edits):
            text = text[: item_location.start] + emitted_text + text[item_location.end :]
        output.append(replace(block, text=text))

    output_spans = {}
    for block in block_tuple:
        delta = 0
        for item_location, emitted_text, _ in sorted(
            edits_by_block.get(block.id, ()), key=lambda item: item[0].start
        ):
            output_start = item_location.start + delta
            output_end = output_start + len(emitted_text)
            output_spans[(block.id, item_location.start, item_location.end)] = (
                output_start,
                output_end,
            )
            delta += len(emitted_text) - (item_location.end - item_location.start)
    schema_version = (
        2
        if all(
            ReplacementMode(group.replacement_mode) is ReplacementMode.LEGACY_TOKEN
            for group in group_tuple
        )
        else 3
    )
    if schema_version == 3:
        mapping_groups = [
            replace(
                group,
                occurrences=tuple(
                    replace(
                        item,
                        output_start=output_spans[
                            (item.block_id, item.source_start, item.source_end)
                        ][0],
                        output_end=output_spans[
                            (item.block_id, item.source_start, item.source_end)
                        ][1],
                    )
                    for item in group.occurrences
                ),
            )
            for group in mapping_groups
        ]
    return ReplacementResult(
        tuple(output), MappingData(tuple(mapping_groups), schema_version=schema_version)
    )


def restore_location_replacements(
    blocks: Iterable[DocumentBlock], mapping: MappingData
) -> tuple[DocumentBlock, ...]:
    """还原旧 Token 或完整可读标识；自然假名必须走独立尽力还原入口。"""
    block_tuple = tuple(blocks)
    if mapping.schema_version == 3:
        modes = {ReplacementMode(group.replacement_mode) for group in mapping.groups}
        if modes == {ReplacementMode.MARKED_ALIAS}:
            return _restore_marked_aliases(block_tuple, mapping)
        if ReplacementMode.NATURAL_ALIAS in modes:
            raise ValueError("自然假名只能使用尽力还原入口。")
    known = {group.token: group for group in mapping.groups}
    expected_by_block: dict[str, Counter[str]] = defaultdict(Counter)
    originals_by_block_token: dict[tuple[str, str], deque[str]] = defaultdict(deque)
    for group in mapping.groups:
        for item in group.occurrences:
            expected_by_block[item.block_id][group.token] += 1
            originals_by_block_token[(item.block_id, group.token)].append(item.original)

    restored: list[DocumentBlock] = []
    seen_block_ids: set[str] = set()
    for block in block_tuple:
        if block.id in seen_block_ids:
            raise ValueError(f"重复 DocumentBlock id：{block.id}")
        seen_block_ids.add(block.id)
        marker_candidates = _marker_candidates(block.text)
        for candidate in marker_candidates:
            if candidate in known:
                continue
            if _TOKEN_PATTERN.fullmatch(candidate):
                raise ValueError(f"发现未知 Token：{candidate}")
            raise ValueError(f"发现残缺或被修改的 Token：{candidate}")

        actual_tokens = Counter(match.group(0) for match in _TOKEN_PATTERN.finditer(block.text))
        unknown = set(actual_tokens) - set(known)
        if unknown:
            raise ValueError(f"发现未知 Token：{sorted(unknown)[0]}")
        if actual_tokens != expected_by_block.get(block.id, Counter()):
            raise ValueError(f"block {block.path} 的 Token 数量或位置归属不一致。")

        def restore_match(match: re.Match[str]) -> str:
            token = match.group(0)
            queue = originals_by_block_token[(block.id, token)]
            if not queue:
                raise ValueError(f"Token 缺少可用还原值：{token}")
            return queue.popleft()

        restored.append(replace(block, text=_TOKEN_PATTERN.sub(restore_match, block.text)))

    expected_block_ids = {item.block_id for group in mapping.groups for item in group.occurrences}
    missing_blocks = expected_block_ids - seen_block_ids
    if missing_blocks:
        raise ValueError(f"缺少包含 Token 的 DocumentBlock：{sorted(missing_blocks)[0]}")
    return tuple(restored)


def restore_best_effort_replacements(
    blocks: Iterable[DocumentBlock], mapping: MappingData
) -> BestEffortRestoreResult:
    """按纯假名全文匹配还原；无论计数是否一致，结果都必须人工复核。"""
    groups = tuple(mapping.groups)
    if not groups or any(
        ReplacementMode(group.replacement_mode) is not ReplacementMode.NATURAL_ALIAS
        for group in groups
    ):
        raise ValueError("该映射表不属于自然假名模式。")
    original_by_alias = {}
    for group in groups:
        originals = group.original_values
        if len(originals) != 1:
            raise ValueError("自然假名的一个主体只能绑定一个原文值。")
        original_by_alias[group.emitted_text] = originals[0]

    counts = Counter()
    aliases = sorted(original_by_alias, key=len, reverse=True)
    pattern = re.compile("|".join(re.escape(alias) for alias in aliases))

    def restore_match(match: re.Match[str]) -> str:
        alias = match.group(0)
        counts[alias] += 1
        return original_by_alias[alias]

    restored = tuple(
        replace(block, text=pattern.sub(restore_match, block.text)) for block in blocks
    )
    diagnostics = tuple(
        BestEffortDiagnostic(
            group_id=group.group_id,
            alias=group.emitted_text,
            expected_count=len(group.occurrences),
            actual_count=counts[group.emitted_text],
        )
        for group in groups
    )
    return BestEffortRestoreResult(restored, diagnostics)


_READABLE_MARKER_PATTERN = re.compile(r"〔[A-Z]\d{2,}〕")


def _restore_marked_aliases(
    blocks: tuple[DocumentBlock, ...], mapping: MappingData
) -> tuple[DocumentBlock, ...]:
    """严格还原可读标识；假名或标识任一部分变化都阻断。"""
    groups = tuple(mapping.groups)
    if any(
        ReplacementMode(group.replacement_mode) is not ReplacementMode.MARKED_ALIAS
        for group in groups
    ):
        raise ValueError("同一映射表不能混用不同还原模式。")
    known_markers = {f"〔{group.marker}〕": group for group in groups}
    expected = Counter()
    originals: dict[str, deque[str]] = defaultdict(deque)
    for group in groups:
        if len(group.original_values) != 1:
            raise ValueError("标识假名的一个主体只能绑定一个原文值。")
        for item in group.occurrences:
            expected[group.emitted_text] += 1
            originals[group.emitted_text].append(item.original)

    restored = []
    actual = Counter()
    replacements = sorted(
        (group.emitted_text for group in groups), key=len, reverse=True
    )
    replacement_pattern = re.compile("|".join(re.escape(item) for item in replacements))
    for block in blocks:
        for marker_match in _READABLE_MARKER_PATTERN.finditer(block.text):
            marker = marker_match.group(0)
            group = known_markers.get(marker)
            if group is None:
                raise ValueError(f"发现未知标识：{marker}")
            expected_start = marker_match.end() - len(group.emitted_text)
            if expected_start < 0 or block.text[expected_start : marker_match.end()] != group.emitted_text:
                raise ValueError(f"发现假名被修改或标识残缺：{marker}")
        actual.update(match.group(0) for match in replacement_pattern.finditer(block.text))

        def restore_match(match: re.Match[str]) -> str:
            emitted_text = match.group(0)
            queue = originals[emitted_text]
            if not queue:
                raise ValueError(f"标识缺少可用还原值：{emitted_text}")
            return queue.popleft()

        restored.append(replace(block, text=replacement_pattern.sub(restore_match, block.text)))

    if actual != expected:
        raise ValueError("完整标识的数量不一致，可能存在缺失、复制或移动损坏。")
    return tuple(restored)


def _marker_candidates(text: str) -> tuple[str, ...]:
    candidates: list[str] = []
    cursor = 0
    marker = "[[LDMP_"
    while True:
        start = text.find(marker, cursor)
        if start < 0:
            break
        end = text.find("]]", start + len(marker))
        if end < 0:
            candidates.append(text[start:])
            break
        candidates.append(text[start : end + 2])
        cursor = end + 2
    return tuple(candidates)


def _unique_by_id(items: Sequence[object], kind: str) -> dict[str, object]:
    result: dict[str, object] = {}
    for item in items:
        item_id = getattr(item, "id", None)
        if not item_id:
            raise ValueError(f"{kind} 缺少 id。")
        if item_id in result:
            raise ValueError(f"重复 {kind} id：{item_id}")
        result[item_id] = item
    return result


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


__all__ = [
    "BestEffortDiagnostic",
    "BestEffortRestoreResult",
    "DocumentBlock",
    "EntityGroup",
    "EntityOccurrence",
    "ManualOccurrence",
    "MappingData",
    "OccurrenceStatus",
    "ReplacementMode",
    "ReplacementResult",
    "ReviewAction",
    "ReviewDecision",
    "ReviewSession",
    "SourceLocation",
    "apply_location_replacements",
    "generate_internal_token",
    "locate_exact",
    "restore_best_effort_replacements",
    "restore_location_replacements",
]
