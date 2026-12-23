# -*- coding: utf-8 -*-
"""Command-line interface for the Track B local-LLM redaction workbench."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .dictionaries import DictionarySet, load_dictionaries, save_dictionaries
from .local_llm.adapter import get_default_adapter
from .pipeline import detect_document, export_detected, restore_any
from .presets import PRESETS, get_preset
from .workspace import Workspace, process_workspace, restore_workspace_file


def _print(data) -> None:
    json.dump(data, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def cmd_detect(args) -> int:
    adapter = get_default_adapter() if args.llm else None
    dictionaries = load_dictionaries(args.dict) if args.dict else DictionarySet()
    result = detect_document(
        args.input,
        use_llm=args.llm,
        adapter=adapter,
        dictionaries=dictionaries,
        preset=get_preset(args.preset),
    )
    _print({
        "file": args.input,
        "languages": result.languages,
        "model": result.llm_model,
        "llm_latency_s": round(result.llm_latency_s, 3),
        "entities": [
            {
                "id": item.id,
                "text": item.text,
                "category": item.category,
                "start": item.location.start,
                "end": item.location.end,
                "block": item.location.block_id,
                "sources": list(item.sources),
                "origin": item.origin,
            }
            for item in result.session.occurrences
        ],
    })
    return 0


def cmd_redact(args) -> int:
    adapter = get_default_adapter() if args.llm else None
    dictionaries = load_dictionaries(args.dict) if args.dict else DictionarySet()
    preset = get_preset(args.preset)
    detection = detect_document(
        args.input,
        use_llm=args.llm,
        adapter=adapter,
        dictionaries=dictionaries,
        preset=preset,
    )
    result = export_detected(
        detection,
        output_path=args.output,
        mapping_path=args.mapping,
        password=args.password,
        preset=preset,
        auto_confirm=True,
    )
    _print(result)
    return 0 if not result["residual"] else 2


def cmd_restore(args) -> int:
    output = restore_any(
        masked_path=args.input,
        mapping_path=args.mapping,
        output_path=args.output,
        password=args.password,
    )
    _print({"restored": str(output)})
    return 0


def cmd_workspace(args) -> int:
    adapter = get_default_adapter() if args.llm else None
    workspace = Workspace(
        root=Path(args.workspace),
        password=args.password,
        preset_name=args.preset,
        dictionaries=load_dictionaries(args.dict) if args.dict else DictionarySet(),
    )
    result = process_workspace(workspace, args.inputs, use_llm=args.llm, adapter=adapter)
    _print(result)
    return 0


def cmd_workspace_restore(args) -> int:
    workspace = Workspace(root=Path(args.workspace), password=args.password)
    output = restore_workspace_file(workspace, args.input, args.output)
    _print({"restored": str(output)})
    return 0


def cmd_dict(args) -> int:
    dictionaries = load_dictionaries(args.path) if Path(args.path).exists() else DictionarySet()
    if args.action == "list":
        _print(dictionaries.to_dict())
        return 0
    if args.action == "add-white":
        dictionaries.whitelist.add(args.value)
    elif args.action == "add-black":
        dictionaries.blacklist.add(args.value)
    elif args.action == "add-custom":
        dictionaries.custom[args.value] = args.category or "CUSTOM"
    save_dictionaries(args.path, dictionaries)
    _print(dictionaries.to_dict())
    return 0


def cmd_serve(args) -> int:
    from .webapp import serve

    serve(host=args.host, port=args.port)
    return 0


def cmd_presets(_args) -> int:
    _print({name: preset.description for name, preset in PRESETS.items()})
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Legal Document Redactor — Track B local LLM workbench")
    sub = parser.add_subparsers(dest="command", required=True)

    detect = sub.add_parser("detect", help="Detect sensitive entities")
    detect.add_argument("input")
    detect.add_argument("--llm", action=argparse.BooleanOptionalAction, default=True)
    detect.add_argument("--preset", default="ai_review")
    detect.add_argument("--dict")
    detect.set_defaults(func=cmd_detect)

    redact = sub.add_parser("redact", help="Detect, confirm, and export a redacted file")
    redact.add_argument("input")
    redact.add_argument("-o", "--output", required=True)
    redact.add_argument("-m", "--mapping", required=True)
    redact.add_argument("-p", "--password", required=True)
    redact.add_argument("--llm", action=argparse.BooleanOptionalAction, default=True)
    redact.add_argument("--preset", default="ai_review")
    redact.add_argument("--dict")
    redact.set_defaults(func=cmd_redact)

    restore = sub.add_parser("restore", help="Restore a redacted file")
    restore.add_argument("input")
    restore.add_argument("-m", "--mapping", required=True)
    restore.add_argument("-o", "--output", required=True)
    restore.add_argument("-p", "--password", required=True)
    restore.set_defaults(func=cmd_restore)

    workspace = sub.add_parser("workspace", help="Batch-process files with a shared alias dictionary")
    workspace.add_argument("inputs", nargs="+")
    workspace.add_argument("--workspace", required=True)
    workspace.add_argument("-p", "--password", required=True)
    workspace.add_argument("--llm", action=argparse.BooleanOptionalAction, default=True)
    workspace.add_argument("--preset", default="ai_review")
    workspace.add_argument("--dict")
    workspace.set_defaults(func=cmd_workspace)

    wrestore = sub.add_parser("workspace-restore", help="Restore one workspace output")
    wrestore.add_argument("input")
    wrestore.add_argument("--workspace", required=True)
    wrestore.add_argument("-o", "--output", required=True)
    wrestore.add_argument("-p", "--password", required=True)
    wrestore.set_defaults(func=cmd_workspace_restore)

    dictionary = sub.add_parser("dict", help="Manage whitelist/blacklist/custom dictionaries")
    dictionary.add_argument("action", choices=["list", "add-white", "add-black", "add-custom"])
    dictionary.add_argument("--path", required=True)
    dictionary.add_argument("--value")
    dictionary.add_argument("--category")
    dictionary.set_defaults(func=cmd_dict)

    serve = sub.add_parser("serve", help="Start the local review workbench")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.set_defaults(func=cmd_serve)

    presets = sub.add_parser("presets", help="List redaction presets")
    presets.set_defaults(func=cmd_presets)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
