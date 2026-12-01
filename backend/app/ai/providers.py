"""The AI services the app can use, and which settings are in force.

Claude (Anthropic) is used through Anthropic's own SDK. Every other service is reached
through the OpenAI-compatible Chat Completions API, which OpenAI, Google Gemini,
OpenRouter, Groq, Mistral, DeepSeek, xAI, Together, Ollama, LM Studio and many others
offer. "Custom" takes any such address, so a service not in this list works too.

Where the settings come from, in order:
1. the AI settings page (stored in the database, key encrypted), if an admin saved one;
2. the server's .env file: AI_PROVIDER / AI_API_KEY / AI_MODEL / AI_BASE_URL, or the
   original ANTHROPIC_API_KEY (which still works exactly as before).

A user may also save their own AI service (My account → My AI service) when the
administrator allows it; their assistant questions then use it (see for_user()). Invoice
reading always uses the shop's settings.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    base_url: str  # "" = the provider's SDK default (Anthropic) or must be entered (custom)
    key_url: str  # where to get an API key
    needs_key: bool = True
    model_hint: str = ""  # an example shown in the form; never used as a default


PROVIDERS: dict[str, Provider] = {
    p.id: p
    for p in [
        Provider(
            "anthropic",
            "Anthropic (Claude)",
            "",
            "https://console.anthropic.com/settings/keys",
            model_hint="claude-opus-5-5",
        ),
        Provider(
            "openai",
            "OpenAI",
            "https://api.openai.com/v1",
            "https://platform.openai.com/api-keys",
            model_hint="the model name from your OpenAI account",
        ),
        Provider(
            "google",
            "Google Gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "https://aistudio.google.com/apikey",
            model_hint="a Gemini model name",
        ),
        Provider(
            "openrouter",
            "OpenRouter (many models, one key)",
            "https://openrouter.ai/api/v1",
            "https://openrouter.ai/keys",
            model_hint="vendor/model, as listed on openrouter.ai/models",
        ),
        Provider("groq", "Groq", "https://api.groq.com/openai/v1", "https://console.groq.com/keys"),
        Provider(
            "mistral",
            "Mistral AI",
            "https://api.mistral.ai/v1",
            "https://console.mistral.ai/api-keys",
        ),
        Provider(
            "deepseek",
            "DeepSeek",
            "https://api.deepseek.com/v1",
            "https://platform.deepseek.com/api_keys",
        ),
        Provider("xai", "xAI (Grok)", "https://api.x.ai/v1", "https://console.x.ai"),
        Provider(
            "together",
            "Together AI",
            "https://api.together.xyz/v1",
            "https://api.together.ai/settings/api-keys",
        ),
        Provider(
            "ollama",
            "Ollama (runs on your own computer)",
            "http://localhost:11434/v1",
            "https://ollama.com",
            needs_key=False,
            model_hint="a model you have pulled, e.g. with 'ollama pull'",
        ),
        Provider(
            "lmstudio",
            "LM Studio (runs on your own computer)",
            "http://localhost:1234/v1",
            "https://lmstudio.ai",
            needs_key=False,
            model_hint="the model identifier shown in LM Studio",
        ),
        Provider(
            "custom",
            "Any other OpenAI-compatible service",
            "",
            "",
            needs_key=False,
            model_hint="the model name the service expects",
        ),
    ]
}


# Services that run on the user's own machine or network, reached at an address they give.
LOCAL = frozenset({"ollama", "lmstudio"})


@dataclass(frozen=True)
class AIConfig:
    provider: str
    model: str
    api_key: str
    base_url: str
    effort: str
    invoice_reading: bool
    source: str  # "settings page" | ".env"

    @property
    def label(self) -> str:
        p = PROVIDERS.get(self.provider)
        return p.label if p else self.provider

    @property
    def is_anthropic(self) -> bool:
        return self.provider == "anthropic"


_cache: tuple[float, AIConfig | None] | None = None
CACHE_SECONDS = 10.0


def forget() -> None:
    """Call after the settings page saves, so the next request uses the new settings."""
    global _cache
    _cache = None


def _from_database() -> AIConfig | None:
    from sqlalchemy.exc import SQLAlchemyError

    from app.ai.secrets import KeyUnreadable, decrypt
    from app.core.database import SessionLocal
    from app.models import AISettings

    try:
        with SessionLocal() as db:
            row = db.get(AISettings, 1)
            if row is None:
                return None
            try:
                key = decrypt(row.api_key_encrypted) if row.api_key_encrypted else ""
            except KeyUnreadable:
                logger.warning("Saved AI key cannot be decrypted; falling back to .env")
                return None
            provider = PROVIDERS.get(row.provider)
            return AIConfig(
                provider=row.provider,
                model=row.model,
                api_key=key,
                base_url=(row.base_url or (provider.base_url if provider else "")).rstrip("/"),
                effort=row.effort,
                invoice_reading=row.invoice_reading,
                source="settings page",
            )
    except SQLAlchemyError:
        logger.exception("Could not read the AI settings; falling back to .env")
        return None


def _from_env() -> AIConfig | None:
    s = get_settings()
    provider = (s.ai_provider or "").strip().lower()
    if provider and provider != "anthropic":
        if provider not in PROVIDERS or not s.ai_model:
            return None
        p = PROVIDERS[provider]
        base = (s.ai_base_url or p.base_url).rstrip("/")
        if not base or (p.needs_key and not s.ai_api_key):
            return None
        return AIConfig(
            provider,
            s.ai_model,
            s.ai_api_key,
            base,
            s.assistant_effort,
            s.ai_invoice_reading,
            ".env",
        )
    key = s.ai_api_key if provider == "anthropic" and s.ai_api_key else s.anthropic_api_key
    if not key:
        return None
    return AIConfig(
        "anthropic",
        s.ai_model or s.assistant_model,
        key,
        "",
        s.assistant_effort,
        s.ai_invoice_reading,
        ".env",
    )


def current() -> AIConfig | None:
    """The AI service in force now, or None when none is set up.

    Only the database lookup is cached (for a few seconds); .env is read every time."""
    global _cache
    now = time.monotonic()
    if _cache is None or now - _cache[0] >= CACHE_SECONDS:
        _cache = (now, _from_database())
    return _cache[1] or _from_env()


def assistant_enabled() -> bool:
    return current() is not None


def invoice_reading_enabled() -> bool:
    c = current()
    return c is not None and c.invoice_reading


# --- Personal settings -------------------------------------------------------------------


@dataclass(frozen=True)
class Policy:
    """What the administrator allows for staff's own AI keys."""

    personal_keys: bool = True
    # Own addresses: local models (Ollama, LM Studio) and "any other" services. Off by
    # default, because the server then connects to whatever address a user types.
    personal_addresses: bool = False


