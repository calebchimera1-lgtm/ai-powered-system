"""AI accounting assistant: ask questions, attach receipts/invoices, confirm proposals,
and (administrators) choose the AI provider and key.

The API key is used only on the server and is never sent back to a browser. Each question
and answer, every record the AI looked up and every confirmation is kept as a log.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.ai import llm
from app.api.deps import Ctx, DbSession, Pagination, limit_per_user, require
from app.core.exceptions import ValidationFailed
from app.core.permissions import P
from app.models import AssistantConversation, User
from app.schemas.assistant import (
    AssistantStatus,
    ConversationOut,
    ConversationPage,
    ConversationSummary,
    MessageOut,
    ProposalOut,
)
from app.schemas.common import Page
from app.schemas.stock import UserBrief
from app.services import assistant_service, audit_service, invoice_service, job_service

router = APIRouter(prefix="/assistant", tags=["AI assistant"])

Member = Annotated[User, Depends(require(P.ASSISTANT_USE))]
# Each question costs API credit: cap how many one person can send.
ask_limit = limit_per_user(15, 60, "Too many questions in a minute. Please wait a moment.")


def _out(db: DbSession, conv: AssistantConversation) -> ConversationOut:
    return ConversationOut(
        id=conv.id,
        title=conv.title,
        user=UserBrief.model_validate(conv.user),
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[MessageOut.model_validate(m) for m in conv.messages],
        proposals=[ProposalOut.model_validate(p) for p in assistant_service.proposals_of(db, conv)],
    )


@router.get("/status", response_model=AssistantStatus)
def status(user: Member) -> AssistantStatus:
    cfg = llm.current(user.id)
    return AssistantStatus(
        enabled=cfg is not None,
        model=cfg.model if cfg else None,
        provider=cfg.label if cfg else None,
        personal=bool(cfg and cfg.source == "personal"),
        ai_invoice_reading=llm.invoice_reading_enabled(user.id),
        tools=[t.name for t in assistant_service.tools_for(user)],
        can_see_all=assistant_service.can_see_all(user),
    )


@router.get("/conversations", response_model=ConversationPage)
def conversations(
    user: Member, db: DbSession, pagination: Pagination, everyone: bool = False
) -> ConversationPage:
    rows, total = assistant_service.list_conversations(db, user, pagination, everyone=everyone)
    items = [
        ConversationSummary(
            id=c.id,
            title=c.title,
            user=UserBrief.model_validate(c.user),
            created_at=c.created_at,
            updated_at=c.updated_at,
            messages=n,
        )
        for c, n in rows
    ]
    return ConversationPage(**Page.build(items, total, pagination).model_dump())


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
def conversation(conversation_id: int, user: Member, db: DbSession) -> ConversationOut:
    return _out(db, assistant_service.get_conversation(db, conversation_id, user))


@router.post("/messages", response_model=ConversationOut, dependencies=[Depends(ask_limit)])
async def ask(
    user: Member,
    db: DbSession,
    ctx: Ctx,
    text: Annotated[str, Form(max_length=4000)] = "",
    conversation_id: Annotated[int | None, Form()] = None,
    file: Annotated[UploadFile | None, File(description="Receipt/invoice photo or PDF")] = None,
) -> ConversationOut:
    """Ask a question (optionally with a receipt or invoice). Returns the whole conversation."""
    upload = None
    if file is not None and file.filename:
        upload = (await file.read(invoice_service.MAX_BYTES + 1), file.filename)
    conv, _, _ = assistant_service.ask(
        db, user, text, conversation_id=conversation_id, file=upload, ctx=ctx
    )
    return _out(db, conv)


@router.get("/messages/{message_id}/attachment", response_class=FileResponse)
def attachment(message_id: int, user: Member, db: DbSession) -> FileResponse:
    m = assistant_service.get_message(db, message_id, user)
    return FileResponse(
        assistant_service.attachment_file(m),
        media_type=m.attachment_mime or "application/octet-stream",
        filename=m.attachment_name,
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/proposals/{proposal_id}/confirm", response_model=ProposalOut)
def confirm(
    proposal_id: int, user: Member, db: DbSession, ctx: Ctx, background: BackgroundTasks
) -> ProposalOut:
    p = assistant_service.confirm(db, proposal_id, user, ctx)
    if p.kind == "INVOICE" and p.result_id:
        job_id = invoice_service.job_to_run_inline(db, p.result_id)
        if job_id is not None:
            background.add_task(job_service.run_now, job_id)
    return ProposalOut.model_validate(p)


@router.post("/proposals/{proposal_id}/cancel", response_model=ProposalOut)
def cancel(proposal_id: int, user: Member, db: DbSession, ctx: Ctx) -> ProposalOut:
    return ProposalOut.model_validate(assistant_service.cancel(db, proposal_id, user, ctx))


# --- AI provider settings (administrators) ------------------------------------------------

Admin = Annotated[User, Depends(require(P.SETTINGS_MANAGE))]
settings_limit = limit_per_user(20, 60, "Too many attempts in a minute. Please wait a moment.")


class Preset(BaseModel):
    id: str
    label: str
    base_url: str
    needs_key: bool


class AISettingsOut(BaseModel):
    provider: str | None
    base_url: str
    model: str
    ai_invoice_reading: bool
    has_key: bool
    key_hint: str | None
    key_unreadable: bool
    updated_at: datetime | None
    env_provider: str | None
    active: str | None
    presets: list[Preset]


class AISettingsIn(BaseModel):
    provider: str = Field(max_length=20)
    model: str = Field(max_length=120)
    base_url: str = Field("", max_length=300)
    # None = keep the saved key; "" = remove it.
    api_key: str | None = Field(None, max_length=500)
    ai_invoice_reading: bool = True


class ModelsIn(BaseModel):
    provider: str = Field(max_length=20)
    base_url: str = Field("", max_length=300)
    api_key: str | None = Field(None, max_length=500)


class TestOut(BaseModel):
    ok: bool
    provider: str | None
    model: str | None
    reply: str | None = None
    error: str | None = None


def _presets() -> list[Preset]:
    return [
        Preset(id=k, label=v["label"], base_url=v["base_url"], needs_key=k not in llm.KEYLESS)
        for k, v in llm.PRESETS.items()
    ]


def _settings_out(db: DbSession) -> AISettingsOut:
    return AISettingsOut(**llm.saved_view(db), presets=_presets())


def _personal_out(db: DbSession, user: User) -> AISettingsOut:
    view = llm.saved_view(db, llm.personal_key(user.id))
    mine = llm.current(user.id)
    view["active"] = mine.label if mine and mine.source == "personal" else None
    shop = llm.current()
    view["env_provider"] = shop.label if shop else None  # what is used without a own key
    return AISettingsOut(**view, presets=_presets())


def _draft_config(db: DbSession, body: ModelsIn, saved: llm.AIConfig | None = None) -> llm.AIConfig:
    """A config from the form; an empty key field means "the saved key"."""
    if body.provider not in llm.PRESETS:
        raise ValidationFailed("Unknown provider.")
    key = body.api_key
    if not key:
        saved = saved if saved is not None else llm.current()
        key = saved.api_key if saved and saved.provider == body.provider else ""
    try:
        base = (
            ""
            if body.provider == "anthropic"
            else llm.validate_base_url(body.base_url or llm.PRESETS[body.provider]["base_url"])
        )
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc
    if not key and body.provider not in llm.KEYLESS:
        raise ValidationFailed("Enter the API key first.")
    return llm.AIConfig(body.provider, "", key, base)


@router.get("/settings", response_model=AISettingsOut)
def get_ai_settings(_: Admin, db: DbSession) -> AISettingsOut:
    return _settings_out(db)


@router.put("/settings", response_model=AISettingsOut, dependencies=[Depends(settings_limit)])
def save_ai_settings(body: AISettingsIn, user: Admin, db: DbSession, ctx: Ctx) -> AISettingsOut:
    _save(db, body, user, ctx, llm.SETTING_KEY, "settings.ai_provider")
    return _settings_out(db)


@router.delete("/settings", response_model=AISettingsOut)
def remove_ai_settings(user: Admin, db: DbSession, ctx: Ctx) -> AISettingsOut:
    llm.remove(db)
    audit_service.record(
        db,
        action="settings.ai_provider_removed",
        actor=user,
        ctx=ctx,
        entity_type="setting",
        entity_id="ai",
    )
    db.commit()
    return _settings_out(db)


@router.post("/settings/models", response_model=list[str], dependencies=[Depends(settings_limit)])
def provider_models(body: ModelsIn, _: Admin, db: DbSession) -> list[str]:
    """The provider's model names, so the administrator can pick one."""
    try:
        return llm.list_models(_draft_config(db, body))
    except llm.AIUnavailable as exc:
        raise ValidationFailed(str(exc), code="AI_PROVIDER_ERROR") from exc


