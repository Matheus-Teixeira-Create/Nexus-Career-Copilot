"""Adiciona registro, snapshot e histórico de candidaturas."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3e84a19c72bf"
down_revision: Union[str, None] = "74be219a55cd"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "applications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("vacancy_id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=True),
        sa.Column("vacancy_title", sa.String(length=200), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=True),
        sa.Column("platform", sa.String(length=100), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("applied_at", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("outcome", sa.String(length=2000), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('preparing', 'ready_to_submit', 'submitted', 'under_review', "
            "'interview', 'rejected', 'cancelled', 'submission_error')",
            name="ck_applications_status",
        ),
        sa.CheckConstraint("version >= 1", name="ck_applications_version_positive"),
        sa.CheckConstraint(
            "status != 'submitted' OR applied_at IS NOT NULL",
            name="ck_applications_submitted_has_applied_at",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vacancy_id"], ["job_vacancies.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["draft_id"], ["application_drafts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_applications_user_created", "applications", ["user_id", "created_at"])
    op.create_index(
        "uq_applications_active_user_vacancy", "applications", ["user_id", "vacancy_id"],
        unique=True, sqlite_where=sa.text("status NOT IN ('rejected', 'cancelled')"),
        postgresql_where=sa.text("status NOT IN ('rejected', 'cancelled')"),
    )
    op.create_table(
        "application_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("item_type", sa.String(length=30), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_application_snapshots_application", "application_snapshots", ["application_id"])
    op.create_table(
        "application_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("previous_status", sa.String(length=30), nullable=True),
        sa.Column("new_status", sa.String(length=30), nullable=True),
        sa.Column("changed_fields", sa.JSON(), nullable=False),
        sa.Column("origin", sa.String(length=20), server_default="user", nullable=False),
        sa.CheckConstraint("origin = 'user'", name="ck_application_history_origin_user"),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_application_history_application_time", "application_history", ["application_id", "occurred_at"]
    )


def downgrade() -> None:
    connection = op.get_bind()
    count = connection.execute(sa.text("SELECT COUNT(*) FROM applications")).scalar_one()
    if count:
        raise RuntimeError(
            "Downgrade bloqueado: existem candidaturas e snapshots/históricos associados. "
            "Faça e valide backup recuperável antes de uma remoção deliberada."
        )
    op.drop_index("ix_application_history_application_time", table_name="application_history")
    op.drop_table("application_history")
    op.drop_index("ix_application_snapshots_application", table_name="application_snapshots")
    op.drop_table("application_snapshots")
    op.drop_index("uq_applications_active_user_vacancy", table_name="applications")
    op.drop_index("ix_applications_user_created", table_name="applications")
    op.drop_table("applications")
