"""AI settings (Super Administrator): choose the AI service, model and API key on screen.

Works with Claude and any OpenAI-compatible service (OpenAI, Google Gemini, OpenRouter,
Groq, Mistral, DeepSeek, xAI, Together, Ollama, LM Studio, or any other address).
The key is stored encrypted and never sent back: the page only learns whether a key is
saved and its last four characters. Every change and test is written to the audit log.
"""

import time
from typing import Annotated, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.ai import llm, providers, secrets
from app.ai.providers import PROVIDERS, AIConfig
from app.api.deps import Ctx, DbSession, limit_per_user, require
from app.core.exceptions import ValidationFailed
from app.core.permissions import P
from app.models import AISettings, User
from app.services import audit_service

router = APIRouter(prefix="/system/ai", tags=["AI settings"])

Admin = Annotated[User, Depends(require(P.SETTINGS_MANAGE))]
test_limit = limit_per_user(10, 60, "Too many connection tests. Wait a minute.")

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class ProviderOut(BaseModel):
    id: str
    label: str
    base_url: str
    key_url: str
    needs_key: bool
    model_hint: str


class AISettingsOut(BaseModel):
    source: str | None  # "settings page", ".env" or None (switched off)
    provider: str | None
    provider_label: str | None
    model: str | None
    base_url: str | None
    effort: str
    invoice_reading: bool
    key_saved: bool
    key_hint: str | None
    key_unreadable: bool = False
    allow_personal_keys: bool = True
    allow_personal_addresses: bool = False
    providers: list[ProviderOut]


class AISettingsIn(BaseModel):
    provider: str
    model: str = Field(default="", max_length=120)
    base_url: str | None = Field(default=None, max_length=300)
    # Empty or missing keeps the saved key; send clear_key to remove it.
    api_key: str | None = Field(default=None, max_length=500)
    clear_key: bool = False
    effort: Effort = "medium"
    invoice_reading: bool = True
    allow_personal_keys: bool = True
    allow_personal_addresses: bool = False


def _provider_list() -> list[ProviderOut]:
    return [ProviderOut(**p.__dict__) for p in PROVIDERS.values()]


def _clean_url(url: str | None) -> str | None:
    url = (url or "").strip().rstrip("/")
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValidationFailed(
            "The service address must start with https:// (or http:// for one on your own network)."
        )
    return url


def build_config(
    *,
    provider: str,
    model: str,
    base_url: str | None,
    api_key: str | None,
    saved_key: str,
    clear_key: bool = False,
    effort: str = "medium",
    invoice_reading: bool = True,
    source: str = "settings page",
) -> AIConfig:
    """Check a settings form and turn it into the settings the AI calls use."""
    if provider not in PROVIDERS:
        raise ValidationFailed("Choose one of the listed AI services.")
    p = PROVIDERS[provider]
    base = _clean_url(base_url) or p.base_url
    if provider != "anthropic" and not base:
        raise ValidationFailed("Enter the service's address (its OpenAI-compatible API URL).")
    key = "" if clear_key else ((api_key or "").strip() or saved_key)
    if p.needs_key and not key:
        raise ValidationFailed(f"Enter the API key from {p.label}.")
    return AIConfig(
        provider=provider,
        model=model.strip(),
        api_key=key,
        base_url=base.rstrip("/"),
        effort=effort,
        invoice_reading=invoice_reading,
        source=source,
    )


def _config_from(body: AISettingsIn, saved_key: str) -> AIConfig:
    if not body.model.strip():
        raise ValidationFailed("Enter the model name the service expects.")
    return build_config(
        provider=body.provider,
        model=body.model,
        base_url=body.base_url,
        api_key=body.api_key,
        saved_key=saved_key,
        clear_key=body.clear_key,
        effort=body.effort,
        invoice_reading=body.invoice_reading,
    )


def _saved_key(row: AISettings | None) -> tuple[str, bool]:
    if row is None or not row.api_key_encrypted:
        return "", False
    try:
        return secrets.decrypt(row.api_key_encrypted), False
    except secrets.KeyUnreadable:
        return "", True


def _out(row: AISettings | None) -> AISettingsOut:
    config = providers.current()
    if row is not None:  # the settings page is in charge
        key, unreadable = _saved_key(row)
    else:  # .env (or nothing)
        key, unreadable = (config.api_key if config else ""), False
    return AISettingsOut(
        source=config.source if config else None,
        provider=config.provider if config else (row.provider if row else None),
        provider_label=config.label if config else None,
        model=config.model if config else (row.model if row else None),
        base_url=(config.base_url or None) if config else (row.base_url if row else None),
        effort=config.effort if config else "medium",
        invoice_reading=config.invoice_reading if config else True,
        key_saved=bool(key),
        key_hint=secrets.hint(key) if key else None,
        key_unreadable=unreadable,
        allow_personal_keys=row.allow_personal_keys if row else True,
        allow_personal_addresses=row.allow_personal_addresses if row else False,
        providers=_provider_list(),
    )


