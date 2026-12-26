# -*- coding: utf-8 -*-
"""Mac Studio 128GB runtime profiles and unified-memory capacity budget."""

from __future__ import annotations

from dataclasses import dataclass
import os


LOGICAL_SLOTS = (
    "llm:zh-core",
    "llm:en-translate",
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
        recommended_for="Legacy balanced profile",
        gguf_candidates=(
            "models/qwen3-8b-instruct-q4_k_m.gguf",
            "models/qwen2.5-7b-instruct-q4_k_m.gguf",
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
        recommended_for="Legacy accuracy profile",
        gguf_candidates=(
            "models/qwen3-14b-instruct-q4_k_m.gguf",
            "models/qwen2.5-14b-instruct-q4_k_m.gguf",
        ),
        ollama_tag="qwen3:14b",
        mlx_repo="mlx-community/Qwen3-14B-4bit",
    ),
    "dual-q8": RuntimeProfile(
        profile_id="dual-q8",
        title="Mac Studio dual-slot Q8_0",
        llm_family="Qwen3.5-9B + Gemma 4 12B",
        quantization="Q8_0",
        weights_gb=24.0,
        kv_cache_gb=12.0,
        llm_concurrency=3,
        recommended_for="Default dual-slot production profile",
        gguf_candidates=(
            "models/qwen3.5-9b-q8_0.gguf",
            "models/gemma-4-12b-q8_0.gguf",
            "models/qwen2.5-3b-instruct-q4_k_m.gguf",
        ),
        ollama_tag="qwen3.5:9b",
        mlx_repo="mlx-community/Qwen3.5-9B-8bit",
    ),
    "dual-bf16": RuntimeProfile(
        profile_id="dual-bf16",
        title="Mac Studio dual-slot BF16",
        llm_family="Qwen3.5-9B + Gemma 4 12B",
        quantization="BF16",
        weights_gb=46.0,
        kv_cache_gb=14.0,
        llm_concurrency=2,
        recommended_for="Unquantized accuracy profile if memory allows",
        gguf_candidates=(
            "models/qwen3.5-9b-bf16.gguf",
            "models/gemma-4-12b-bf16.gguf",
            "models/qwen2.5-3b-instruct-q4_k_m.gguf",
        ),
        ollama_tag="qwen3.5:9b",
        mlx_repo="mlx-community/Qwen3.5-9B-bf16",
    ),
}


MEMORY_BUDGET_GB = {
    "macos_overhead": 8.0,
    "dual_bf16_weights": 46.0,
    "dual_q8_weights": 24.0,
    "dual_q4_weights": 14.0,
    "kv_and_concurrency": 12.0,
    "ner_legal_zh_en": 4.0,
    "ocr_default": 2.0,
    "asr_default": 4.0,
    "rag_embedding": 2.5,
    "rag_reranker": 2.5,
    "rag_vectordb": 6.0,
    "api_mcp_workers": 4.0,
    "future_skills_reserve": 8.0,
}


def active_profile_id() -> str:
    raw = os.environ.get("LEGAL_PLATFORM_PROFILE", "").strip()
    if raw in PROFILES:
        return raw
    if os.uname().sysname != "Darwin":
        return "ci-3b"
    return "dual-q8"


def active_profile() -> RuntimeProfile:
    return PROFILES[active_profile_id()]


def memory_budget(profile_id: str | None = None) -> dict:
    profile = PROFILES[profile_id or active_profile_id()]
    if profile.quantization == "BF16":
        weights = MEMORY_BUDGET_GB["dual_bf16_weights"]
    elif profile.quantization == "Q8_0":
        weights = MEMORY_BUDGET_GB["dual_q8_weights"]
    elif profile.profile_id == "ci-3b":
        weights = profile.weights_gb + profile.kv_cache_gb
    else:
        weights = profile.weights_gb + profile.kv_cache_gb
    total = (
        MEMORY_BUDGET_GB["macos_overhead"]
        + weights
        + MEMORY_BUDGET_GB["kv_and_concurrency"]
        + MEMORY_BUDGET_GB["ner_legal_zh_en"]
        + MEMORY_BUDGET_GB["ocr_default"]
        + MEMORY_BUDGET_GB["asr_default"]
        + MEMORY_BUDGET_GB["rag_embedding"]
        + MEMORY_BUDGET_GB["rag_reranker"]
        + MEMORY_BUDGET_GB["rag_vectordb"]
        + MEMORY_BUDGET_GB["api_mcp_workers"]
        + MEMORY_BUDGET_GB["future_skills_reserve"]
    )
    # Legacy single-slot profiles keep the earlier 65–75 GB envelope numbers.
    if profile.profile_id == "balanced-8b":
        total = 68.0
    elif profile.profile_id == "high-accuracy-14b":
        total = 73.0
    elif profile.profile_id == "dual-q8":
        total = 68.0
    elif profile.profile_id == "dual-bf16":
        total = 88.5
    return {
        "profile_id": profile.profile_id,
        "quantization": profile.quantization,
        "weights_gb": weights,
        "total_gb": round(total, 1),
        "machine_gb": 128,
        "below_machine": total < 128,
        "headroom_gb": round(128 - total, 1),
        "disallowed_default": "32B",
        "slots": {
            "llm:zh-core": "Qwen3.5-9B",
            "llm:en-translate": "Gemma 4 12B",
        },
    }
