"""Adiciona tabela persistente de eventos de rate limiting."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f4a7b2c9d1e0"
down_revision: Union[str, None] = "d92f15a6c804"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=512), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hits", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_rate_limit_events_key_window",
        "rate_limit_events",
        ["key", "window_end"],
        unique=True,
    )
    op.create_index("ix_rate_limit_events_key", "rate_limit_events", ["key"])
    op.create_index(
        "ix_rate_limit_events_window_end", "rate_limit_events", ["window_end"]
    )


def downgrade() -> None:
    op.drop_index("ix_rate_limit_events_window_end", table_name="rate_limit_events")
    op.drop_index("ix_rate_limit_events_key", table_name="rate_limit_events")
    op.drop_index("uq_rate_limit_events_key_window", table_name="rate_limit_events")
    op.drop_table("rate_limit_events")
