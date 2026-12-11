"""Renomeia a tabela de atividades legada para Nexus sem perder dados."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d92f15a6c804"
down_revision: Union[str, None] = "bc73a91d2e10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_CHECKS = (
    (
        "ck_agent_activity_items_count_nonnegative",
        "ck_nexus_activity_items_count_nonnegative",
        "items_count IS NULL OR items_count >= 0",
    ),
    (
        "ck_agent_activity_type",
        "ck_nexus_activity_type",
        "activity_type IN ('job_search', 'compatibility_analysis', 'draft_prepared')",
    ),
    (
        "ck_agent_activity_result",
        "ck_nexus_activity_result",
        "result IN ('success', 'failed', 'blocked')",
    ),
    (
        "ck_agent_activity_reason_code",
        "ck_nexus_activity_reason_code",
        "reason_code IS NULL OR reason_code IN "
        "('no_providers_configured', 'profile_missing', 'criteria_missing', 'vacancy_not_found', "
        "'providers_unavailable', 'partial_provider_failure', 'draft_preparation_failed', 'draft_conflict')",
    ),
)


def _rename_check_constraints(*, reverse: bool = False) -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("nexus_activities", recreate="always") as batch_op:
            for old_name, new_name, _expression in _CHECKS:
                source, target = (new_name, old_name) if reverse else (old_name, new_name)
                batch_op.drop_constraint(source, type_="check")
                expression = next(expr for old, new, expr in _CHECKS if (new if reverse else old) == source)
                batch_op.create_check_constraint(target, expression)
        return

    for old_name, new_name, _expression in _CHECKS:
        source, target = (new_name, old_name) if reverse else (old_name, new_name)
        op.execute(sa.text(
            f"ALTER TABLE nexus_activities RENAME CONSTRAINT {source} TO {target}"
        ))


def upgrade() -> None:
    op.rename_table("agent_activities", "nexus_activities")
    op.drop_index("ix_agent_activities_user_occurred", table_name="nexus_activities")
    _rename_check_constraints()
    op.create_index(
        "ix_nexus_activities_user_occurred", "nexus_activities", ["user_id", "occurred_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_nexus_activities_user_occurred", table_name="nexus_activities")
    _rename_check_constraints(reverse=True)
    op.rename_table("nexus_activities", "agent_activities")
    op.create_index(
        "ix_agent_activities_user_occurred", "agent_activities", ["user_id", "occurred_at"]
    )
