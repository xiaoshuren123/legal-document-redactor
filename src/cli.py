# -*- coding: utf-8 -*-
"""Command-line workbench for the non-LLM redaction architecture."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .engine.dictionaries import DictionaryStore
from .engine.grouping import build_groups
from .engine.pipeline import build_review_session, recognize_text
from .engine.presets import PRESETS
from .engine.recognizer import get_default_recognizer
from .review import OccurrenceStatus, ReplacementMode, ReviewAction
from .workflow_registry import export_reviewed, load_document, restore_reviewed
from .workspace import CaseWorkspace


def _load_dicts(path: str | None) -> DictionaryStore:
    if not path:
        return DictionaryStore()
    return DictionaryStore.import_json(path)


def cmd_recognize(args: argparse.Namespace) -> int:
    path = Path(args.input)
    document = load_document(str(path))
    recognizer = None if args.rules_only else get_default_recognizer()
    review = build_review_session(
        document.blocks,
        recognizer=recognizer,
        dictionaries=_load_dicts(args.dictionary),
        require_model=not args.rules_only,
        preset_id=args.preset,
    )
    payload = [
        {
            "id": item.id,
            "text": item.text,
            "category": item.category,
            "origin": item.origin,
            "sources": list(item.sources),
            "confidence": item.confidence,
            "block_id": item.location.block_id,
            "start": item.location.start,
            "end": item.location.end,
        }
        for item in review.session.occurrences
    ]
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


def cmd_redact(args: argparse.Namespace) -> int:
    path = Path(args.input)
    document = load_document(str(path))
    recognizer = None if args.rules_only else get_default_recognizer()
    review = build_review_session(
        document.blocks,
        recognizer=recognizer,
        dictionaries=_load_dicts(args.dictionary),
        require_model=not args.rules_only,
        preset_id=args.preset,
    )
    session = review.session
    pending = [item.id for item in session.occurrences if item.status is OccurrenceStatus.PENDING]
    if pending:
        if not args.auto_confirm:
            raise SystemExit("存在未复核候选；加上 --auto-confirm 或先在工作台确认。")
        session.decide(ReviewAction.CONFIRM, pending)
    elif not session.occurrences:
        session.confirm_no_candidates()
    mode = ReplacementMode(args.mode)
    groups = build_groups(session, replacement_mode=mode, irreversible=args.irreversible)
    export_reviewed(
        source_path=str(path),
        output_path=args.output,
        mapping_path=args.mapping,
        session=session,
        groups=groups,
        password=args.password,
    )
    print(f"wrote {args.output}")
    print(f"mapping {args.mapping}")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    restore_reviewed(
        masked_path=args.input,
        mapping_path=args.mapping,
        output_path=args.output,
        password=args.password,
    )
    print(f"restored {args.output}")
    return 0


def cmd_workspace(args: argparse.Namespace) -> int:
    workspace = CaseWorkspace(Path(args.workspace), args.password, _load_dicts(args.dictionary))
    for item in args.inputs:
        workspace.add_file(item)
    recognizer = None if args.rules_only else get_default_recognizer()
    manifest = workspace.process(
        recognizer=recognizer,
        require_model=not args.rules_only,
        preset_id=args.preset,
        auto_confirm=True,
        irreversible=args.irreversible,
    )
    json.dump(manifest, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .webapp.server import serve

    serve(host=args.host, port=args.port)
    return 0


def cmd_download_model(args: argparse.Namespace) -> int:
    recognizer = get_default_recognizer()
    recognizer.healthcheck()
    print(f"model ready: {recognizer.model_id} runtime={recognizer.runtime}")
    # Warm a tiny inference so the first user document is not a cold start.
    recognize_text("Plaintiff John Smith signed with Acme Holdings Ltd.", recognizer=recognizer)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="legal-document-redactor",
        description="Non-LLM Chinese/English legal document redaction workbench",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    recognize = sub.add_parser("recognize", help="识别候选并输出 JSON")
    recognize.add_argument("input")
    recognize.add_argument("--dictionary")
    recognize.add_argument("--preset", choices=sorted(PRESETS))
    recognize.add_argument("--rules-only", action="store_true")
    recognize.set_defaults(func=cmd_recognize)

    redact = sub.add_parser("redact", help="识别、确认并导出脱敏件")
    redact.add_argument("input")
    redact.add_argument("--output", required=True)
    redact.add_argument("--mapping", required=True)
    redact.add_argument("--password", required=True)
    redact.add_argument("--dictionary")
    redact.add_argument("--preset", choices=sorted(PRESETS))
    redact.add_argument("--mode", default="marked_alias", choices=[m.value for m in ReplacementMode])
    redact.add_argument("--auto-confirm", action="store_true")
    redact.add_argument("--irreversible", action="store_true")
    redact.add_argument("--rules-only", action="store_true")
    redact.set_defaults(func=cmd_redact)

    restore = sub.add_parser("restore", help="使用映射表还原")
    restore.add_argument("input")
    restore.add_argument("--mapping", required=True)
    restore.add_argument("--output", required=True)
    restore.add_argument("--password", required=True)
    restore.set_defaults(func=cmd_restore)

    workspace = sub.add_parser("workspace", help="批量处理并共享假名词典")
    workspace.add_argument("inputs", nargs="+")
    workspace.add_argument("--workspace", required=True)
    workspace.add_argument("--password", required=True)
    workspace.add_argument("--dictionary")
    workspace.add_argument("--preset", choices=sorted(PRESETS))
    workspace.add_argument("--irreversible", action="store_true")
    workspace.add_argument("--rules-only", action="store_true")
    workspace.set_defaults(func=cmd_workspace)

    serve = sub.add_parser("serve", help="启动本地 Web 复核工作台")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.set_defaults(func=cmd_serve)

    download = sub.add_parser("download-model", help="下载并加载本地 NER 模型")
    download.set_defaults(func=cmd_download_model)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