def policy(db) -> Policy:  # type: ignore[no-untyped-def]
    from app.models import AISettings

    row = db.get(AISettings, 1)
    if row is None:
        return Policy()
    return Policy(row.allow_personal_keys, row.allow_personal_addresses)


def needs_own_address(provider: str, base_url: str | None) -> bool:
    """Would this personal setting make the server connect to an address the user chose?"""
    if provider in LOCAL or provider == "custom":
        return True
    p = PROVIDERS.get(provider)
    return bool(base_url) and (p is None or base_url.rstrip("/") != p.base_url)


def personal(db, user_id: int) -> AIConfig | None:  # type: ignore[no-untyped-def]
    """The user's own AI service, when they saved one and the administrator allows it."""
    from app.ai.secrets import KeyUnreadable, decrypt
    from app.models import UserAISettings

    row = db.get(UserAISettings, user_id)
    if row is None or not row.enabled:
        return None
    rules = policy(db)
    if not rules.personal_keys:
        return None
    if needs_own_address(row.provider, row.base_url) and not rules.personal_addresses:
        return None
    provider = PROVIDERS.get(row.provider)
    if provider is None:
        return None
    try:
        key = decrypt(row.api_key_encrypted) if row.api_key_encrypted else ""
    except KeyUnreadable:
        logger.warning("User %s: saved AI key cannot be decrypted; using the shop's", user_id)
        return None
    base = (row.base_url or provider.base_url).rstrip("/")
    if (provider.needs_key and not key) or (row.provider != "anthropic" and not base):
        return None
    return AIConfig(
        provider=row.provider,
        model=row.model,
        api_key=key,
        base_url=base,
        effort="medium",
        invoice_reading=False,
        source="your own settings",
    )


def for_user(db, user_id: int) -> AIConfig | None:  # type: ignore[no-untyped-def]
    """The AI service for this user's assistant questions: their own, else the shop's."""
    return personal(db, user_id) or current()