@router.post("/settings/test", response_model=TestOut, dependencies=[Depends(settings_limit)])
def test_ai_settings(_: Admin) -> TestOut:
    """Send one tiny request with the saved settings and show the answer."""
    cfg = llm.current()
    if cfg is None:
        return TestOut(ok=False, provider=None, model=None, error="No AI provider is set up yet.")
    try:
        r = llm.create(
            config=cfg,
            max_tokens=200,
            messages=[{"role": "user", "content": "Reply with the single word: ready"}],
        )
    except llm.AIUnavailable as exc:
        return TestOut(ok=False, provider=cfg.label, model=cfg.model, error=str(exc))
    return TestOut(ok=True, provider=cfg.label, model=cfg.model, reply=llm.text_of(r)[:200])


# --- A person's own AI key (any user of the assistant) -------------------------------------
# Used for that person's questions (and invoices they upload) instead of the shop's
# provider. Stored encrypted like the shop's key and never shown again.


def _save(
    db: DbSession, body: AISettingsIn, user: User, ctx: Ctx, setting_key: str, action: str
) -> None:
    try:
        llm.save(
            db,
            provider=body.provider,
            model=body.model,
            base_url=body.base_url,
            api_key=body.api_key,
            ai_invoice_reading=body.ai_invoice_reading,
            user_id=user.id,
            setting_key=setting_key,
        )
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc
    audit_service.record(
        db,
        action=action,
        actor=user,
        ctx=ctx,
        entity_type="setting",
        entity_id=setting_key,
        after={  # never the key itself
            "provider": body.provider,
            "model": body.model,
            "base_url": body.base_url,
            "key_changed": body.api_key is not None,
        },
    )
    db.commit()


