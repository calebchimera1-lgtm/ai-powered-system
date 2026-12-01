"""M-Pesa statement import (Algorithm 1 in the project documentation).

A manager uploads a statement downloaded from the M-Pesa portal: CSV, Excel or PDF, with
thousands of rows. A background job reads it in batches of 500 rows so the app stays
responsive. For each row:

  a. a receipt number already stored (in this or an earlier statement) is skipped as a
     duplicate;
  b. a row whose status is not "Completed" is set aside for a person to check;
  c. money in (Paid In > 0) is cash in, otherwise cash out;
  d. the row is classified: customer payment, supplier payment, charge or other;
  e. it is matched to a sale (same M-Pesa receipt number, or same amount within 30 minutes)
     or to a supplier (the supplier's name in the details);
  f. it is saved with its match status.

The totals (imported, duplicates, set aside, matched, unmatched, cash in and out) are shown
when the job ends.
"""

import csv
import io
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from rapidfuzz import fuzz
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, ValidationFailed
from app.models import MpesaStatementImport, MpesaTransaction, Sale, Supplier, User
from app.schemas.common import PageParams
from app.services import audit_service, job_service
from app.services.audit_service import RequestContext

logger = logging.getLogger(__name__)

JOB = "mpesa.statement_import"
BATCH = 500
MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 100_000
MAX_PROBLEMS = 200
MATCH_WINDOW = timedelta(minutes=30)

# Column names as the M-Pesa portal writes them (personal and business statements).
COLUMNS = {
    "receipt": ("receipt no", "receipt no.", "receipt number", "transaction id", "receipt"),
    "time": ("completion time", "completed time", "date", "transaction date"),
    "details": ("details", "description", "transaction details"),
    "status": ("transaction status", "status"),
    "paid_in": ("paid in", "money in", "credit"),
    "withdrawn": ("withdrawn", "paid out", "money out", "debit", "withdrawal"),
    "balance": ("balance",),
}


@dataclass
class Row:
    number: int
    receipt: str
    time: datetime | None
    details: str
    status: str
    paid_in: Decimal
    withdrawn: Decimal
    balance: Decimal | None


# --- Reading files ----------------------------------------------------------------------


def _key(cell: Any) -> str:
    return re.sub(r"\s+", " ", str(cell or "").strip().lower())


def _header_map(cells: list[Any]) -> dict[str, int] | None:
    names = [_key(c) for c in cells]
    found: dict[str, int] = {}
    for field, options in COLUMNS.items():
        for i, n in enumerate(names):
            if n in options or (field == "receipt" and n.startswith("receipt")):
                found.setdefault(field, i)
                break
    if {"receipt", "time"} <= found.keys() and ({"paid_in", "withdrawn"} & found.keys()):
        return found
    return None


def _money(v: Any) -> Decimal:
    t = str(v or "").replace(",", "").replace("KES", "").replace("Ksh", "").strip()
    if t in ("", "-"):
        return Decimal(0)
    try:
        return abs(Decimal(t)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return Decimal(0)


TIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%d.%m.%Y %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
)


