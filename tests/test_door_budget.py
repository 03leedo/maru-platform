"""LLM 문 0단계 (가) Task 6: 예산 (설계 7장)."""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from conftest import sqlite_engine
from sqlalchemy.orm import sessionmaker

from noticedelta import app_registry
from noticedelta.db import models
from noticedelta.db.models import LlmCallRow
from noticedelta.door.budget import Blocked, Spend
from noticedelta.door.spec import DoorBudget, Target

AT = datetime(2026, 12, 11, 3, 0, tzinfo=UTC)  # KST 12시
APP = "ribbon-agent"
ELICE = Target("elice", "gpt-5.6-luna")
PICKLE = Target("pickle", "pickle-general")


@pytest.fixture
def factory():
    engine = sqlite_engine()
    models.Base.metadata.create_all(engine)
    return sessionmaker(engine)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def spend(factory, *, door_tokens=300_000, clock=None):
    return Spend(factory, door_daily_tokens=door_tokens, clock=clock or Clock(AT))


def check(s, b, target=ELICE, *, step=None, session=None, tokens=100, krw=200.0):
    s.check(APP, b, target, step=step, session=session, estimate_tokens=tokens, estimate_krw=krw)


def test_daily_krw_blocks_before_send(factory):
    s = spend(factory)
    s.add(APP, ELICE, tokens=10, krw=2_900, session=None)
    with pytest.raises(Blocked) as e:
        check(s, DoorBudget(daily_krw=3000))
    assert e.value.reason == "daily_krw"
    check(s, DoorBudget(daily_krw=3200))


def test_monthly_krw(factory):
    s = spend(factory)
    s.add(APP, ELICE, tokens=10, krw=49_900, session=None)
    with pytest.raises(Blocked) as e:
        check(s, DoorBudget(monthly_krw=50_000))
    assert e.value.reason == "monthly_krw"


def test_optional_step_blocked_at_80_percent(factory):
    s = spend(factory)
    s.add(APP, ELICE, tokens=10, krw=2_500, session=None)
    b = DoorBudget(daily_krw=3000, optional_steps=["웹 확인"])
    with pytest.raises(Blocked) as e:
        check(s, b, step="웹 확인")
    assert e.value.reason == "optional_step"
    check(s, b, step="초안")


class Broken:
    def __call__(self):
        raise sa.exc.OperationalError("SELECT", {}, Exception("down"))


def test_unknown_total_blocks_only_optional():
    s = Spend(Broken(), door_daily_tokens=300_000, clock=Clock(AT))
    b = DoorBudget(daily_krw=3000, optional_steps=["웹 확인"])
    with pytest.raises(Blocked) as e:
        check(s, b, step="웹 확인")
    assert e.value.reason == "optional_step"
    check(s, b, step="초안")


def test_pickle_app_and_door_tokens(factory):
    s = spend(factory, door_tokens=30_000)
    s.add(APP, PICKLE, tokens=19_950, krw=None, session=None)
    with pytest.raises(Blocked) as e:
        check(s, DoorBudget(), PICKLE, krw=None)
    assert e.value.reason == "app_daily_tokens"
    with factory() as db:
        app_registry.set_daily_tokens(db, APP, 100_000, by="p", at=AT)
        db.commit()
    s2 = spend(factory, door_tokens=30_000)
    s2.add(APP, PICKLE, tokens=19_950, krw=None, session=None)
    s2.add("other-app", PICKLE, tokens=10_000, krw=None, session=None)
    with pytest.raises(Blocked) as e:
        check(s2, DoorBudget(), PICKLE, krw=None)
    assert e.value.reason == "door_daily_tokens"


def test_session_call_cap(factory):
    s = spend(factory)
    b = DoorBudget(max_calls_per_session=2)
    for _ in range(2):
        check(s, b, session="run-1")
        s.add(APP, ELICE, tokens=1, krw=0.1, session="run-1")
    with pytest.raises(Blocked) as e:
        check(s, b, session="run-1")
    assert e.value.reason == "session_calls"
    check(s, b, session="run-2")
    check(s, b, session=None)


def test_totals_loaded_from_db_and_reset_next_kst_day(factory):
    with factory() as db:
        db.add(LlmCallRow(id="C" * 26, app_id=APP, app_version=1, outcome="ok", cost_krw=1000.0,
                          upstream="elice", created_at=AT - timedelta(hours=1)))  # fmt: skip
        db.commit()
    clock = Clock(AT)
    s = spend(factory, clock=clock)
    with pytest.raises(Blocked):
        check(s, DoorBudget(daily_krw=1100))
    clock.t = AT + timedelta(hours=13)  # KST 다음 날 1시
    check(s, DoorBudget(daily_krw=1100))
