"""Cria tabelas de criação conversacional de currículo e versões (Issue #38)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "j8k9l0m1n2o3"
down_revision: Union[str, None] = "i7j8k9l0m1n2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "curriculum_conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("messages_json", sa.JSON(), nullable=False),
        sa.Column("draft_json", sa.JSON(), nullable=False),
        sa.Column("questions_json", sa.JSON(), nullable=False),
        sa.Column("summary", sa.String(length=2000), nullable=True),
        sa.Column("ai_provider_used", sa.String(length=60), nullable=True),
        sa.Column("ai_model_used", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_curriculum_conversations_user_id",
        "curriculum_conversations",
        ["user_id"],
    )
    op.create_index(
        "ix_curriculum_conversations_updated_at",
        "curriculum_conversations",
        ["updated_at"],
    )

    op.create_table(
        "curriculum_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("target_role", sa.String(length=160), nullable=True),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["curriculum_conversations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["document_id"], ["user_documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_curriculum_versions_user_id",
        "curriculum_versions",
        ["user_id"],
    )
    op.create_index(
        "ix_curriculum_versions_conversation_id",
        "curriculum_versions",
        ["conversation_id"],
    )
    op.create_index(
        "ix_curriculum_versions_document_id",
        "curriculum_versions",
        ["document_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_curriculum_versions_document_id", table_name="curriculum_versions")
    op.drop_index("ix_curriculum_versions_conversation_id", table_name="curriculum_versions")
    op.drop_index("ix_curriculum_versions_user_id", table_name="curriculum_versions")
    op.drop_table("curriculum_versions")
    op.drop_index("ix_curriculum_conversations_updated_at", table_name="curriculum_conversations")
    op.drop_index("ix_curriculum_conversations_user_id", table_name="curriculum_conversations")
    op.drop_table("curriculum_conversations")
