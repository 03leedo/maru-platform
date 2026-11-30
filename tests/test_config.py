"""설정 모듈: .env 읽기와 DB 열기."""

import sqlalchemy as sa

from noticedelta import config
from noticedelta.db import migrate


def test_load_env_keeps_existing_and_skips_empty(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# 주석\nA=1\nB=\nC = 3 \nNOEQUALS\n", encoding="utf-8")
    monkeypatch.setenv("A", "already")
    monkeypatch.delenv("B", raising=False)
    monkeypatch.delenv("C", raising=False)
    config.load_env(env)
    import os

    assert os.environ["A"] == "already" and "B" not in os.environ and os.environ["C"] == "3"


def test_open_db_migrates_to_head(tmp_path):
    engine, factory = config.open_db(f"sqlite:///{tmp_path / 'c.db'}")
    assert migrate.current(engine) == migrate.head()
    with factory() as s:
        assert s.execute(sa.text("SELECT count(*) FROM item")).scalar() == 0


def test_snapshots_root_resolves_relative_paths_against_the_repo(monkeypatch, tmp_path):
    """상대 경로는 실행한 폴더가 아니라 저장소 폴더 기준이다(어디서 돌려도 같은 원문을 본다)."""
    from noticedelta.config import ROOT, snapshots_root

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTICEDELTA_SNAPSHOTS", "data/snapshots")
    assert snapshots_root() == ROOT / "data" / "snapshots"
    monkeypatch.setenv("NOTICEDELTA_SNAPSHOTS", str(tmp_path / "x"))
    assert snapshots_root() == tmp_path / "x"
    monkeypatch.delenv("NOTICEDELTA_SNAPSHOTS")
    assert snapshots_root() == ROOT / "data" / "snapshots"
