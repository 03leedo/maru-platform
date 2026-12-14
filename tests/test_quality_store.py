"""1단계 (나) Task 1: 시험 표, 그리고 시험 호출은 콘솔 읽기에서 빠진다."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import sessionmaker

from noticedelta.db import make_engine, models
from noticedelta.door import record
from noticedelta.door.api import rows_since
from noticedelta.quality import EVAL_MODE

AT = datetime(2026, 12, 14, 3, 0, tzinfo=UTC)


def _factory(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'q.db'}")
    models.Base.metadata.create_all(engine)
    return sessionmaker(engine)


def _call(i: int, mode: str) -> models.LlmCallRow:
    return record.Call(id=f"01K{i:023d}", app_id="a", app_version=1, created_at=AT, outcome="ok",
                       mode=mode).row()  # fmt: skip


def test_eval_calls_stay_out_of_console_reads(tmp_path):
    factory = _factory(tmp_path)
    with factory() as s:
        s.add_all([_call(1, "gateway"), _call(2, EVAL_MODE), _call(3, "side")])
        s.commit()
        got = rows_since(s, "a", AT - timedelta(hours=1))
    assert sorted(r.mode for r in got) == ["gateway", "side"]


def test_eval_tables_round_trip(tmp_path):
    factory = _factory(tmp_path)
    with factory() as s:
        s.add(models.EvalSuiteRow(id="s1", app_id="a", name="반품 질문", kind="custom", judge=False,
                                  created_by="p", created_at=AT))  # fmt: skip
        s.add(models.EvalCaseRow(id="c1", suite_id="s1", split="dev",
                                 input={"messages": [{"role": "user", "content": "반품 기한은?"}]},
                                 expect={"contains": ["7일"]}, source="upload", created_at=AT))  # fmt: skip
        s.add(models.EvalRunRow(id="r1", app_id="a", app_version=1, suite_id="s1", split="dev",
                                targets=[{"model": "pickle/pickle-general"}], repeats=3, status="queued",
                                started_by="p", created_at=AT))  # fmt: skip
        s.add(models.EvalResultRow(id="x1", run_id="r1", case_id="c1", target=0, attempt=0,
                                   outcome="ok", passed=True, checks=[], elapsed_ms=10))  # fmt: skip
        s.commit()
        run = s.get(models.EvalRunRow, "r1")
        assert run.summary is None and run.override is None and run.finished_at is None
        assert s.get(models.EvalSuiteRow, "s1").holdout_used_at is None
