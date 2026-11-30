"""AI provider settings: let an administrator choose any AI service and key on screen.

Adds one table; nothing existing changes. Without a row, .env settings apply as before.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("base_url", sa.String(300)),
        sa.Column("api_key_encrypted", sa.Text()),
        sa.Column("effort", sa.String(10), nullable=False, server_default="medium"),
        sa.Column("invoice_reading", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_by_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL", name=op.f("fk_ai_settings_updated_by_id_users")
            ),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("id = 1", name=op.f("ck_ai_settings_single_row")),
    )


def downgrade() -> None:
    op.drop_table("ai_settings")
