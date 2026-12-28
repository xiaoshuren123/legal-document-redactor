"""Document-only adapter for an explicitly configured resident llama-server."""
from http.client import HTTPConnection
import json
import os
import re

from ...local_llm.categories import ALLOWED_CATEGORIES


_FIELDS = {
    "quote": {"type": "string"},
    "category": {"enum": sorted(ALLOWED_CATEGORIES)},
    "canonical_entity": {"type": "string"},
    "context_left": {"type": "string"},
    "context_right": {"type": "string"},
}
_SCHEMA = {
    "type": "object", "required": ["entities"], "additionalProperties": False,
    "properties": {"entities": {"type": "array", "items": {
        "type": "object", "properties": _FIELDS, "required": ["quote", "category"],
        "additionalProperties": False,
    }}},
}
_MAX_RESPONSE = 256 << 10


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("ambiguous response")
    return obj


class ReviewLLM:
    def __init__(self, language: str):
        if language not in ("zh", "en"):
            raise ValueError("unsupported language")
        prefix = f"LEGAL_REVIEW_LLM_{language.upper()}"
        url = os.environ.get(prefix + "_URL", "")
        model = os.environ.get(prefix + "_MODEL", "")
        match = re.fullmatch(r"http://(127\.0\.0\.1|\[::1\]):([1-9][0-9]{0,4})(?:/v1)?/?", url)
        if (not match or int(match[2]) > 65535
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", model)):
            raise ValueError("resident model unavailable")
        self.host = match[1].strip("[]")
        self.port = int(match[2])
        self.name = model
        self.slot = "llm:zh-core" if language == "zh" else "llm:en-translate"

    def complete(self, system: str, user: str, *, max_tokens: int = 512) -> str:
        request = json.dumps({
            "model": self.name, "temperature": 0, "max_tokens": max_tokens, "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "review_entities", "strict": True, "schema": _SCHEMA,
            }},
        }).encode()
        # Direct numeric loopback socket. No ambient proxy, redirect handler,
        # automatic model loading, or retry against another backend.
        conn = HTTPConnection(self.host, self.port, timeout=90)
        try:
            conn.request("POST", "/v1/chat/completions", request, {"Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise ValueError("resident model unavailable")
            size = response.length
            raw = response.read(_MAX_RESPONSE + 1)
            if len(raw) > _MAX_RESPONSE or (size is not None and len(raw) != size):
                raise ValueError("invalid response size")
        finally:
            conn.close()

        body = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if (body.get("model") != self.name or body.get("error") or body.get("truncated")
                or type(body.get("choices")) is not list or len(body["choices"]) != 1):
            raise ValueError("invalid completion")
        choice = body["choices"][0]
        message = choice["message"]
        content = message["content"]
        if (choice.get("finish_reason") != "stop" or choice.get("truncated")
                or message.get("role") != "assistant" or message.get("refusal")
                or message.get("tool_calls") or type(content) is not str):
            raise ValueError("incomplete completion")
        # The general extractor accepts loose output. Reject malformed schema
        # here, before it could be interpreted as a successful empty detection.
        decoded = json.loads(content, object_pairs_hook=_unique)
        if decoded.keys() != {"entities"} or type(decoded["entities"]) is not list:
            raise ValueError("invalid entities")
        for entity in decoded["entities"]:
            if (not entity.keys() <= _FIELDS.keys() or not all(type(v) is str for v in entity.values())
                    or not entity["quote"].strip() or entity["category"] not in ALLOWED_CATEGORIES):
                raise ValueError("invalid entity")
        return content