def _time(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        dt = v
    else:
        t = re.sub(r"\s+", " ", str(v or "").strip())
        dt = None
        for fmt in TIME_FORMATS:
            try:
                dt = datetime.strptime(t, fmt)
                break
            except ValueError:
                continue
        if dt is None:
            return None
    if dt.tzinfo is None:  # the portal prints Kenyan time
        dt = dt.replace(tzinfo=ZoneInfo(get_settings().store_timezone))
    return dt


def _rows_from_table(rows: list[list[Any]]) -> list[Row]:
    header: dict[str, int] | None = None
    out: list[Row] = []
    for n, cells in enumerate(rows, 1):
        cells = list(cells)
        if header is None:
            header = _header_map(cells)
            continue
        if _header_map(cells):  # repeated header (each PDF page)
            continue

        def get(field: str, cells: list[Any] = cells, header: dict[str, int] = header) -> Any:
            i = header.get(field)
            return cells[i] if i is not None and i < len(cells) else None

        receipt = str(get("receipt") or "").strip().upper()
        if not receipt or not re.fullmatch(r"[A-Z0-9]{6,20}", receipt):
            continue  # blank lines, totals, wrapped text
        out.append(
            Row(
                number=n,
                receipt=receipt,
                time=_time(get("time")),
                details=re.sub(r"\s+", " ", str(get("details") or "")).strip()[:255],
                status=str(get("status") or "Completed").strip(),
                paid_in=_money(get("paid_in")),
                withdrawn=_money(get("withdrawn")),
                balance=_money(get("balance")) if get("balance") not in (None, "") else None,
            )
        )
    if header is None:
        raise ValidationFailed(
            "This does not look like an M-Pesa statement: no column called Receipt No. with "
            "Completion Time and Paid In / Withdrawn was found.",
            code="NOT_A_STATEMENT",
        )
    return out


LINE = re.compile(
    r"^(?P<receipt>[A-Z0-9]{8,12})\s+"
    r"(?P<time>\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}\s+\d{1,2}:\d{2}(?::\d{2})?)\s+"
    r"(?P<details>.*?)\s+"
    r"(?P<status>Completed|Failed|Cancelled|Pending|Reversed|Declined)\s+"
    r"(?P<amount>-?[\d,]+\.\d{2})(?:\s+(?P<balance>-?[\d,]+\.\d{2}))?\s*$",
    re.IGNORECASE,
)


def _rows_from_text(lines: list[str]) -> list[Row]:
    """Statement text line by line: receipt, time, details, status, amount, balance.
    Withdrawals are printed as negative amounts; a wrapped details line is joined to the
    row above."""
    out: list[Row] = []
    header_seen = False
    for n, line in enumerate(lines, 1):
        text = line.strip()
        if "receipt" in text.lower() and "completion" in text.lower():
            header_seen = True
            continue
        m = LINE.match(text)
        if m is None:
            if out and text and not re.match(r"^(page|total|disclaimer)", text, re.IGNORECASE):
                out[-1].details = (out[-1].details + " " + text)[:255]
            continue
        amount = m["amount"].replace(",", "")
        out.append(
            Row(
                number=n,
                receipt=m["receipt"].upper(),
                time=_time(m["time"]),
                details=m["details"].strip()[:255],
                status=m["status"].capitalize(),
                paid_in=_money(amount) if not amount.startswith("-") else Decimal(0),
                withdrawn=_money(amount) if amount.startswith("-") else Decimal(0),
                balance=_money(m["balance"]) if m["balance"] else None,
            )
        )
    if not header_seen or not out:
        raise ValidationFailed(
            "This does not look like an M-Pesa statement: no column called Receipt No. with "
            "Completion Time and Paid In / Withdrawn was found.",
            code="NOT_A_STATEMENT",
        )
    return out


def parse(data: bytes, file_type: str) -> list[Row]:
    if file_type == "csv":
        text = data.decode("utf-8-sig", errors="replace")
        return _rows_from_table(list(csv.reader(io.StringIO(text))))
    if file_type == "xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        table = [list(r) for ws in wb.worksheets for r in ws.iter_rows(values_only=True)]
        return _rows_from_table(table)
    if file_type == "pdf":
        import pdfplumber

        table: list[list[Any]] = []
        lines: list[str] = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages:
                for t in page.extract_tables():
                    table.extend(t)
                lines.extend((page.extract_text() or "").splitlines())
        try:
            return _rows_from_table(table)
        except ValidationFailed:
            return _rows_from_text(lines)  # a statement printed without ruling lines
    raise ValidationFailed("Upload the statement as CSV, Excel (.xlsx) or PDF.")


def _sniff(data: bytes, name: str) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return "xlsx"
    if name.lower().endswith((".csv", ".txt")) or b"," in data[:2000]:
        try:
            data[:4000].decode("utf-8")
            return "csv"
        except UnicodeDecodeError:
            pass
    raise ValidationFailed(
        "Upload the statement as CSV, Excel (.xlsx) or PDF.", code="UNSUPPORTED_FILE"
    )


# --- Upload and job ---------------------------------------------------------------------


def upload(
    db: Session, data: bytes, filename: str, user: User, ctx: RequestContext
) -> MpesaStatementImport:
    if not data:
        raise ValidationFailed("The file is empty.")
    if len(data) > MAX_BYTES:
        raise ValidationFailed("The file is larger than 20 MB.", code="FILE_TOO_LARGE")
    kind = _sniff(data, filename)
    rel = f"statements/{uuid.uuid4().hex}.{kind}"
    path = get_settings().storage_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    imp = MpesaStatementImport(
        file_name=Path(filename or f"statement.{kind}").name[:255],
        file_path=rel,
        file_type=kind,
        status="QUEUED",
        uploaded_by_id=user.id,
    )
    db.add(imp)
    db.flush()
    job_service.enqueue(db, JOB, {"import_id": imp.id}, max_attempts=1)
    audit_service.record(
        db,
        action="mpesa.statement_uploaded",
        actor=user,
        ctx=ctx,
        entity_type="mpesa_statement",
        entity_id=imp.id,
        after={"file": imp.file_name, "bytes": len(data)},
    )
    db.commit()
    db.refresh(imp)
    return imp


def _classify(row: Row, suppliers: list[tuple[int, str]]) -> tuple[str, int | None]:
    d = row.details.lower()
    if row.paid_in > 0:
        if "reversal" in d:
            return "OTHER", None
        return "CUSTOMER_PAYMENT", None
    if "charge" in d or "fee" in d:
        return "CHARGE", None
    best, score = None, 0.0
    for sid, name in suppliers:
        s = fuzz.partial_ratio(name.lower(), d)
        if s > score:
            best, score = sid, s
    if best is not None and score >= 88:
        return "SUPPLIER_PAYMENT", best
    return "OTHER", None


def _match_sale(db: Session, row: Row, taken: set[int]) -> int | None:
    """A sale paid with M-Pesa: the same receipt number, or the same amount (the prompt
    rounds cents up) within 30 minutes. Each sale is matched once."""
    sale_id = db.scalar(
        select(Sale.id).where(Sale.payment_reference == row.receipt, Sale.status == "COMPLETED")
    )
    if sale_id and sale_id not in taken:
        return sale_id
    if row.time is None:
        return None
    candidates = db.scalars(
        select(Sale.id)
        .where(
            Sale.payment_method == "MPESA",
            Sale.status == "COMPLETED",
            Sale.sold_at.between(row.time - MATCH_WINDOW, row.time + MATCH_WINDOW),
            Sale.grand_total > row.paid_in - 1,
            Sale.grand_total <= row.paid_in,
        )
        .order_by(func.abs(func.extract("epoch", Sale.sold_at - row.time)))
    ).all()
    already = (
        set(
            db.scalars(
                select(MpesaTransaction.sale_id).where(MpesaTransaction.sale_id.in_(candidates))
            )
        )
        if candidates
        else set()
    )
    for sid in candidates:
        if sid not in taken and sid not in already:
            return sid
    return None


def process(db: Session, import_id: int) -> dict[str, Any]:
    imp = db.get(MpesaStatementImport, import_id)
    if imp is None:
        return {"skipped": "import deleted"}
    imp.status = "RUNNING"
    db.commit()
    try:
        data = (get_settings().storage_dir / imp.file_path).read_bytes()
        rows = parse(data, imp.file_type)
    except ValidationFailed as exc:
        imp.status, imp.error, imp.finished_at = "FAILED", str(exc)[:500], datetime.now(UTC)
        db.commit()
        return {"failed": str(exc)}
    except Exception as exc:
        logger.exception("Statement %s could not be read", import_id)
        imp.status, imp.finished_at = "FAILED", datetime.now(UTC)
        imp.error = f"The file could not be read ({exc.__class__.__name__})."
        db.commit()
        return {"failed": imp.error}
    if len(rows) > MAX_ROWS:
        imp.status, imp.finished_at = "FAILED", datetime.now(UTC)
        imp.error = f"The statement has more than {MAX_ROWS:,} rows; split it by date."
        db.commit()
        return {"failed": imp.error}

    imp.rows_total = len(rows)
    db.commit()
    suppliers = [(s.id, s.name) for s in db.scalars(select(Supplier).where(Supplier.is_active))]
    seen: set[str] = set()
    taken: set[int] = set()
    problems: list[dict[str, Any]] = []

    for start in range(0, len(rows), BATCH):
        batch = rows[start : start + BATCH]
        existing = set(
            db.scalars(
                select(MpesaTransaction.receipt_no).where(
                    MpesaTransaction.receipt_no.in_([r.receipt for r in batch])
                )
            )
        )
        for row in batch:
            if row.receipt in existing or row.receipt in seen:
                imp.duplicates += 1
                continue
            seen.add(row.receipt)
            reason = None
            if row.status.lower() != "completed":
                reason = f"status is {row.status or 'blank'}"
            elif row.time is None:
                reason = "the completion time could not be read"
            elif row.paid_in <= 0 and row.withdrawn <= 0:
                reason = "no amount"
            if reason:
                imp.flagged += 1
                if len(problems) < MAX_PROBLEMS:
                    problems.append({"row": row.number, "receipt": row.receipt, "reason": reason})
                continue
            direction = "IN" if row.paid_in > 0 else "OUT"
            amount = row.paid_in if direction == "IN" else row.withdrawn
            category, supplier_id = _classify(row, suppliers)
            sale_id = _match_sale(db, row, taken) if category == "CUSTOMER_PAYMENT" else None
            if sale_id:
                taken.add(sale_id)
            matched = bool(sale_id or supplier_id)
            db.add(
                MpesaTransaction(
                    receipt_no=row.receipt,
                    completed_at=row.time,
                    details=row.details,
                    direction=direction,
                    amount=amount,
                    balance=row.balance,
                    category=category,
                    match_status="MATCHED" if matched else "UNMATCHED",
                    sale_id=sale_id,
                    supplier_id=supplier_id,
                    import_id=imp.id,
                )
            )
            imp.imported += 1
            imp.matched += matched
            imp.unmatched += not matched
            if direction == "IN":
                imp.cash_in += amount
            else:
                imp.cash_out += amount
        imp.rows_done = min(start + BATCH, len(rows))
        imp.problems = problems or None
        db.commit()  # progress is visible after every batch

    imp.status, imp.finished_at = "DONE", datetime.now(UTC)
    db.commit()
    return {"imported": imp.imported, "duplicates": imp.duplicates, "flagged": imp.flagged}


# --- Reading results --------------------------------------------------------------------


def get(db: Session, import_id: int) -> MpesaStatementImport:
    imp = db.get(MpesaStatementImport, import_id)
    if imp is None:
        raise NotFoundError("Statement not found.")
    return imp


def list_imports(db: Session, params: PageParams) -> tuple[list[MpesaStatementImport], int]:
    total = db.scalar(select(func.count(MpesaStatementImport.id))) or 0
    rows = db.scalars(
        select(MpesaStatementImport)
        .order_by(MpesaStatementImport.id.desc())
        .offset(params.offset)
        .limit(params.page_size)
    ).all()
    return list(rows), total


def list_transactions(
    db: Session,
    params: PageParams,
    *,
    import_id: int | None = None,
    direction: str | None = None,
    category: str | None = None,
    match_status: str | None = None,
) -> tuple[list[MpesaTransaction], int]:
    stmt = select(MpesaTransaction)
    if import_id:
        stmt = stmt.where(MpesaTransaction.import_id == import_id)
    if direction:
        stmt = stmt.where(MpesaTransaction.direction == direction)
    if category:
        stmt = stmt.where(MpesaTransaction.category == category)
    if match_status:
        stmt = stmt.where(MpesaTransaction.match_status == match_status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(MpesaTransaction.completed_at.desc(), MpesaTransaction.id.desc())
        .offset(params.offset)
        .limit(params.page_size)
    ).all()
    return list(rows), total
