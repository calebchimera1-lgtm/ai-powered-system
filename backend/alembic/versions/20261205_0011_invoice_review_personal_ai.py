"""Invoice review helpers and personal AI keys.

- invoices: the VAT rate the reviewer chose and the payment due date;
- invoice_items: the new shelf price (and profit %) to set when the invoice is approved;
- ai_settings: whether staff may use their own AI key, and whether those keys may point at
  their own addresses (local models such as Ollama or LM Studio);
- user_ai_settings: one optional personal AI service per user (key encrypted).

Only adds nullable columns, columns with defaults and one table.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("vat_rate", sa.Numeric(5, 2)))
    op.add_column("invoices", sa.Column("due_date", sa.Date()))
    op.create_check_constraint(
        op.f("ck_invoices_vat_rate_range"),
        "invoices",
        "vat_rate IS NULL OR (vat_rate >= 0 AND vat_rate <= 100)",
    )
    op.add_column("invoice_items", sa.Column("selling_price", sa.Numeric(14, 2)))
    op.add_column("invoice_items", sa.Column("profit_percent", sa.Numeric(7, 2)))
    op.create_check_constraint(
        op.f("ck_invoice_items_selling_price_ok"),
        "invoice_items",
        "selling_price IS NULL OR selling_price >= 0",
    )
    op.add_column(
        "ai_settings",
        sa.Column("allow_personal_keys", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "ai_settings",
        sa.Column(
            "allow_personal_addresses", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.create_table(
        "user_ai_settings",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name=op.f("fk_user_ai_settings_user_id_users")
            ),
            primary_key=True,
        ),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("base_url", sa.String(300)),
        sa.Column("api_key_encrypted", sa.Text()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("user_ai_settings")
    op.drop_column("ai_settings", "allow_personal_addresses")
    op.drop_column("ai_settings", "allow_personal_keys")
    op.drop_constraint(op.f("ck_invoice_items_selling_price_ok"), "invoice_items", type_="check")
    op.drop_column("invoice_items", "profit_percent")
    op.drop_column("invoice_items", "selling_price")
    op.drop_constraint(op.f("ck_invoices_vat_rate_range"), "invoices", type_="check")
    op.drop_column("invoices", "due_date")
    op.drop_column("invoices", "vat_rate")
