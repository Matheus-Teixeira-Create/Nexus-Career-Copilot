"""Cria tabelas de documentos profissionais privados (Issue #37)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "i7j8k9l0m1n2"
down_revision: Union[str, None] = "h60a1b2c3d4e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.String(length=500), nullable=False),
        sa.Column("document_type", sa.String(length=30), nullable=False, server_default="document"),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "document_type IN ('curriculum', 'document')",
            name="ck_user_documents_document_type",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_user_documents_user_id",
        "user_documents",
        ["user_id"],
    )
    op.create_index(
        "ix_user_documents_uploaded_at",
        "user_documents",
        ["uploaded_at"],
    )

    op.create_table(
        "document_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.String(length=500), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["user_documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_document_versions_document_id",
        "document_versions",
        ["document_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_document_versions_document_id",
        table_name="document_versions",
    )
    op.drop_table("document_versions")
    op.drop_index(
        "ix_user_documents_uploaded_at",
        table_name="user_documents",
    )
    op.drop_index(
        "ix_user_documents_user_id",
        table_name="user_documents",
    )
    op.drop_table("user_documents")
