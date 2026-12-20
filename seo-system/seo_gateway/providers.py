"""Model providers behind the gateway.

The gateway talks to a Provider; it never imports an LLM SDK itself. The only module
that does is seo_gateway.anthropic_provider, loaded lazily by `from_env`, so tests,
the API and the pipeline library run with no SDK and no key (D-033).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Callable, Protocol


@dataclass(frozen=True)
class ProviderRequest:
    model: str
    system: list[tuple[str, bool]]        # (text, cache breakpoint after this block)
    messages: list[dict]                  # [{"role": "user"|"assistant", "content": str}]
    max_tokens: int
    output_schema: dict
    effort: str | None = None


@dataclass(frozen=True)
class ProviderResult:
    text: str
    input_tokens: int                     # uncached input
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    stop_reason: str = "end_turn"
    model: str = ""
    request_id: str = ""


class ProviderError(Exception):
    """A provider call that produced no usable response (network, 4xx/5xx)."""

    def __init__(self, code: str, detail: str, retryable: bool):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.retryable = code, detail, retryable


class Provider(Protocol):
    name: str

    def complete(self, req: ProviderRequest) -> ProviderResult: ...


@dataclass
class FakeProvider:
    """Scripted provider for tests and offline demos. Each reply is a dict that becomes
    the JSON text, a raw string, a ProviderResult, an Exception to raise, or a callable
    (request) -> any of those. Records every request it receives."""
    replies: list = field(default_factory=list)
    output_tokens: int = 400
    name: str = "fake"
    requests: list[ProviderRequest] = field(default_factory=list)

    def complete(self, req: ProviderRequest) -> ProviderResult:
        self.requests.append(req)
        if not self.replies:
            raise AssertionError("FakeProvider ran out of scripted replies")
        reply = self.replies.pop(0)
        if callable(reply) and not isinstance(reply, type):
            reply = reply(req)
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, ProviderResult):
            return reply
        text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        chars = sum(len(t) for t, _ in req.system) + sum(len(m["content"]) for m in req.messages)
        return ProviderResult(text=text, input_tokens=chars // 3, output_tokens=self.output_tokens,
                              model=req.model, request_id=f"fake-{len(self.requests)}")


def from_env(env: dict | None = None) -> Provider | None:
    """The configured provider, or None when no key is set (model steps are then
    skipped and say so). Only this process reads the key."""
    env = os.environ if env is None else env
    key = (env.get("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        return None
    from seo_gateway.anthropic_provider import AnthropicProvider   # lazy: SDK only here
    return AnthropicProvider(api_key=key,
                             timeout=float(env.get("MODEL_TIMEOUT_S", "120")),
                             max_retries=int(env.get("MODEL_MAX_RETRIES", "2")))


ProviderFactory = Callable[[], "Provider | None"]
