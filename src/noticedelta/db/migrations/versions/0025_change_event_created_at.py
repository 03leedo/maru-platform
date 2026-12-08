"""change_event.created_at 인덱스: 대시보드 7일 블록이 기간으로 찾는다

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-08 17:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0025"
down_revision: str | Sequence[str] | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index("ix_change_event_created_at", "change_event", ["created_at"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_change_event_created_at", table_name="change_event")