@router.get("/my-settings", response_model=AISettingsOut)
def get_my_ai_settings(user: Member, db: DbSession) -> AISettingsOut:
    return _personal_out(db, user)


@router.put("/my-settings", response_model=AISettingsOut, dependencies=[Depends(settings_limit)])
def save_my_ai_settings(body: AISettingsIn, user: Member, db: DbSession, ctx: Ctx) -> AISettingsOut:
    _save(db, body, user, ctx, llm.personal_key(user.id), "settings.personal_ai_provider")
    return _personal_out(db, user)


@router.delete("/my-settings", response_model=AISettingsOut)
def remove_my_ai_settings(user: Member, db: DbSession, ctx: Ctx) -> AISettingsOut:
    llm.remove(db, llm.personal_key(user.id))
    audit_service.record(
        db,
        action="settings.personal_ai_provider_removed",
        actor=user,
        ctx=ctx,
        entity_type="setting",
        entity_id=llm.personal_key(user.id),
    )
    db.commit()
    return _personal_out(db, user)


@router.post(
    "/my-settings/models", response_model=list[str], dependencies=[Depends(settings_limit)]
)
def my_provider_models(body: ModelsIn, user: Member, db: DbSession) -> list[str]:
    mine = llm.current(user.id)
    try:
        return llm.list_models(
            _draft_config(db, body, mine if mine and mine.source == "personal" else None)
        )
    except llm.AIUnavailable as exc:
        raise ValidationFailed(str(exc), code="AI_PROVIDER_ERROR") from exc


@router.post("/my-settings/test", response_model=TestOut, dependencies=[Depends(settings_limit)])
def test_my_ai_settings(user: Member) -> TestOut:
    cfg = llm.current(user.id)
    if cfg is None or cfg.source != "personal":
        return TestOut(
            ok=False, provider=None, model=None, error="You have not saved your own AI key."
        )
    try:
        r = llm.create(
            config=cfg,
            max_tokens=200,
            messages=[{"role": "user", "content": "Reply with the single word: ready"}],
        )
    except llm.AIUnavailable as exc:
        return TestOut(ok=False, provider=cfg.label, model=cfg.model, error=str(exc))
    return TestOut(ok=True, provider=cfg.label, model=cfg.model, reply=llm.text_of(r)[:200])
