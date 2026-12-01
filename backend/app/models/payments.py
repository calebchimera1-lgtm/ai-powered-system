"""M-Pesa STK push ("Lipa Na M-Pesa Online") payment requests.

A row is created when the till sends a payment prompt to a customer's phone. Safaricom then
reports the outcome by callback, or the app asks for it (STK query). A successful payment
can be attached to exactly one sale.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.auth import User
from app.models.base import Base, IdMixin, TimestampMixin
from app.models.catalog import Money

MPESA_STATUSES = ("PENDING", "SUCCESS", "FAILED", "CANCELLED", "TIMEOUT")


class MpesaPayment(IdMixin, TimestampMixin, Base):
    __tablename__ = "mpesa_payments"
    __table_args__ = (
        CheckConstraint(f"status IN {MPESA_STATUSES!r}", name="status_valid"),
        CheckConstraint("amount > 0", name="amount_positive"),
        Index("ix_mpesa_payments_initiated_by_created", "initiated_by_id", "created_at"),
    )

    # Safaricom's ids for the request; checkout_request_id is how callbacks find the row.
    checkout_request_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    merchant_request_id: Mapped[str | None] = mapped_column(String(64))
    phone: Mapped[str] = mapped_column(String(12), nullable=False)  # 2547XXXXXXXX
    amount: Mapped[int] = mapped_column(Integer, nullable=False)  # whole shillings (M-Pesa rule)
    sale_total: Mapped[Decimal] = mapped_column(Money, nullable=False)
    account_reference: Mapped[str] = mapped_column(String(12), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="PENDING")
    result_code: Mapped[str | None] = mapped_column(String(20))
    result_desc: Mapped[str | None] = mapped_column(String(255))
    mpesa_receipt_number: Mapped[str | None] = mapped_column(String(20), unique=True)
    paid_phone: Mapped[str | None] = mapped_column(String(15))
    initiated_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    sale_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sales.id", ondelete="RESTRICT"), unique=True
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    callback_payload: Mapped[dict | None] = mapped_column(JSONB)

    initiated_by: Mapped[User] = relationship(lazy="joined")


IMPORT_STATUSES = ("QUEUED", "RUNNING", "DONE", "FAILED")


class MpesaStatementImport(IdMixin, TimestampMixin, Base):
    """One uploaded M-Pesa statement (CSV, Excel or PDF from the M-Pesa portal).

    Rows are read in the background in batches; the counts show progress and the result.
    """

    __tablename__ = "mpesa_statement_imports"
    __table_args__ = (CheckConstraint(f"status IN {IMPORT_STATUSES!r}", name="status_valid"),)

    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(10), nullable=False)  # csv, xlsx, pdf
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="QUEUED")
    rows_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    imported: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    flagged: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unmatched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cash_in: Mapped[Decimal] = mapped_column(Money, nullable=False, default=0)
    cash_out: Mapped[Decimal] = mapped_column(Money, nullable=False, default=0)
    # Rows set aside for a person to check: [{"row", "receipt", "reason"}], first 200.
    problems: Mapped[list | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(String(500))
    uploaded_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    uploaded_by: Mapped[User] = relationship(lazy="joined")


TXN_DIRECTIONS = ("IN", "OUT")
TXN_CATEGORIES = ("CUSTOMER_PAYMENT", "SUPPLIER_PAYMENT", "CHARGE", "OTHER")
TXN_MATCH = ("MATCHED", "UNMATCHED")


class MpesaTransaction(IdMixin, Base):
    """One completed M-Pesa transaction from a statement. The receipt number is unique,
    so the same transaction can never be stored twice, whichever statement it came in."""

    __tablename__ = "mpesa_transactions"
    __table_args__ = (
        CheckConstraint(f"direction IN {TXN_DIRECTIONS!r}", name="direction_valid"),
        CheckConstraint(f"category IN {TXN_CATEGORIES!r}", name="category_valid"),
        CheckConstraint(f"match_status IN {TXN_MATCH!r}", name="match_valid"),
        Index("ix_mpesa_transactions_completed_at", "completed_at"),
    )

    receipt_no: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    details: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    direction: Mapped[str] = mapped_column(String(3), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    balance: Mapped[Decimal | None] = mapped_column(Money)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    match_status: Mapped[str] = mapped_column(String(10), nullable=False)
    sale_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sales.id", ondelete="SET NULL"), unique=True
    )
    supplier_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("suppliers.id", ondelete="SET NULL")
    )
    import_id: Mapped[int] = mapped_column(
        ForeignKey("mpesa_statement_imports.id", ondelete="CASCADE"), nullable=False, index=True
    )
