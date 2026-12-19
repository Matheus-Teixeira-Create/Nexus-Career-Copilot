"""Adiciona identidades sociais e pedidos de exclusão de conta sem senha.

Cria as tabelas social_identities (vínculo conta Nexus x provedor/subject)
e account_delete_requests (link de uso único para exclusão sem senha).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "n5o6p7q8r9s0"
down_revision: Union[str, None] = "b3c4d5e6f7g8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "social_identities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("subject", sa.String(length=120), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider", "subject", name="uq_social_identity_provider_subject"
        ),
        sa.UniqueConstraint(
            "user_id", "provider", name="uq_social_identity_user_provider"
        ),
    )
    op.create_index("ix_social_identities_user_id", "social_identities", ["user_id"])

    op.create_table(
        "account_delete_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "token_hash", name="uq_account_delete_request_token_hash"
        ),
    )
    op.create_index(
        "ix_account_delete_requests_user_id",
        "account_delete_requests",
        ["user_id"],
    )
    op.create_index(
        "ix_account_delete_requests_expires_at",
        "account_delete_requests",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_account_delete_requests_expires_at",
        table_name="account_delete_requests",
    )
    op.drop_index(
        "ix_account_delete_requests_user_id",
        table_name="account_delete_requests",
    )
    op.drop_table("account_delete_requests")
    op.drop_index("ix_social_identities_user_id", table_name="social_identities")
    op.drop_table("social_identities")
