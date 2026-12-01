from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel
from app.schemas.stock import UserBrief

Money = Annotated[Decimal, Field(gt=0, le=Decimal("250000"), decimal_places=2)]  # M-Pesa max


class StkPushRequest(BaseModel):
    phone: str = Field(..., min_length=9, max_length=20, description="Customer's M-Pesa number")
    amount: Money = Field(..., description="Sale total in KES; rounded up to whole shillings")


class MpesaPaymentOut(ORMModel):
    id: int
    status: str
    amount: int
    phone: str
    result_desc: str | None
    mpesa_receipt_number: str | None
    created_at: datetime
    completed_at: datetime | None


class StatementImportOut(ORMModel):
    id: int
    file_name: str
    file_type: str
    status: str
    rows_total: int
    rows_done: int
    imported: int
    duplicates: int
    flagged: int
    matched: int
    unmatched: int
    cash_in: Decimal
    cash_out: Decimal
    problems: list[dict] | None
    error: str | None
    uploaded_by: UserBrief
    created_at: datetime
    finished_at: datetime | None


class MpesaTransactionOut(ORMModel):
    id: int
    receipt_no: str
    completed_at: datetime
    details: str
    direction: str
    amount: Decimal
    balance: Decimal | None
    category: str
    match_status: str
    sale_id: int | None
    supplier_id: int | None
    import_id: int
