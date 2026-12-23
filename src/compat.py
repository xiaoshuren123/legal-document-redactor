# -*- coding: utf-8 -*-
"""Runtime compatibility shims for local CPU inference stacks."""

from __future__ import annotations


def apply_torch_jit_shim() -> None:
    """Restore ``torch.jit.script`` on Torch 2.16+ for transformers Deberta imports."""
    try:
        import torch
    except ImportError:
        return
    jit = getattr(torch, "jit", None)
    if jit is None or hasattr(jit, "script"):
        return
    script_fn = getattr(getattr(jit, "_script", None), "script", None)
    if callable(script_fn):
        jit.script = script_fn
