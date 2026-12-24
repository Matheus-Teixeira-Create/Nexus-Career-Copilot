"""Contador atômico de cota diária de IA (individual e global).

Cria a tabela ai_daily_quota usada para bloqueio pessimista em transação,
impedindo que requisições simultâneas ultrapassem os limites individuais
e globais, de forma compatível com SQLite e PostgreSQL.

Armazena apenas contadores técnicos; nunca conteúdo do usuário.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, None] = "z1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# UUID reservado para representar a cota global compartilhada (sem owner).
GLOBAL_QUOTA_USER_ID = "00000000-0000-0000-0000-000000000000"


def upgrade() -> None:
    op.create_table(
        "ai_daily_quota",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("quota_type", sa.String(length=20), nullable=False),
        sa.Column("utc_day", sa.Date(), nullable=False),
        sa.Column(
            "count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "quota_type",
            "utc_day",
            name="uq_ai_daily_quota_user_type_day",
        ),
    )
    op.create_index(
        "ix_ai_daily_quota_user_day",
        "ai_daily_quota",
        ["user_id", "utc_day"],
    )
    op.create_index(
        "ix_ai_daily_quota_type_day",
        "ai_daily_quota",
        ["quota_type", "utc_day"],
    )


def downgrade() -> None:
    op.drop_index("ix_ai_daily_quota_type_day", table_name="ai_daily_quota")
    op.drop_index("ix_ai_daily_quota_user_day", table_name="ai_daily_quota")
    op.drop_table("ai_daily_quota")
