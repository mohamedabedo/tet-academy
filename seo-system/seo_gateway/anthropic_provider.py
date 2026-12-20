"""Anthropic Messages API provider: the only module in the codebase that imports an
LLM SDK. It sends exactly what the gateway decided (model, system blocks with cache
breakpoints, max_tokens, effort, JSON-schema output) and reports usage back.

Not sent, on purpose: temperature (current models reject non-default sampling; D-065)
and server-side refusal fallbacks (a fallback model would be billed at a price the
gateway's cost cap did not check; a refusal fails closed instead; D-066).
"""
from __future__ import annotations

import anthropic

from seo_gateway.providers import ProviderError, ProviderRequest, ProviderResult


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, timeout: float = 120.0, max_retries: int = 2):
        # The SDK retries 408/409/429/5xx and connection errors itself (max_retries).
        self.client = anthropic.Anthropic(api_key=api_key, timeout=timeout,
                                          max_retries=max_retries)

    def complete(self, req: ProviderRequest) -> ProviderResult:
        system = [{"type": "text", "text": text,
                   **({"cache_control": {"type": "ephemeral"}} if cache else {})}
                  for text, cache in req.system]
        output_config: dict = {"format": {"type": "json_schema", "schema": req.output_schema}}
        if req.effort:
            output_config["effort"] = req.effort
        try:
            r = self.client.messages.create(model=req.model, max_tokens=req.max_tokens,
                                            system=system, messages=req.messages,
                                            output_config=output_config)
        except anthropic.AuthenticationError as e:
            raise ProviderError("provider_auth", _msg(e), retryable=False) from e
        except anthropic.PermissionDeniedError as e:
            raise ProviderError("provider_auth", _msg(e), retryable=False) from e
        except anthropic.BadRequestError as e:
            raise ProviderError("provider_bad_request", _msg(e), retryable=False) from e
        except anthropic.RateLimitError as e:
            raise ProviderError("provider_unavailable", _msg(e), retryable=True) from e
        except anthropic.APIStatusError as e:
            raise ProviderError("provider_unavailable", _msg(e), retryable=e.status_code >= 500) from e
        except anthropic.APIConnectionError as e:
            raise ProviderError("provider_unavailable", f"connection: {e}", retryable=True) from e

        text = "".join(b.text for b in r.content if b.type == "text")
        u = r.usage
        return ProviderResult(text=text, input_tokens=u.input_tokens or 0,
                              output_tokens=u.output_tokens or 0,
                              cache_read_tokens=u.cache_read_input_tokens or 0,
                              cache_write_tokens=u.cache_creation_input_tokens or 0,
                              stop_reason=r.stop_reason or "", model=r.model, request_id=r.id)


def _msg(e: anthropic.APIStatusError) -> str:
    return f"{e.status_code}: {getattr(e, 'message', str(e))}"[:500]
