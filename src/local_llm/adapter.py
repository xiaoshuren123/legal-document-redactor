# -*- coding: utf-8 -*-
"""Local LLM adapters: llama.cpp GGUF, Ollama, and OpenAI-compatible servers."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Protocol
from urllib import error, request


EXTRACTION_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "quote": {"type": "string"},
                    "category": {"type": "string"},
                    "canonical_entity": {"type": "string"},
                    "context_left": {"type": "string"},
                    "context_right": {"type": "string"},
                },
                "required": ["quote", "category"],
            },
        }
    },
    "required": ["entities"],
}


DEFAULT_GGUF_CANDIDATES = (
    Path("models/qwen2.5-3b-instruct-q4_k_m.gguf"),
    Path("models/qwen2.5-1.5b-instruct-q4_k_m.gguf"),
    Path("models/qwen3-8b-instruct-q4_k_m.gguf"),
    Path("models/qwen2.5-7b-instruct-q4_k_m.gguf"),
    Path("models/qwen3-14b-instruct-q4_k_m.gguf"),
    Path("models/qwen2.5-14b-instruct-q4_k_m.gguf"),
    Path("/workspace/models/qwen2.5-3b-instruct-q4_k_m.gguf"),
)


class ChatModel(Protocol):
    def complete(self, system: str, user: str, *, max_tokens: int = 512) -> str: ...

    @property
    def name(self) -> str: ...


@dataclass
class AdapterInfo:
    backend: str
    model: str
    detail: str = ""


class LocalLLMAdapter:
    """Thin wrapper that never sends document text to a remote cloud API."""

    def __init__(self, model: ChatModel, info: AdapterInfo):
        self._model = model
        self.info = info

    @property
    def name(self) -> str:
        return self.info.model

    def complete(self, system: str, user: str, *, max_tokens: int = 512) -> str:
        return self._model.complete(system, user, max_tokens=max_tokens)


class LlamaCppModel:
    def __init__(self, model_path: str, *, n_ctx: int = 2048, n_threads: int | None = None):
        from llama_cpp import Llama

        threads = n_threads or max(1, min(2, os.cpu_count() or 2))
        self._path = model_path
        self._llm = Llama(
            model_path=model_path,
            n_ctx=n_ctx,
            n_threads=threads,
            n_gpu_layers=0,
            verbose=False,
        )

    @property
    def name(self) -> str:
        return Path(self._path).name

    def complete(self, system: str, user: str, *, max_tokens: int = 512) -> str:
        kwargs = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.0,
            "max_tokens": min(max_tokens, 192),
            "stop": ["\n\n", "SOURCE:"],
        }
        # Prefer JSON-object constrained decoding when the backend supports it.
        try:
            result = self._llm.create_chat_completion(
                **kwargs,
                response_format={"type": "json_object"},
            )
        except TypeError:
            result = self._llm.create_chat_completion(**kwargs)
        return result["choices"][0]["message"]["content"] or ""


class HttpChatModel:
    """Ollama or any local OpenAI-compatible chat server bound to localhost."""

    def __init__(self, base_url: str, model: str, *, api_key: str = "local", timeout: int = 120):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        host = self.base_url.split("://", 1)[-1].split("/", 1)[0].split(":")[0]
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("本地 LLM 适配器只允许连接 127.0.0.1 / localhost。")

    @property
    def name(self) -> str:
        return self.model

    def complete(self, system: str, user: str, *, max_tokens: int = 512) -> str:
        body = self._post_chat(system, user, max_tokens=max_tokens, constrained=True)
        return body["choices"][0]["message"]["content"] or ""

    def _post_chat(self, system: str, user: str, *, max_tokens: int, constrained: bool) -> dict:
        payload_obj = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if constrained:
            payload_obj["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "legal_entities", "schema": EXTRACTION_JSON_SCHEMA, "strict": True},
            }
        payload = json.dumps(payload_obj).encode("utf-8")
        req = request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except error.HTTPError:
            if constrained:
                return self._post_chat(system, user, max_tokens=max_tokens, constrained=False)
            raise
        except error.URLError as exc:
            raise RuntimeError(f"本地模型服务不可用：{exc}") from exc


class ScriptedModel:
    """Deterministic stand-in used by unit tests. Never used for acceptance metrics."""

    def __init__(self, responses: list[str] | None = None, default: str = '{"entities":[]}'):
        self._responses = list(responses or [])
        self._default = default
        self.calls: list[str] = []

    @property
    def name(self) -> str:
        return "scripted-local-llm"

    def complete(self, system: str, user: str, *, max_tokens: int = 512) -> str:
        self.calls.append(user)
        if self._responses:
            return self._responses.pop(0)
        return self._default


_DEFAULT: LocalLLMAdapter | None = None


def resolve_gguf_path() -> Path | None:
    env = os.environ.get("LEGAL_REDACTOR_GGUF")
    if env and Path(env).is_file():
        return Path(env)
    try:
        from ..platform.profiles import active_profile

        profile_candidates = tuple(Path(item) for item in active_profile().gguf_candidates)
    except Exception:
        profile_candidates = ()
    for candidate in (*profile_candidates, *DEFAULT_GGUF_CANDIDATES):
        if candidate.is_file():
            return candidate
        rooted = Path("/workspace") / candidate
        if rooted.is_file():
            return rooted
    return None


def build_adapter() -> LocalLLMAdapter:
    backend = os.environ.get("LEGAL_REDACTOR_LLM_BACKEND", "auto").lower()
    if backend in {"ollama", "openai", "http"} or os.environ.get("LEGAL_REDACTOR_OPENAI_BASE"):
        base = os.environ.get("LEGAL_REDACTOR_OPENAI_BASE", "http://127.0.0.1:11434")
        default_tag = "qwen2.5:3b"
        try:
            from ..platform.profiles import active_profile

            default_tag = active_profile().ollama_tag
        except Exception:
            pass
        model = os.environ.get("LEGAL_REDACTOR_OPENAI_MODEL", default_tag)
        http = HttpChatModel(base, model)
        return LocalLLMAdapter(http, AdapterInfo(backend="openai-compatible", model=model, detail=base))

    gguf = resolve_gguf_path()
    if gguf is not None and backend in {"auto", "llama", "llama.cpp", "gguf"}:
        model = LlamaCppModel(str(gguf))
        return LocalLLMAdapter(
            model,
            AdapterInfo(backend="llama.cpp", model=gguf.name, detail=str(gguf)),
        )
    raise RuntimeError(
        "未找到本地 GGUF 模型。请设置 LEGAL_REDACTOR_GGUF，或启动本机 Ollama / OpenAI 兼容服务。"
    )


def build_adapter_for_slot(language: str) -> LocalLLMAdapter:
    """Load the language slot. CI may point both slots at the same GGUF."""
    env_key = "LEGAL_LLM_EN_GGUF" if language == "en" else "LEGAL_LLM_ZH_GGUF"
    slot_path = os.environ.get(env_key)
    if slot_path and Path(slot_path).is_file():
        model = LlamaCppModel(slot_path)
        return LocalLLMAdapter(model, AdapterInfo(backend="llama.cpp", model=Path(slot_path).name, detail=slot_path))
    ollama_key = "LEGAL_LLM_EN_MODEL" if language == "en" else "LEGAL_LLM_ZH_MODEL"
    slot_base_key = "LEGAL_LLM_EN_BASE" if language == "en" else "LEGAL_LLM_ZH_BASE"
    backend = os.environ.get("LEGAL_REDACTOR_LLM_BACKEND", "").lower()
    if backend in {"ollama", "openai", "http", "llama-server", "llamacpp"} or os.environ.get(slot_base_key):
        default_base = "http://127.0.0.1:8082" if language == "en" else "http://127.0.0.1:8081"
        if backend in {"ollama"}:
            default_base = os.environ.get("LEGAL_REDACTOR_OPENAI_BASE", "http://127.0.0.1:11434")
        base = os.environ.get(slot_base_key) or os.environ.get("LEGAL_REDACTOR_OPENAI_BASE", default_base)
        default = "gemma-4-12b" if language == "en" else "qwen3.5-9b"
        if os.uname().sysname != "Darwin":
            default = "qwen2.5:3b"
        model = os.environ.get(ollama_key, default)
        http = HttpChatModel(base, model)
        return LocalLLMAdapter(http, AdapterInfo(backend="openai-compatible", model=model, detail=base))
    return build_adapter()


def get_default_adapter() -> LocalLLMAdapter:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = build_adapter()
    return _DEFAULT


def reset_default_adapter() -> None:
    global _DEFAULT
    _DEFAULT = None
