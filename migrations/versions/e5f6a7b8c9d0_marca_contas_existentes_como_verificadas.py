"""Marca contas já existentes como verificadas para não bloquear o login.

Revisão anterior: f4a7b2c9d1e0 (rate limiting persistente).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, None] = "f4a7b2c9d1e0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.text("UPDATE users SET email_verified = true WHERE email_verified = false")
    )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(
        sa.text("UPDATE users SET email_verified = false")
    )