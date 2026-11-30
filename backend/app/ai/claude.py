"""Kept for existing imports: the AI calls now live in app.ai.llm, which works with
Claude and with any OpenAI-compatible AI service (see app.ai.providers)."""

from app.ai.llm import (  # noqa: F401
    AIUnavailable,
    create,
    set_anthropic_client,
    set_http_client,
    text_of,
    usage_of,
)


def set_client(client) -> None:  # type: ignore[no-untyped-def]
    """Tests: plug in an Anthropic client with a fake HTTP transport."""
    set_anthropic_client(client)
