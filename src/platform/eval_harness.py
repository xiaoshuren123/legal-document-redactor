# -*- coding: utf-8 -*-
"""Shared PASS/FAIL go-live gate harness for every capability."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Callable

from .spec import BaseCapability, EvalGateResult


GateFn = Callable[[dict], tuple[bool, dict]]


@dataclass
class GateHarness:
    capability: BaseCapability
    extra_gates: dict[str, GateFn] = field(default_factory=dict)

    def run(self, context: dict | None = None) -> EvalGateResult:
        context = dict(context or {})
        declared = self.capability.eval_gates(context)
        gates = dict(declared.gates)
        metrics = dict(declared.metrics)
        notes = list(declared.notes)
        failed = declared.verdict != "PASS"
        for name, gate in self.extra_gates.items():
            ok, detail = gate(context)
            gates[name] = {"pass": ok, **detail}
            if not ok:
                failed = True
        result = EvalGateResult(
            capability_id=self.capability.spec().capability_id,
            verdict="FAIL" if failed else "PASS",
            gates=gates,
            metrics=metrics,
            notes=tuple(notes),
        )
        return result

    def write_report(self, result: EvalGateResult, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return target
