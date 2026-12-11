"""manual body-area assignments

Revision ID: 603b63e8a4b1
Revises: af4ab1500f3f
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "603b63e8a4b1"
down_revision: str | Sequence[str] | None = "af4ab1500f3f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "body_override",
        sa.Column("id", sa.String(32), nullable=False),
        sa.Column("person_id", sa.String(32), nullable=False),
        sa.Column("ref_type", sa.String(64), nullable=False),
        sa.Column("ref_id", sa.String(128), nullable=False),
        sa.Column("assignments", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["person_id"], ["person.id"], name=op.f("fk_body_override_person_id_person"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_body_override")),
        sa.UniqueConstraint(
            "person_id", "ref_type", "ref_id", name=op.f("uq_body_override_person_id_ref_type_ref_id")
        ),
    )
    op.create_index(op.f("ix_body_override_person_id"), "body_override", ["person_id"])


def downgrade() -> None:
    op.drop_table("body_override")
