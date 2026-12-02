"""The Gemini client: heron's LLMClient on Google's SDK, ``google-genai``.

The SDK builds the HTTP request, sends it, retries transient errors and parses the
reply into typed objects; this module only translates between heron and the SDK.
"""

from typing import Any

import httpx
from google import genai
from google.genai import errors, types

from heron.config import Settings

# Off unless asked: retry 408, 429 and 5xx up to 4 times, with exponential backoff + jitter
RETRY = types.HttpRetryOptions(attempts=5, initial_delay=1.0, max_delay=30.0)
# finish reasons that mean "the provider withheld the answer"
_BLOCKED = frozenset({"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"})


class LLMTransportError(RuntimeError):
    """The provider refused the request, or could not answer even after the retries."""


class LLMResponseError(RuntimeError):
    """The model answered, but the answer cannot be used: retrying will not help."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason  # MAX_TOKENS, SAFETY, ... or BLOCKED for a blocked prompt


def check_finish(response: types.GenerateContentResponse) -> None:
    """Raise LLMResponseError when the prompt or the reply was blocked or cut off."""
    feedback = response.prompt_feedback
    if feedback is not None and feedback.block_reason is not None:
        raise LLMResponseError(
            "BLOCKED", f"the provider blocked the prompt ({feedback.block_reason})"
        )
    finish = response.candidates[0].finish_reason if response.candidates else None
    reason = finish.value if finish is not None else None
    if reason == "MAX_TOKENS":
        raise LLMResponseError(reason, "the reply was cut at max_output_tokens")
    if reason in _BLOCKED:
        raise LLMResponseError(reason, f"the provider blocked the reply ({reason})")


class GeminiClient:
    """An LLMClient for the Gemini API, through the google-genai SDK."""

    def __init__(
        self,
        sdk: genai.Client,
        model: str,
        *,
        thinking_level: str | None = "low",
        max_tokens: int = 4096,
    ) -> None:
        self._sdk, self._model = sdk, model
        self._thinking_level = thinking_level
        self._max_tokens = max_tokens  # counts the thinking tokens too: keep it generous

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        retry: types.HttpRetryOptions = RETRY,
        transport: httpx.BaseTransport | None = None,  # tests replace the network here
    ) -> "GeminiClient":
        if settings.gemini_api_key is None:
            raise RuntimeError("set GEMINI_API_KEY to use the AI features")
        options = types.HttpOptions(
            timeout=60_000,  # milliseconds: a hung call must not hang heron
            retry_options=retry,
            httpx_client=httpx.Client(transport=transport),
        )
        key = settings.gemini_api_key.get_secret_value()  # the secret is read only here
        sdk = genai.Client(api_key=key, http_options=options)
        return cls(sdk, settings.model, thinking_level=settings.thinking_level)

    def _config(
        self, system: str, json_schema: dict[str, Any] | None = None
    ) -> types.GenerateContentConfig:
        config = types.GenerateContentConfig(
            system_instruction=system, max_output_tokens=self._max_tokens
        )
        if self._thinking_level:
            level = types.ThinkingLevel(self._thinking_level.upper())
            config.thinking_config = types.ThinkingConfig(thinking_level=level)
        if json_schema is not None:  # structured output: the provider enforces the schema
            config.response_mime_type = "application/json"
            config.response_json_schema = json_schema
        return config

    def _generate(
        self, contents: str | list[types.Content], config: types.GenerateContentConfig
    ) -> types.GenerateContentResponse:
        try:
            response = self._sdk.models.generate_content(
                model=self._model, contents=contents, config=config
            )
        except errors.APIError as exc:  # a 4xx, or a 429/5xx that outlived the retries
            raise LLMTransportError(f"Gemini API error {exc.code}: {exc.message}") from exc
        except httpx.TransportError as exc:  # network down or timeout, after the retries
            raise LLMTransportError(f"Gemini API unreachable: {exc}") from exc
        check_finish(response)
        return response

    def complete(self, *, system: str, user: str, json_schema: dict[str, Any] | None = None) -> str:
        response = self._generate(user, self._config(system, json_schema))
        return response.text or ""  # .text skips the thought summaries
