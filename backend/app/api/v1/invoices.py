"""Supplier invoice digitization: upload, review and approve.

Uploaded documents are private: page images and originals are served only to signed-in
staff with invoice permissions (fetched with the Authorization header, not public URLs).
"""

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.api.deps import Ctx, DbSession, Pagination, limit_per_user, require
from app.core.config import get_settings
from app.core.exceptions import PermissionDenied
from app.core.permissions import P
from app.models import User
from app.schemas.common import Page
from app.schemas.invoices import (
    InvoiceApprove,
    InvoiceOut,
    InvoiceReject,
    InvoiceReview,
    InvoiceStats,
    InvoiceSummary,
    InvoiceSupplierIn,
)
from app.services import archive_service, invoice_service, job_service

router = APIRouter(prefix="/invoices", tags=["Invoice digitization"])

Uploader = Annotated[User, Depends(require(P.INVOICES_UPLOAD))]
# OCR is CPU-heavy: cap how many invoices one person can queue.
ocr_limit = limit_per_user(20, 60, "Too many invoices in a minute. Wait a moment and retry.")
Approver = Annotated[User, Depends(require(P.INVOICES_APPROVE))]
Reader = Annotated[User, Depends(require(P.INVOICES_UPLOAD, P.INVOICES_APPROVE, any_of=True))]


SupplierAdder = Annotated[User, Depends(require(P.SUPPLIERS_WRITE))]


def _out(inv) -> InvoiceOut:  # type: ignore[no-untyped-def]
    out = InvoiceOut.model_validate(inv)
    if inv.status in ("NEEDS_REVIEW", "FAILED"):
        out.printed_supplier = invoice_service.supplier_details(inv)
    return out


def summary(inv) -> InvoiceSummary:  # type: ignore[no-untyped-def]
    out = InvoiceSummary.model_validate(inv)
    out.line_count = len(inv.items)
    out.warnings = sum(1 for f in inv.flags or [] if f.get("severity") in ("warning", "error"))
    return out


@router.post(
    "",
    response_model=InvoiceOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ocr_limit)],
)
async def upload(
    user: Uploader,
    db: DbSession,
    ctx: Ctx,
    background: BackgroundTasks,
    file: Annotated[UploadFile, File(description="Photo (JPEG/PNG/WebP) or PDF, max 10 MB")],
) -> InvoiceOut:
    """Upload a supplier invoice. It is read in the background; poll until NEEDS_REVIEW."""
    data = await file.read(invoice_service.MAX_BYTES + 1)
    inv = invoice_service.upload(db, data, file.filename or "", user, ctx)
    _run_inline_if_no_worker(db, background, inv.id)
    return _out(inv)


def _run_inline_if_no_worker(db: DbSession, background: BackgroundTasks, invoice_id: int) -> None:
    job_id = invoice_service.job_to_run_inline(db, invoice_id)
    if job_id is not None:
        background.add_task(job_service.run_now, job_id)


@router.get("", response_model=Page[InvoiceSummary])
def list_invoices(
    _: Reader,
    db: DbSession,
    pagination: Pagination,
    status_filter: Annotated[
        Literal["OPEN", "QUEUED", "PROCESSING", "NEEDS_REVIEW", "APPROVED", "REJECTED", "FAILED"]
        | None,
        Query(alias="status"),
    ] = None,
) -> Page[InvoiceSummary]:
    rows, total = invoice_service.list_invoices(db, pagination, status=status_filter)
    return Page.build([summary(r) for r in rows], total, pagination)


@router.get("/stats", response_model=InvoiceStats)
def invoice_stats(_: Reader, db: DbSession) -> InvoiceStats:
    """Counts by status and how often reviewers had to correct the OCR (real accuracy)."""
    return InvoiceStats.model_validate(invoice_service.stats(db))


@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: int, _: Reader, db: DbSession) -> InvoiceOut:
    return _out(invoice_service.get(db, invoice_id))


@router.get("/{invoice_id}/pages/{page}", response_class=FileResponse)
def page_image(invoice_id: int, page: int, _: Reader, db: DbSession) -> FileResponse:
    inv = invoice_service.get(db, invoice_id)
    return FileResponse(
        invoice_service.page_path(inv, page),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=600"},
    )


@router.get("/{invoice_id}/original", response_class=FileResponse)
def original(invoice_id: int, _: Reader, db: DbSession) -> FileResponse:
    inv = invoice_service.get(db, invoice_id)
    return FileResponse(
        get_settings().storage_dir / inv.file_path,
        media_type=inv.mime_type,
        filename=inv.original_filename,
        headers={"Cache-Control": "private, no-store"},
    )


@router.put("/{invoice_id}", response_model=InvoiceOut)
def save_review(
    invoice_id: int, body: InvoiceReview, user: Reader, db: DbSession, ctx: Ctx
) -> InvoiceOut:
    """Save the reviewer's corrections. Stock is not changed until approval."""
    inv = invoice_service.get(db, invoice_id)
    return _out(invoice_service.save_review(db, inv, body, user, ctx))


@router.post("/{invoice_id}/supplier", response_model=InvoiceOut)
def add_supplier(
    invoice_id: int, body: InvoiceSupplierIn, user: SupplierAdder, db: DbSession, ctx: Ctx
) -> InvoiceOut:
    """Add the supplier printed on the invoice to the supplier list and link it.

    An existing supplier with the same name or KRA PIN is linked instead of duplicated."""
    if not ({P.INVOICES_UPLOAD.value, P.INVOICES_APPROVE.value} & user.permission_codes):
        raise PermissionDenied("You do not have permission to review invoices.")
    inv = invoice_service.get(db, invoice_id)
    return _out(invoice_service.add_supplier(db, inv, body, user, ctx))


@router.post("/{invoice_id}/approve", response_model=InvoiceOut)
def approve(
    invoice_id: int, body: InvoiceApprove, user: Approver, db: DbSession, ctx: Ctx
) -> InvoiceOut:
    """Receive the reviewed invoice into stock (creates a goods-received note)."""
    inv = invoice_service.get(db, invoice_id)
    return _out(invoice_service.approve(db, inv, body, user, ctx))


@router.post("/{invoice_id}/archive", response_model=InvoiceOut)
def archive(invoice_id: int, _: Approver, db: DbSession) -> InvoiceOut:
    """File (or re-try filing) an approved invoice in the document archive."""
    inv = invoice_service.get(db, invoice_id)
    return _out(archive_service.retry(db, inv))


@router.post("/{invoice_id}/reject", response_model=InvoiceOut)
def reject(
    invoice_id: int, body: InvoiceReject, user: Approver, db: DbSession, ctx: Ctx
) -> InvoiceOut:
    inv = invoice_service.get(db, invoice_id)
    return _out(invoice_service.reject(db, inv, body.note, user, ctx))


@router.post(
    "/{invoice_id}/reprocess", response_model=InvoiceOut, dependencies=[Depends(ocr_limit)]
)
def reprocess(
    invoice_id: int, user: Uploader, db: DbSession, ctx: Ctx, background: BackgroundTasks
) -> InvoiceOut:
    """Read the document again (e.g. after adding the supplier or products)."""
    inv = invoice_service.reprocess(db, invoice_service.get(db, invoice_id), user, ctx)
    _run_inline_if_no_worker(db, background, inv.id)
    return _out(inv)
