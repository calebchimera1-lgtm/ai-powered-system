"""M-Pesa statement import: uploaded statements and the transactions read from them.

Adds two new tables; nothing existing changes.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(14, 2)


def upgrade() -> None:
    op.create_table(
        "mpesa_statement_imports",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_path", sa.String(255), nullable=False),
        sa.Column("file_type", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        *[
            sa.Column(c, sa.Integer(), nullable=False, server_default="0")
            for c in (
                "rows_total",
                "rows_done",
                "imported",
                "duplicates",
                "flagged",
                "matched",
                "unmatched",
            )
        ],
        sa.Column("cash_in", MONEY, nullable=False, server_default="0"),
        sa.Column("cash_out", MONEY, nullable=False, server_default="0"),
        sa.Column("problems", JSONB()),
        sa.Column("error", sa.String(500)),
        sa.Column(
            "uploaded_by_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id",
                ondelete="RESTRICT",
                name="fk_mpesa_statement_imports_uploaded_by_id_users",
            ),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_mpesa_statement_imports"),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'RUNNING', 'DONE', 'FAILED')",
            name="ck_mpesa_statement_imports_status_valid",
        ),
    )
    op.create_table(
        "mpesa_transactions",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("receipt_no", sa.String(20), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("details", sa.String(255), nullable=False),
        sa.Column("direction", sa.String(3), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("balance", MONEY),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("match_status", sa.String(10), nullable=False),
        sa.Column(
            "sale_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "sales.id", ondelete="SET NULL", name="fk_mpesa_transactions_sale_id_sales"
            ),
        ),
        sa.Column(
            "supplier_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "suppliers.id",
                ondelete="SET NULL",
                name="fk_mpesa_transactions_supplier_id_suppliers",
            ),
        ),
        sa.Column(
            "import_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "mpesa_statement_imports.id",
                ondelete="CASCADE",
                name="fk_mpesa_transactions_import_id_mpesa_statement_imports",
            ),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_mpesa_transactions"),
        sa.UniqueConstraint("receipt_no", name="uq_mpesa_transactions_receipt_no"),
        sa.UniqueConstraint("sale_id", name="uq_mpesa_transactions_sale_id"),
        sa.CheckConstraint(
            "direction IN ('IN', 'OUT')", name="ck_mpesa_transactions_direction_valid"
        ),
        sa.CheckConstraint(
            "category IN ('CUSTOMER_PAYMENT', 'SUPPLIER_PAYMENT', 'CHARGE', 'OTHER')",
            name="ck_mpesa_transactions_category_valid",
        ),
        sa.CheckConstraint(
            "match_status IN ('MATCHED', 'UNMATCHED')", name="ck_mpesa_transactions_match_valid"
        ),
    )
    op.create_index("ix_mpesa_transactions_completed_at", "mpesa_transactions", ["completed_at"])
    op.create_index("ix_mpesa_transactions_import_id", "mpesa_transactions", ["import_id"])


def downgrade() -> None:
    op.drop_table("mpesa_transactions")
    op.drop_table("mpesa_statement_imports")
