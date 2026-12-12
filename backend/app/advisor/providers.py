"""LLM provider adapters. No training, no fine-tuning: we call a pre-trained model through its API.

Provider-neutral message format used by the service:
  {"role": "user", "content": str}
  {"role": "assistant", "content": str, "tool_calls": [{"id", "name", "args"}]}
  {"role": "tool", "tool_call_id": str, "name": str, "content": str}

Choose the provider in .env (LGOS_LLM_PROVIDER). The API key never leaves the backend.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.config import Settings


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens_in: int | None = None
    tokens_out: int | None = None


class ProviderError(RuntimeError):
    pass


class Provider(Protocol):
    name: str
    model: str

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse: ...


class OpenAICompatible:
    """OpenAI Chat Completions format: OpenAI, Azure OpenAI (compatible endpoint), vLLM, Ollama, LM Studio, etc."""

    name = "openai_compatible"

    def __init__(self, s: Settings, client: httpx.Client | None = None):
        self.base = s.llm_base_url.rstrip("/")
        self.model = s.llm_model
        self.key = s.llm_api_key
        self.client = client or httpx.Client(timeout=s.llm_timeout_seconds)

    def _messages(self, system: str, messages: list[dict]) -> list[dict]:
        out = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "assistant" and m.get("tool_calls"):
                out.append({"role": "assistant", "content": m.get("content") or None, "tool_calls": [
                    {"id": c["id"], "type": "function",
                     "function": {"name": c["name"], "arguments": json.dumps(c["args"], ensure_ascii=False)}}
                    for c in m["tool_calls"]]})
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        return out

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        body = {"model": self.model, "messages": self._messages(system, messages), "temperature": 0.2}
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                               "parameters": t["parameters"]}} for t in tools]
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        try:
            r = self.client.post(f"{self.base}/chat/completions", json=body, headers=headers)
        except httpx.HTTPError as e:
            raise ProviderError(f"model endpoint unreachable: {e}") from e
        if r.status_code >= 400:
            raise ProviderError(f"model endpoint returned {r.status_code}: {r.text[:300]}")
        data = r.json()
        msg = data["choices"][0]["message"]
        calls = []
        for c in msg.get("tool_calls") or []:
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {"_invalid_json": c["function"].get("arguments")}
            calls.append(ToolCall(id=c["id"], name=c["function"]["name"], args=args))
        usage = data.get("usage") or {}
        return LLMResponse(text=msg.get("content") or "", tool_calls=calls,
                           tokens_in=usage.get("prompt_tokens"), tokens_out=usage.get("completion_tokens"))


class Anthropic:
    """Anthropic Messages API."""

    name = "anthropic"

    def __init__(self, s: Settings, client: httpx.Client | None = None):
        base = s.llm_base_url.rstrip("/")
        self.base = base if "anthropic" in base or "localhost" in base else "https://api.anthropic.com/v1"
        self.model = s.llm_model
        self.key = s.llm_api_key
        self.client = client or httpx.Client(timeout=s.llm_timeout_seconds)

    def _messages(self, messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m["role"] == "assistant":
                blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
                blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]}
                           for c in m.get("tool_calls") or []]
                out.append({"role": "assistant", "content": blocks})
            elif m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                    out[-1]["content"].append(block)
                else:
                    out.append({"role": "user", "content": [block]})
            else:
                out.append({"role": "user", "content": m["content"]})
        return out

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        body = {"model": self.model, "max_tokens": 4096, "system": system, "messages": self._messages(messages),
                "temperature": 0.2}
        if tools:
            body["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                             for t in tools]
        try:
            r = self.client.post(f"{self.base}/messages", json=body,
                                 headers={"x-api-key": self.key, "anthropic-version": "2023-06-01"})
        except httpx.HTTPError as e:
            raise ProviderError(f"model endpoint unreachable: {e}") from e
        if r.status_code >= 400:
            raise ProviderError(f"model endpoint returned {r.status_code}: {r.text[:300]}")
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        calls = [ToolCall(id=b["id"], name=b["name"], args=b.get("input") or {})
                 for b in data.get("content", []) if b.get("type") == "tool_use"]
        usage = data.get("usage") or {}
        return LLMResponse(text=text, tool_calls=calls, tokens_in=usage.get("input_tokens"),
                           tokens_out=usage.get("output_tokens"))


class Scripted:
    """Deterministic provider for tests and offline demos: replays a list of responses."""

    name = "scripted"
    model = "scripted"

    def __init__(self, responses: list[LLMResponse]):
        self.responses = list(responses)
        self.seen: list[dict] = []

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        self.seen.append({"system": system, "messages": [dict(m) for m in messages], "tools": [t["name"] for t in tools]})
        if not self.responses:
            return LLMResponse(text="(no more scripted responses)")
        return self.responses.pop(0)


_override: Provider | None = None


def set_provider_override(p: Provider | None) -> None:
    """Tests and offline demos inject a provider here."""
    global _override
    _override = p


def get_provider(s: Settings) -> Provider | None:
    if _override is not None:
        return _override
    if s.llm_provider == "openai_compatible" and s.llm_model:
        return OpenAICompatible(s)
    if s.llm_provider == "anthropic" and s.llm_model and s.llm_api_key:
        return Anthropic(s)
    return None
