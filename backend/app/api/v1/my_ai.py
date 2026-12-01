"""My AI service: any member of staff may use their own AI key (or a model running on
their own computer, such as Ollama or LM Studio) for their assistant questions.

The administrator decides whether this is allowed, and whether own addresses (local
models, "any other" services) are. Invoice reading always uses the shop's settings. The
key is stored encrypted and never sent back, only its last four characters.
"""

import time
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.ai import llm, providers, secrets
from app.ai.providers import LOCAL, PROVIDERS, AIConfig
from app.api.deps import Ctx, DbSession, limit_per_user, require
from app.api.v1.ai_settings import ModelList, ProviderOut, TestResult, build_config
from app.core.exceptions import ConflictError, ValidationFailed
from app.core.permissions import P
from app.models import User, UserAISettings
from app.services import audit_service

router = APIRouter(prefix="/me/ai", tags=["My AI service"])

Member = Annotated[User, Depends(require(P.ASSISTANT_USE))]
test_limit = limit_per_user(10, 60, "Too many connection tests. Wait a minute.")


class ShopAI(BaseModel):
    provider_label: str
    model: str


class MyAIOut(BaseModel):
    allowed: bool  # the administrator lets staff use their own AI service
    addresses_allowed: bool  # ...including local models and their own addresses
    saved: bool
    enabled: bool
    in_use: bool  # the assistant answers this user with their own settings now
    provider: str | None
    provider_label: str | None
    model: str | None
    base_url: str | None
    key_saved: bool
    key_hint: str | None
    key_unreadable: bool = False
    shop: ShopAI | None  # what is used otherwise
    providers: list[ProviderOut]


class MyAIIn(BaseModel):
    provider: str
    model: str = Field(default="", max_length=120)
    base_url: str | None = Field(default=None, max_length=300)
    api_key: str | None = Field(default=None, max_length=500)  # empty keeps the saved key
    clear_key: bool = False
    enabled: bool = True


def _saved_key(row: UserAISettings | None) -> tuple[str, bool]:
    if row is None or not row.api_key_encrypted:
        return "", False
    try:
        return secrets.decrypt(row.api_key_encrypted), False
    except secrets.KeyUnreadable:
        return "", True


def _out(db: DbSession, user: User) -> MyAIOut:
    rules = providers.policy(db)
    row = db.get(UserAISettings, user.id)
    key, unreadable = _saved_key(row)
    shop = providers.current()
    listed = [
        ProviderOut(**p.__dict__)
        for p in PROVIDERS.values()
        if rules.personal_addresses or (p.id not in LOCAL and p.id != "custom")
    ]
    return MyAIOut(
        allowed=rules.personal_keys,
        addresses_allowed=rules.personal_addresses,
        saved=row is not None,
        enabled=row.enabled if row else False,
        in_use=providers.personal(db, user.id) is not None,
        provider=row.provider if row else None,
        provider_label=PROVIDERS[row.provider].label if row and row.provider in PROVIDERS else None,
        model=row.model if row else None,
        base_url=row.base_url if row else None,
        key_saved=bool(key),
        key_hint=secrets.hint(key) if key else None,
        key_unreadable=unreadable,
        shop=ShopAI(provider_label=shop.label, model=shop.model) if shop else None,
        providers=listed,
    )


def _config(db: DbSession, body: MyAIIn, saved_key: str, *, need_model: bool = True) -> AIConfig:
    rules = providers.policy(db)
    if not rules.personal_keys:
        raise ConflictError(
            "The administrator has not allowed staff to use their own AI service.",
            code="PERSONAL_AI_OFF",
        )
    if providers.needs_own_address(body.provider, body.base_url) and not rules.personal_addresses:
        raise ValidationFailed(
            "Local models and own service addresses are switched off for staff. Ask the "
            "administrator to allow them under Administration → AI settings, or choose one "
            "of the listed online services at its usual address."
        )
    if need_model and not body.model.strip():
        raise ValidationFailed("Enter the model name the service expects.")
    return build_config(
        provider=body.provider,
        model=body.model.strip() or "-",
        base_url=body.base_url,
        api_key=body.api_key,
        saved_key=saved_key,
        clear_key=body.clear_key,
        invoice_reading=False,
        source="your own settings",
    )


@router.get("", response_model=MyAIOut)
def get_mine(user: Member, db: DbSession) -> MyAIOut:
    return _out(db, user)


@router.put("", response_model=MyAIOut)
def save_mine(body: MyAIIn, user: Member, db: DbSession, ctx: Ctx) -> MyAIOut:
    row = db.get(UserAISettings, user.id)
    saved, _ = _saved_key(row)
    config = _config(db, body, saved)
    if row is None:
        row = UserAISettings(user_id=user.id, provider=config.provider, model=config.model)
        db.add(row)
    row.provider, row.model, row.enabled = config.provider, config.model, body.enabled
    row.base_url = (body.base_url or "").strip().rstrip("/") or None
    row.api_key_encrypted = secrets.encrypt(config.api_key) if config.api_key else None
    audit_service.record(
        db,
        action="ai_settings.personal_saved",
        actor=user,
        ctx=ctx,
        entity_type="user",
        entity_id=user.id,
        # Never the key itself.
        after={
            "provider": row.provider,
            "model": row.model,
            "base_url": row.base_url,
            "enabled": row.enabled,
            "key_changed": bool((body.api_key or "").strip()) or body.clear_key,
        },
    )
    db.commit()
    return _out(db, user)


@router.delete("", response_model=MyAIOut)
def remove_mine(user: Member, db: DbSession, ctx: Ctx) -> MyAIOut:
    row = db.get(UserAISettings, user.id)
    if row is not None:
        db.delete(row)
        audit_service.record(
            db,
            action="ai_settings.personal_removed",
            actor=user,
            ctx=ctx,
            entity_type="user",
            entity_id=user.id,
        )
        db.commit()
    return _out(db, user)


@router.post("/test", response_model=TestResult, dependencies=[Depends(test_limit)])
def test_mine(body: MyAIIn, user: Member, db: DbSession) -> TestResult:
    saved, _ = _saved_key(db.get(UserAISettings, user.id))
    config = _config(db, body, saved)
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
    return TestResult(
        ok=ok,
        message=message,
        model=model,
        milliseconds=int((time.perf_counter() - started) * 1000),
    )


@router.post("/models", response_model=ModelList, dependencies=[Depends(test_limit)])
def find_my_models(body: MyAIIn, user: Member, db: DbSession) -> ModelList:
    saved, _ = _saved_key(db.get(UserAISettings, user.id))
    try:
        return ModelList(models=llm.list_models(_config(db, body, saved, need_model=False)))
    except llm.AIUnavailable as exc:
        raise ValidationFailed(str(exc)) from exc
