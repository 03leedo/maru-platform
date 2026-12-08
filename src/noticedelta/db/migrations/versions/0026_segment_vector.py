"""segment_vector: 조각의 임베딩 벡터(모델별). 검색을 켠 앱의 출처 조각만 채운다

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-08 22:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0026"
down_revision: str | Sequence[str] | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "segment_vector",
        sa.Column("segment_id", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=80), nullable=False),
        sa.Column("v", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(["segment_id"], ["segment.id"]),
        sa.PrimaryKeyConstraint("segment_id", "model"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("segment_vector")
