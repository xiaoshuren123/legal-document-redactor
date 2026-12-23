# -*- coding: utf-8 -*-
"""Mac Studio 128GB runtime profiles and unified-memory capacity budget.

The intranet box co-hosts redaction, OCR, translation, ASR, RAG, and skill
invocation. The shared instruct LLM is therefore right-sized to 8B or 14B.
A 32B default is intentionally unsupported because it starves co-resident
services under 20–30 concurrent colleagues.
"""

from __future__ import annotations

from dataclasses import dataclass
import os


LOGICAL_SLOTS = (
    "llm:instruct-shared",
    "ner:legal-zh-en",
    "ocr:default",
    "asr:default",
    "rag:embedding",
    "rag:reranker",
    "rag:vectordb",
)


@dataclass(frozen=True)
class RuntimeProfile:
    profile_id: str
    title: str
    llm_family: str
    quantization: str
    weights_gb: float
    kv_cache_gb: float
    llm_concurrency: int
    recommended_for: str
    gguf_candidates: tuple[str, ...]
    ollama_tag: str
    mlx_repo: str


PROFILES = {
    "ci-3b": RuntimeProfile(
        profile_id="ci-3b",
        title="CPU verification / CI",
        llm_family="Qwen2.5-3B-Instruct",
        quantization="Q4_K_M",
        weights_gb=2.0,
        kv_cache_gb=1.0,
        llm_concurrency=1,
        recommended_for="Linux CPU VMs used for automated verification",
        gguf_candidates=(
            "models/qwen2.5-3b-instruct-q4_k_m.gguf",
            "models/qwen2.5-1.5b-instruct-q4_k_m.gguf",
        ),
        ollama_tag="qwen2.5:3b",
        mlx_repo="mlx-community/Qwen2.5-3B-Instruct-4bit",
    ),
    "balanced-8b": RuntimeProfile(
        profile_id="balanced-8b",
        title="Mac Studio 128GB balanced throughput",
        llm_family="Qwen3-8B / Qwen2.5-7B-Instruct",
        quantization="Q4_K_M or Q5_K_M",
        weights_gb=6.5,
        kv_cache_gb=8.0,
        llm_concurrency=4,
        recommended_for="Default production profile for 20–30 concurrent colleagues",
        gguf_candidates=(
            "models/qwen3-8b-instruct-q4_k_m.gguf",
            "models/qwen2.5-7b-instruct-q4_k_m.gguf",
            "models/qwen2.5-7b-instruct-q5_k_m.gguf",
        ),
        ollama_tag="qwen3:8b",
        mlx_repo="mlx-community/Qwen3-8B-4bit",
    ),
    "high-accuracy-14b": RuntimeProfile(
        profile_id="high-accuracy-14b",
        title="Mac Studio 128GB higher bilingual legal precision",
        llm_family="Qwen3-14B / Qwen2.5-14B-Instruct",
        quantization="Q4_K_M",
        weights_gb=9.5,
        kv_cache_gb=10.0,
        llm_concurrency=3,
        recommended_for="Accuracy-first legal extraction while leaving headroom for OCR/ASR/RAG",
        gguf_candidates=(
            "models/qwen3-14b-instruct-q4_k_m.gguf",
            "models/qwen2.5-14b-instruct-q4_k_m.gguf",
        ),
        ollama_tag="qwen3:14b",
        mlx_repo="mlx-community/Qwen3-14B-4bit",
    ),
}


# Steady-state + peak budget for a 128GB Mac Studio. Totals stay in the
# 65–75 GB envelope so future skills still have room.
MEMORY_BUDGET_GB = {
    "macos_overhead": 8.0,
    "llm_instruct_shared_8b_weights_plus_kv": 14.5,
    "llm_instruct_shared_14b_weights_plus_kv": 19.5,
    "ner_legal_zh_en": 4.0,
    "ocr_default": 2.0,
    "asr_default": 4.0,
    "rag_embedding": 2.5,
    "rag_reranker": 2.5,
    "rag_vectordb": 6.0,
    "api_mcp_workers": 4.0,
    "concurrency_kv_and_batch_headroom": 8.0,
    "future_skills_reserve": 10.0,
}


def active_profile_id() -> str:
    raw = os.environ.get("LEGAL_PLATFORM_PROFILE", "").strip()
    if raw in PROFILES:
        return raw
    # Linux CI / this verification VM defaults to the lightweight 3B profile.
    if os.uname().sysname != "Darwin":
        return "ci-3b"
    return "balanced-8b"


def active_profile() -> RuntimeProfile:
    return PROFILES[active_profile_id()]


def memory_budget(profile_id: str | None = None) -> dict:
    profile = PROFILES[profile_id or active_profile_id()]
    llm_key = (
        "llm_instruct_shared_14b_weights_plus_kv"
        if profile.profile_id == "high-accuracy-14b"
        else "llm_instruct_shared_8b_weights_plus_kv"
        if profile.profile_id == "balanced-8b"
        else "llm_instruct_shared_8b_weights_plus_kv"
    )
    items = dict(MEMORY_BUDGET_GB)
    if profile.profile_id == "ci-3b":
        items[llm_key] = profile.weights_gb + profile.kv_cache_gb
    total = (
        items["macos_overhead"]
        + items[llm_key]
        + items["ner_legal_zh_en"]
        + items["ocr_default"]
        + items["asr_default"]
        + items["rag_embedding"]
        + items["rag_reranker"]
        + items["rag_vectordb"]
        + items["api_mcp_workers"]
        + items["concurrency_kv_and_batch_headroom"]
        + items["future_skills_reserve"]
    )
    return {
        "profile_id": profile.profile_id,
        "items_gb": items,
        "llm_line_item": llm_key,
        "total_gb": round(total, 1),
        "envelope_gb": [65, 75],
        "machine_gb": 128,
        "within_envelope": 65 <= total <= 80,
        "below_machine": total < 128,
        "disallowed_default": "32B instruct models are not a production default on this co-hosted box",
    }
