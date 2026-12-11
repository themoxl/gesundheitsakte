"""hearing and vestibular test measurements on procedures

Revision ID: 48d97a1c60ee
Revises: 603b63e8a4b1
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "48d97a1c60ee"
down_revision: str | Sequence[str] | None = "603b63e8a4b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "procedures_procedure",
        sa.Column("hearing_measurements", sa.JSON(none_as_null=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("procedures_procedure", "hearing_measurements")
