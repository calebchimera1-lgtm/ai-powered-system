"""M-Pesa statement import: upload a statement from the M-Pesa portal and see the result."""

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, UploadFile, status
from sqlalchemy import select

from app.api.deps import Ctx, DbSession, Pagination, limit_per_user, require
from app.core.config import get_settings
from app.core.permissions import P
from app.models import BackgroundJob, User
from app.schemas.common import Page
from app.schemas.payments import MpesaTransactionOut, StatementImportOut
from app.services import job_service, statement_service

router = APIRouter(prefix="/mpesa-statements", tags=["Payments"])

Reader = Annotated[User, Depends(require(P.FINANCE_READ))]
Importer = Annotated[User, Depends(require(P.FINANCE_READ, P.EXPENSES_WRITE))]
upload_limit = limit_per_user(10, 60, "Too many statements in a minute. Please wait a moment.")


@router.post(
    "",
    response_model=StatementImportOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(upload_limit)],
)
async def upload(
    user: Importer,
    db: DbSession,
    ctx: Ctx,
    background: BackgroundTasks,
    file: Annotated[UploadFile, File(description="M-Pesa statement: CSV, Excel or PDF")],
) -> StatementImportOut:
    """Upload a statement; it is read in the background. Poll until DONE."""
    data = await file.read(statement_service.MAX_BYTES + 1)
    imp = statement_service.upload(db, data, file.filename or "", user, ctx)
    if get_settings().worker_inline_fallback and not job_service.worker_alive():
        job_id = db.scalar(
            select(BackgroundJob.id)
            .where(
                BackgroundJob.job_type == statement_service.JOB,
                BackgroundJob.status == "PENDING",
                BackgroundJob.payload["import_id"].as_integer() == imp.id,
            )
            .limit(1)
        )
        if job_id is not None:
            background.add_task(job_service.run_now, job_id)
    return StatementImportOut.model_validate(imp)


@router.get("", response_model=Page[StatementImportOut])
def imports(_: Reader, db: DbSession, pagination: Pagination) -> Page[StatementImportOut]:
    rows, total = statement_service.list_imports(db, pagination)
    return Page.build([StatementImportOut.model_validate(r) for r in rows], total, pagination)


@router.get("/transactions", response_model=Page[MpesaTransactionOut])
def transactions(
    _: Reader,
    db: DbSession,
    pagination: Pagination,
    import_id: int | None = None,
    direction: Literal["IN", "OUT"] | None = None,
    category: Literal["CUSTOMER_PAYMENT", "SUPPLIER_PAYMENT", "CHARGE", "OTHER"] | None = None,
    match_status: Annotated[Literal["MATCHED", "UNMATCHED"] | None, Query()] = None,
) -> Page[MpesaTransactionOut]:
    rows, total = statement_service.list_transactions(
        db,
        pagination,
        import_id=import_id,
        direction=direction,
        category=category,
        match_status=match_status,
    )
    return Page.build([MpesaTransactionOut.model_validate(r) for r in rows], total, pagination)


@router.get("/{import_id}", response_model=StatementImportOut)
def one(import_id: int, _: Reader, db: DbSession) -> StatementImportOut:
    return StatementImportOut.model_validate(statement_service.get(db, import_id))
