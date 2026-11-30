"""DB 스키마를 마이그레이션으로 최신으로 맞춘다 (Alembic).

    uv run alembic upgrade head                                   # .env의 DATABASE_URL
    uv run alembic revision --autogenerate -m "무엇을 바꿨나"      # 모델을 고친 뒤

스크립트는 시작할 때 upgrade(engine)을 부른다. create_all로 만들어 둔 예전 개발 DB는
첫 마이그레이션(0001) 상태로 표시(stamp)한 뒤 그다음부터 올린다.
"""

from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

MIGRATIONS = Path(__file__).parent / "migrations"
# PostgreSQL에서 여러 프로세스(k3s의 web·worker·migrate)가 한꺼번에 올리지 않게 거는 잠금 번호
LOCK_KEY = 0x4E44_4D49  # "NDMI"
BASELINE = "0001"  # create_all 시절 스키마와 같은 첫 마이그레이션


def config(url: str | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    if url:
        cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def head() -> str:
    return ScriptDirectory.from_config(config()).get_current_head()


def current(engine: sa.Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def upgrade(engine: sa.Engine) -> str:
    """최신 리비전까지 올리고 그 리비전을 돌려준다.

    PostgreSQL이면 세션 잠금(pg_advisory_lock)을 잡고 올린다. 다른 프로세스는 잠금이 풀릴 때까지
    기다렸다가 이미 최신인 것을 보고 그냥 지나간다(같은 CREATE TABLE을 동시에 돌리지 않는다).
    """
    if engine.dialect.name != "postgresql":
        return _upgrade(engine)
    with engine.connect() as lock:
        lock.execute(sa.text("SELECT pg_advisory_lock(:k)"), {"k": LOCK_KEY})
        try:
            return _upgrade(engine)
        finally:
            lock.execute(sa.text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})


def _upgrade(engine: sa.Engine) -> str:
    cfg = config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        tables = set(sa.inspect(conn).get_table_names())
        version = MigrationContext.configure(conn).get_current_revision()
        if version is None and "source" in tables:  # 첫 스키마부터 이름이 그대로인 표
            # create_all로 만든 DB. 지금 모델의 표가 다 있으면 최신, 아니면 첫 마이그레이션 상태다.
            from noticedelta.db.models import Base

            insp = sa.inspect(conn)
            complete = all(
                t.name in tables
                and {c.name for c in t.columns} <= {c["name"] for c in insp.get_columns(t.name)}
                for t in Base.metadata.sorted_tables
            )
            command.stamp(cfg, "head" if complete else BASELINE)
        command.upgrade(cfg, "head")
    return current(engine)
