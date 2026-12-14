"""eval: 질문 모음, 사례, 시험, 결과 (1단계 품질 시험)

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-14 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0028"
down_revision: str | Sequence[str] | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
WHEN = sa.DateTime(timezone=True)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "eval_suite",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("app_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("judge", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.Column("holdout_used_at", WHEN, nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("app_id", "name"),
    )
    op.create_index(op.f("ix_eval_suite_app_id"), "eval_suite", ["app_id"], unique=False)
    op.create_table(
        "eval_case",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("suite_id", sa.String(length=26), nullable=False),
        sa.Column("split", sa.String(length=8), nullable=False),
        sa.Column("input", JSON, nullable=False),
        sa.Column("expect", JSON, nullable=False),
        sa.Column("source", sa.String(length=48), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_eval_case_suite_id"), "eval_case", ["suite_id"], unique=False)
    op.create_table(
        "eval_run",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("app_id", sa.String(length=64), nullable=False),
        sa.Column("app_version", sa.Integer(), nullable=False),
        sa.Column("suite_id", sa.String(length=26), nullable=False),
        sa.Column("split", sa.String(length=8), nullable=False),
        sa.Column("targets", JSON, nullable=False),
        sa.Column("repeats", sa.Integer(), nullable=False),
        sa.Column("judge", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("started_by", sa.String(length=40), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.Column("finished_at", WHEN, nullable=True),
        sa.Column("error", sa.String(length=300), nullable=True),
        sa.Column("summary", JSON, nullable=True),
        sa.Column("override", JSON, nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_eval_run_app_created", "eval_run", ["app_id", "created_at"], unique=False)
    op.create_table(
        "eval_result",
        sa.Column("id", sa.String(length=26), nullable=False),
        sa.Column("run_id", sa.String(length=26), nullable=False),
        sa.Column("case_id", sa.String(length=26), nullable=False),
        sa.Column("target", sa.Integer(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("call_id", sa.String(length=26), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("checks", JSON, nullable=False),
        sa.Column("verify_rate", sa.Float(), nullable=True),
        sa.Column("judge", sa.String(length=10), nullable=True),
        sa.Column("judge_agree", sa.Boolean(), nullable=True),
        sa.Column("elapsed_ms", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_krw", sa.Float(), nullable=True),
        sa.Column("digest", sa.String(length=12), nullable=True),
        sa.Column("output", JSON, nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_eval_result_run", "eval_result", ["run_id", "case_id"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_eval_result_run", table_name="eval_result")
    op.drop_table("eval_result")
    op.drop_index("ix_eval_run_app_created", table_name="eval_run")
    op.drop_table("eval_run")
    op.drop_index(op.f("ix_eval_case_suite_id"), table_name="eval_case")
    op.drop_table("eval_case")
    op.drop_index(op.f("ix_eval_suite_app_id"), table_name="eval_suite")
    op.drop_table("eval_suite")