@router.get("", response_model=AISettingsOut)
def get_ai_settings(_: Admin, db: DbSession) -> AISettingsOut:
    return _out(db.get(AISettings, 1))


@router.put("", response_model=AISettingsOut)
def save_ai_settings(body: AISettingsIn, user: Admin, db: DbSession, ctx: Ctx) -> AISettingsOut:
    row = db.get(AISettings, 1)
    saved, _ = _saved_key(row)
    config = _config_from(body, saved)
    before = (
        {"provider": row.provider, "model": row.model, "base_url": row.base_url} if row else None
    )
    if row is None:
        row = AISettings(id=1, provider=config.provider, model=config.model)
        db.add(row)
    row.provider, row.model = config.provider, config.model
    row.base_url = _clean_url(body.base_url)
    row.effort, row.invoice_reading = config.effort, config.invoice_reading
    row.allow_personal_keys = body.allow_personal_keys
    row.allow_personal_addresses = body.allow_personal_addresses
    row.api_key_encrypted = secrets.encrypt(config.api_key) if config.api_key else None
    row.updated_by_id = user.id
    audit_service.record(
        db,
        action="ai_settings.saved",
        actor=user,
        ctx=ctx,
        entity_type="ai_settings",
        entity_id=1,
        before=before,
        # The key itself is never written to the log, only whether it changed.
        after={
            "provider": row.provider,
            "model": row.model,
            "base_url": row.base_url,
            "key_changed": bool((body.api_key or "").strip()) or body.clear_key,
            "allow_personal_keys": row.allow_personal_keys,
            "allow_personal_addresses": row.allow_personal_addresses,
        },
    )
    db.commit()
    providers.forget()
    return _out(row)


@router.delete("", response_model=AISettingsOut)
def remove_ai_settings(user: Admin, db: DbSession, ctx: Ctx) -> AISettingsOut:
    """Forget the on-screen settings; the server's .env settings (if any) apply again."""
    row = db.get(AISettings, 1)
    if row is not None:
        db.delete(row)
        audit_service.record(
            db,
            action="ai_settings.removed",
            actor=user,
            ctx=ctx,
            entity_type="ai_settings",
            entity_id=1,
        )
        db.commit()
    providers.forget()
    return _out(None)


class TestResult(BaseModel):
    ok: bool
    message: str
    model: str | None = None
    milliseconds: int | None = None


@router.post("/test", response_model=TestResult, dependencies=[Depends(test_limit)])
def test_ai_settings(body: AISettingsIn, user: Admin, db: DbSession, ctx: Ctx) -> TestResult:
    """Send one tiny question with the settings in the form (not yet saved)."""
    saved, _ = _saved_key(db.get(AISettings, 1))
    config = _config_from(body, saved)
    started = time.perf_counter()
    try:
        response = llm.create_with(
            config,
            max_tokens=50,
            messages=[{"role": "user", "content": "Reply with the single word OK."}],
        )
        ok, message = True, f"Connected. The model answered: “{llm.text_of(response)[:60]}”."
        model = str(getattr(response, "model", "") or config.model)
    except llm.AIUnavailable as exc:
        ok, message, model = False, str(exc), None
    audit_service.record(
        db,
        action="ai_settings.tested",
        actor=user,
        ctx=ctx,
        entity_type="ai_settings",
        details=f"{config.provider} {config.model}: {'ok' if ok else message[:150]}",
    )
    db.commit()
    return TestResult(
        ok=ok,
        message=message,
        model=model,
        milliseconds=int((time.perf_counter() - started) * 1000),
    )


class ModelList(BaseModel):
    models: list[str]


@router.post("/models", response_model=ModelList, dependencies=[Depends(test_limit)])
def find_models(body: AISettingsIn, _: Admin, db: DbSession) -> ModelList:
    """List the models the service in the form offers (e.g. the models pulled in Ollama)."""
    saved, _unused = _saved_key(db.get(AISettings, 1))
    try:
        config = _config_from(body.model_copy(update={"model": body.model or "-"}), saved)
        return ModelList(models=llm.list_models(config))
    except llm.AIUnavailable as exc:
        raise ValidationFailed(str(exc)) from exc
