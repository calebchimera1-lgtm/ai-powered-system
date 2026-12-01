"""Anthropic Claude provider, used when Claude is the chosen AI provider (see app.ai.llm).

The API key is read on the server only; nothing here is ever sent to
the browser. Every call uses server-side fallbacks: if the configured model declines a
request, the API re-runs it on Anthropic's default fallback model inside the same call.
"""

import logging
from typing import Any

import anthropic

from app.ai.llm import AIUnavailable
from app.core.config import get_settings

logger = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


_client: anthropic.Anthropic | None = None
_client_key: str | None = None
_fixed = False  # set by tests


def get_client(api_key: str) -> anthropic.Anthropic:
    global _client, _client_key
    if _fixed and _client is not None:
        return _client
    if _client is None or _client_key != api_key:
        _client = anthropic.Anthropic(api_key=api_key, timeout=180.0, max_retries=2)
        _client_key = api_key
    return _client


def set_client(client: anthropic.Anthropic | None) -> None:
    """Used by tests to plug in a client whose HTTP transport is a fake."""
    global _client, _fixed
    _client, _fixed = client, client is not None


def create(*, config: Any, output_config: dict[str, Any] | None = None, **kw: Any) -> Any:
    """beta.messages.create with the configured model and effort and fallbacks enabled.

    Raises AIUnavailable with a readable reason for every API or network failure.
    """
    s = get_settings()
    out = {"effort": s.assistant_effort, **(output_config or {})}
    try:
        response = get_client(config.api_key).beta.messages.create(
            model=config.model,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            output_config=out,
            **kw,
        )
    except anthropic.AuthenticationError as exc:
        raise AIUnavailable("The Claude API refused the API key.") from exc
    except anthropic.PermissionDeniedError as exc:
        raise AIUnavailable("This API key is not allowed to use the Claude model.") from exc
    except anthropic.RateLimitError as exc:
        raise AIUnavailable("The AI service is busy. Please try again in a minute.") from exc
    except anthropic.APITimeoutError as exc:
        raise AIUnavailable("The AI service took too long to answer. Please try again.") from exc
    except anthropic.APIConnectionError as exc:
        raise AIUnavailable(
            "The AI service could not be reached. Check the server's internet connection."
        ) from exc
    except anthropic.APIStatusError as exc:
        logger.warning("Claude API error %s: %s", exc.status_code, str(exc)[:300])
        if exc.status_code == 402 or "credit" in str(exc).lower():
            raise AIUnavailable(
                "The Claude account has no credit left (console.anthropic.com → Billing)."
            ) from exc
        if exc.status_code == 404:
            raise AIUnavailable(
                "Claude does not know that model name. Choose another model."
            ) from exc
        raise AIUnavailable(
            f"The AI service answered with an error (HTTP {exc.status_code})."
        ) from exc
    if response.stop_reason == "refusal":
        raise AIUnavailable("The AI declined this request.")
    return response


def list_models(config: Any) -> list[str]:
    try:
        return sorted(m.id for m in get_client(config.api_key).models.list(limit=100))
    except anthropic.AuthenticationError as exc:
        raise AIUnavailable("The Claude API refused the API key.") from exc
    except anthropic.APIError as exc:
        raise AIUnavailable("The Claude API could not list its models.") from exc


def text_of(response: Any) -> str:
    return "".join(b.text for b in response.content if b.type == "text").strip()


def usage_of(response: Any) -> dict[str, int]:
    u = response.usage
    return {
        "input_tokens": int(getattr(u, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(u, "output_tokens", 0) or 0),
    }
