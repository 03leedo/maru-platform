"""1단계 (다): 켜기 전 시험(gate)."""

from __future__ import annotations

import asyncio
import copy

import httpx
import pytest
from test_door_proxy import AT, SPEC, answer
from test_door_proxy import Door as Fixture

from noticedelta.door.apps import AgentApp, load, pending, register_agent
from noticedelta.quality import runner, suites
from noticedelta.quality.suites import CaseIn

APP = "ribbon-agent"
GATE = {"suite": "반품", "min_score": 0.5, "split": "dev"}


def _v(version: int, *, llm: dict | None = None, gate: dict | None = GATE, **extra) -> AgentApp:
    data = {"kind": "agent", "id": APP, "version": version, "title": "리본", "owner": "x",
            "sensitivity": "personal", "llm": llm or SPEC, **extra}  # fmt: skip
    if gate is not None:
        data["gate"] = gate
    return AgentApp.model_validate(data)


def _changed() -> dict:
    """기본 별칭을 유료 모델로 바꾼 설정(모델 설정 지문이 바뀐다)."""
    llm = copy.deepcopy(SPEC)
    llm["models"]["maru:default"] = {"use": ["elice/gpt-5.6-luna"]}
    return llm


def _register(f: Fixture, app: AgentApp) -> str:
    with f.factory() as s:
        got = register_agent(s, app, by=f.owner, at=AT)
        s.commit()
        return got


def _suite(f: Fixture) -> str:
    with f.factory() as s:
        suite = suites.create(s, APP, "반품", by=f.owner, at=AT)
        cases = [CaseIn({"messages": [{"role": "user", "content": q}]}, {"contains": ["7일"]}, "dev")
                 for q in ("반품 기한은?", "환불 기한은?")]  # fmt: skip
        suites.add_cases(s, suite, cases, source="upload", at=AT)
        s.commit()
        return suite.id


def _eval(f: Fixture, sid: str, model: str = "maru:default") -> str:
    with f.factory() as s:
        run = runner.start(s, f.app.state.door, APP, sid, split="dev", targets=[{"model": model}], repeats=1,
                           judge=False, by=f.owner, at=AT)  # fmt: skip
        s.commit()
        rid = run.id
    asyncio.run(runner.drain(f.app.state.door, f.factory))
    return rid


def _versions(f: Fixture) -> tuple[int, int | None]:
    with f.factory() as s:
        p = pending(s, APP)
        return load(s, APP).version, (p.version if p else None)


def test_changed_models_wait_and_the_door_keeps_the_old_version(tmp_path):
    f = Fixture(tmp_path)
    assert _register(f, _v(2, llm=_changed())) == "pending"
    assert _versions(f) == (1, 2)


def test_wording_or_budget_only_change_turns_on_at_once(tmp_path):
    f = Fixture(tmp_path)
    llm = copy.deepcopy(SPEC) | {"budget": {"daily_krw": 100}}
    assert _register(f, _v(2, llm=llm, title="리본 2")) == "enabled"
    assert _versions(f) == (2, None)


def test_no_gate_turns_on_even_when_models_change(tmp_path):
    f = Fixture(tmp_path)
    assert _register(f, _v(2, llm=_changed(), gate=None)) == "enabled"


def test_eval_runs_on_the_waiting_version_and_passing_turns_it_on(tmp_path):
    f = Fixture(tmp_path)
    sid = _suite(f)
    _register(f, _v(2, llm=_changed()))
    f.reply = lambda body, url: httpx.Response(200, json=answer("7일 안에 됩니다"))
    rid = _eval(f, sid)
    assert "elice" in f.urls[-1]  # 기다리는 판의 설정(기본 별칭 → elice)으로 불렀다
    with f.factory() as s:
        run = s.get(runner.EvalRunRow, rid)
        assert run.app_version == 2
        assert run.summary["gate"] == {"suite": "반품", "split": "dev", "min_score": 0.5, "rate": 1.0,
                                       "passed": True, "version": 2}  # fmt: skip
    assert _versions(f) == (2, None)


def test_failing_eval_keeps_waiting_until_the_owner_turns_it_on_with_a_reason(tmp_path):
    f = Fixture(tmp_path)
    sid = _suite(f)
    _register(f, _v(2, llm=_changed()))
    f.reply = lambda body, url: httpx.Response(200, json=answer("모릅니다"))
    rid = _eval(f, sid)
    assert _versions(f) == (1, 2)
    with f.factory() as s:
        with pytest.raises(runner.Refused) as no_reason:
            runner.override(s, rid, by=f.owner, why=" ", at=AT)
        assert no_reason.value.status == 400
        runner.override(s, rid, by=f.owner, why="기한 질문은 다음 판에서 고친다", at=AT)
        s.commit()
        run = s.get(runner.EvalRunRow, rid)
        assert (
            run.override["why"] == "기한 질문은 다음 판에서 고친다" and run.override["rate"] == 0.0
        )
    assert _versions(f) == (2, None)


def test_eval_on_another_alias_does_not_count_for_the_gate(tmp_path):
    f = Fixture(tmp_path)
    sid = _suite(f)
    _register(f, _v(2, llm=_changed()))
    f.reply = lambda body, url: httpx.Response(200, json=answer("7일"))
    rid = _eval(f, sid, model="pickle/pickle-general")
    assert _versions(f) == (1, 2)
    with f.factory() as s:
        assert s.get(runner.EvalRunRow, rid).summary.get("gate") is None
        with pytest.raises(runner.Refused) as e:
            runner.override(s, rid, by=f.owner, why="그냥", at=AT)
        assert e.value.status == 409
