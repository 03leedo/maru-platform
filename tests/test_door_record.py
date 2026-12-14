"""LLM 문 0단계 (가) Task 5: 호출 기록 쓰기·보관·잊어 줘 (설계 8장)."""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from conftest import sqlite_engine
from sqlalchemy.orm import sessionmaker

from noticedelta import people, retention
from noticedelta.db import make_engine, models
from noticedelta.db.models import LlmBodyRow, LlmCallRow
from noticedelta.door import record
from noticedelta.door.apps import AgentApp, register_agent
from noticedelta.door.record import Call, Writer, user_ref

AT = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)


@pytest.fixture
def factory():
    engine = sqlite_engine()
    models.Base.metadata.create_all(engine)
    return sessionmaker(engine)


def call(i, *, app="ribbon-agent", at=AT, ref=None, body=None, days=30):
    return Call(id=f"C{i:025d}", app_id=app, app_version=1, created_at=at, outcome="ok",
                user_ref=ref, body=body, retention_days=days)  # fmt: skip


def count_rows(factory, table=LlmCallRow):
    with factory() as s:
        return s.scalar(sa.select(sa.func.count()).select_from(table))


class Flaky:
    def __init__(self, factory, fail_times):
        self.factory, self.fail_times = factory, fail_times

    def __call__(self):
        if self.fail_times > 0:
            self.fail_times -= 1
            raise sa.exc.OperationalError("INSERT", {}, Exception("database is locked"))
        return self.factory()


def test_user_ref_is_stable_and_not_raw():
    r = user_ref(b"k" * 32, "a@b.kr")
    assert r == user_ref(b"k" * 32, "a@b.kr") and "a@b" not in r and len(r) == 32
    assert r != user_ref(b"j" * 32, "a@b.kr")


def test_writer_batches_and_flushes(factory):
    w = Writer(factory, autostart=False)
    for i in range(5):
        w.put(call(i))
    assert w.flush() == 5 and count_rows(factory) == 5
    assert w.flush() == 0


def test_writer_requeues_on_db_failure(factory):
    w = Writer(Flaky(factory, fail_times=1), autostart=False)
    w.put(call(1))
    assert w.flush() == 0
    assert w.flush() == 1 and w.dropped == 0 and count_rows(factory) == 1


def test_writer_drops_oldest_over_cap(factory):
    w = Writer(Flaky(factory, fail_times=99), cap=3, autostart=False)
    for i in range(5):
        w.put(call(i))
    w.flush()
    assert w.dropped == 2 and [c.id for c in w.pending()] == [call(i).id for i in (2, 3, 4)]


def test_writer_thread_writes_in_background(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'w.db'}")  # 메모리 DB는 스레드마다 따로라 파일로
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    w = Writer(factory, interval=0.01)
    w.put(call(1))
    assert w.wait_idle(timeout=5)
    assert count_rows(factory) == 1


def test_body_written_only_with_level(factory):
    w = Writer(factory, autostart=False)
    w.put(call(1))
    w.put(call(2, body=("masked", {"messages": []}, {"choices": []})))
    w.flush()
    with factory() as s:
        rows = s.scalars(sa.select(LlmBodyRow)).all()
        assert len(rows) == 1 and rows[0].call_id == call(2).id and rows[0].level == "masked"
        assert rows[0].expires_at.replace(tzinfo=UTC) == AT + timedelta(days=30)


def agent(factory, days):
    data = {"kind": "agent", "id": "short-app", "version": 1, "title": "짧게", "owner": "x",
            "sensitivity": "public", "llm": {"retention_days": days}}  # fmt: skip
    with factory() as s:
        owner, _ = people.create(s, at=AT)
        register_agent(s, AgentApp.model_validate(data), by=owner.id, at=AT)
        s.commit()


def test_purge_respects_app_retention(factory):
    agent(factory, 7)
    old = AT - timedelta(days=8)
    w = Writer(factory, autostart=False)
    w.put(call(1, app="short-app", at=old, body=("full", {}, {}), days=7))
    w.put(call(2, app="other-app", at=old))
    w.put(call(3, app="short-app", at=AT))
    w.flush()
    with factory() as s:
        assert record.purge(s, now=AT) == 1
        s.commit()
        ids = set(s.scalars(sa.select(LlmCallRow.id)).all())
    assert ids == {call(2).id, call(3).id} and count_rows(factory, LlmBodyRow) == 0


def test_forget_clears_ref_and_bodies(factory):
    w = Writer(factory, autostart=False)
    w.put(call(1, ref="r1", body=("masked", {}, {})))
    w.put(call(2, ref="r2", body=("masked", {}, {})))
    w.put(call(3, ref="r1", app="other-app"))
    w.flush()
    with factory() as s:
        assert record.forget(s, "ribbon-agent", "r1") == 1
        s.commit()
        refs = dict(s.execute(sa.select(LlmCallRow.id, LlmCallRow.user_ref)).all())
        bodies = set(s.scalars(sa.select(LlmBodyRow.call_id)).all())
    assert refs == {call(1).id: None, call(2).id: "r2", call(3).id: "r1"}
    assert bodies == {call(2).id}


def test_discard(factory):
    w = Writer(factory, autostart=False)
    w.put(call(1))
    w.flush()
    with factory() as s:
        assert not record.discard(s, "other-app", call(1).id)
        assert record.discard(s, "ribbon-agent", call(1).id)
        assert s.get(LlmCallRow, call(1).id).discarded


def test_retention_purge_reports_llm_calls(factory):
    w = Writer(factory, autostart=False)
    w.put(call(1, at=AT - timedelta(days=31)))
    w.flush()
    with factory() as s:
        assert retention.purge(s, now=AT).llm_calls == 1
