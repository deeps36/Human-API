"""LLM providers behind one interface. Swap by configuration.

Only Claude ships today. Another provider (OpenAI, Gemini) is one class with the same
`complete_json` method; nothing else in the codebase changes.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol


class ProviderError(Exception):
    """The provider failed, refused, or returned no usable text."""


@dataclass(frozen=True)
class ProviderResponse:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    latency_ms: float


class LLMProvider(Protocol):
    name: str
    model: str

    def complete_json(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> ProviderResponse: ...


class ClaudeProvider:
    """Claude via the official SDK, with structured outputs constraining the JSON."""

    name = "claude"

    def __init__(
        self,
        model: str = "claude-opus-5-5",
        *,
        effort: str = "medium",
        max_tokens: int = 4096,
        client: Any = None,
    ) -> None:
        import anthropic

        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self._anthropic = anthropic
        self._client = client or anthropic.Anthropic()

    def complete_json(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> ProviderResponse:
        anthropic = self._anthropic
        started = time.perf_counter()
        try:
            response = self._client.beta.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={
                    "format": {"type": "json_schema", "schema": schema},
                    "effort": self.effort,
                },
                # On a safety decline, the API re-runs the request on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as exc:
            raise ProviderError("Claude authentication failed: check credentials") from exc
        except anthropic.RateLimitError as exc:
            raise ProviderError("Claude rate limit reached after retries") from exc
        except anthropic.APIStatusError as exc:
            raise ProviderError(f"Claude API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError("could not reach the Claude API") from exc

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None)
            raise ProviderError(f"Claude declined the request (category: {category})")
        if response.stop_reason == "max_tokens":
            raise ProviderError("Claude output was cut off at max_tokens")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise ProviderError("Claude returned no text block")
        return ProviderResponse(
            text=text,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            model=response.model,
            latency_ms=(time.perf_counter() - started) * 1000,
        )


class ScriptedProvider:
    """Returns canned responses in order. For tests and recorded evaluation runs."""

    name = "scripted"

    def __init__(self, responses: Iterable[str | Exception], model: str = "scripted") -> None:
        self.model = model
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def complete_json(
        self, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> ProviderResponse:
        self.calls.append({"system": system, "prompt": prompt, "schema": schema})
        if not self._responses:
            raise ProviderError("scripted provider has no responses left")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return ProviderResponse(
            item, input_tokens=100, output_tokens=50, model=self.model, latency_ms=1.0
        )
