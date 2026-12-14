"""1단계 (나) Task 5: 시험 실행기."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
import sqlalchemy as sa
from test_door_proxy import AT, answer, last_user
from test_door_proxy import Door as Fixture

from noticedelta.db.models import EvalResultRow, EvalRunRow, EvalSuiteRow
from noticedelta.door.spec import Target
from noticedelta.quality import EVAL_MODE, runner, suites
from noticedelta.quality.suites import CaseIn

APP = "ribbon-agent"


def _suite(f: Fixture, cases: list[CaseIn], *, judge: bool = False) -> str:
    with f.factory() as s:
        suite = suites.create(s, APP, "반품", by=f.owner, at=AT, judge=judge)
        suites.add_cases(s, suite, cases, source="upload", at=AT)
        s.commit()
        return suite.id


def _case(q: str, split: str = "dev", **expect) -> CaseIn:
    return CaseIn({"messages": [{"role": "user", "content": q}]}, expect, split)


def _start(f: Fixture, suite_id: str, **kw):
    args = {
        "split": "dev",
        "targets": [{"model": "maru:default"}],
        "repeats": 2,
        "judge": False,
    } | kw
    with f.factory() as s:
        run = runner.start(s, f.app.state.door, APP, suite_id, by=f.owner, at=AT, **args)
        s.commit()
        return run.id


def _drain(f: Fixture) -> None:
    asyncio.run(runner.drain(f.app.state.door, f.factory))


def _run(f: Fixture, run_id: str) -> tuple[EvalRunRow, list[EvalResultRow]]:
    with f.factory() as s:
        run = s.get(EvalRunRow, run_id)
        rows = list(s.scalars(sa.select(EvalResultRow).where(EvalResultRow.run_id == run_id)))
        s.expunge_all()
        return run, rows


def test_two_targets_two_repeats_scored_and_summarized(tmp_path):
    f = Fixture(tmp_path)
    f.reply = lambda body, url: httpx.Response(
        200, json=answer("반품은 7일 안에" if "elice" in url else "모름")
    )
    sid = _suite(f, [_case("반품 기한은?", contains=["7일"]), _case("교환은?")])
    rid = _start(
        f,
        sid,
        targets=[
            {"model": "elice/gpt-5.6-luna", "temperature": 0},
            {"model": "pickle/pickle-general"},
        ],
    )
    _drain(f)
    run, rows = _run(f, rid)
    assert run.status == "done" and run.finished_at is not None
    assert len(rows) == 2 * 2 * 2
    a, b = run.summary["targets"]
    assert (a["n"], a["passed"]) == (4, 4) and (b["n"], b["passed"]) == (4, 2)
    assert all(r.call_id for r in rows)
    calls = f.calls()
    assert {c.mode for c in calls} == {EVAL_MODE} and len(calls) == 8
    assert any(body.get("temperature") == 0 for body in f.sent)  # 대상의 설정이 실린다
    assert len({c.session for c in calls}) == 8  # 칸마다 세션 하나(세션당 호출 수 예산에 안 걸리게)


def test_budget_block_mid_run_is_recorded_and_run_continues(tmp_path):
    f = Fixture(tmp_path)
    sid = _suite(f, [_case("a"), _case("b")])
    rid = _start(f, sid, repeats=1)
    f.app.state.door.spend.add(
        APP, Target("pickle", "pickle-general"), tokens=20_000, krw=None, session=None
    )
    _drain(f)
    run, rows = _run(f, rid)
    assert run.status == "done"
    assert [r.outcome for r in rows] == ["blocked_budget", "blocked_budget"]
    assert run.summary["targets"][0]["blocked"] == 2


def test_start_refuses_when_estimate_is_over_budget(tmp_path):
    f = Fixture(tmp_path)
    sid = _suite(f, [_case("가" * 3000)])
    f.app.state.door.spend.add(
        APP, Target("pickle", "pickle-general"), tokens=19_000, krw=None, session=None
    )
    with pytest.raises(runner.Refused) as e:
        _start(f, sid, repeats=3)
    assert e.value.status == 422 and "토큰" in str(e.value)


def test_holdout_runs_once_then_409(tmp_path):
    f = Fixture(tmp_path)
    sid = _suite(f, [_case("a", "holdout")])
    _start(f, sid, split="holdout", repeats=1)
    with f.factory() as s:
        assert s.get(EvalSuiteRow, sid).holdout_used_at is not None
    with pytest.raises(runner.Refused) as e:
        _start(f, sid, split="holdout", repeats=1)
    assert e.value.status == 409


@pytest.mark.parametrize(
    ("kw", "why"),
    [
        ({"targets": []}, "대상"),
        ({"targets": [{"model": "x/y"}] * 4}, "3"),
        ({"targets": [{"model": "nope/model"}]}, "nope"),
        ({"targets": [{"model": "maru:default", "top_k": 3}]}, "top_k"),
        ({"repeats": 6}, "반복"),
        ({"split": "holdout"}, "사례"),
    ],
)
def test_start_checks_input(tmp_path, kw, why):
    f = Fixture(tmp_path)
    sid = _suite(f, [_case("a")])
    with pytest.raises(runner.Refused, match=why):
        _start(f, sid, **kw)


def test_judge_goes_to_free_model_and_is_shown_beside_rules(tmp_path):
    f = Fixture(tmp_path)

    def reply(body, url):
        if body["messages"][0]["content"].startswith("너는 채점자다"):
            return httpx.Response(
                200, json=answer(json.dumps({"verdict": "reject", "why": "기한이 없다"}))
            )
        return httpx.Response(200, json=answer("반품은 7일 안에"))

    f.reply = reply
    sid = _suite(
        f,
        [_case("반품 기한은?", contains=["7일"], judge={"accept": "기한을 7일로 답한다"})],
        judge=True,
    )
    rid = _start(f, sid, repeats=1, judge=True, targets=[{"model": "elice/gpt-5.6-luna"}])
    _drain(f)
    run, (row,) = _run(f, rid)
    assert row.passed and row.judge == "reject"  # 심판은 통과를 바꾸지 않는다
    judge_calls = [c for c in f.calls() if c.step == "judge"]
    assert len(judge_calls) == 1 and judge_calls[0].model == "pickle-general"


def test_recover_marks_running_as_failed(tmp_path):
    f = Fixture(tmp_path)
    sid = _suite(f, [_case("a")])
    rid = _start(f, sid, repeats=1)
    with f.factory() as s:
        s.get(EvalRunRow, rid).status = "running"
        s.commit()
        assert runner.recover(s, at=AT) == 1
        s.commit()
        assert s.get(EvalRunRow, rid).status == "failed"
        assert "다시 시작" in s.get(EvalRunRow, rid).error


def test_names_in_cases_are_masked_on_the_way_out(tmp_path):
    f = Fixture(tmp_path)
    f.reply = lambda body, url: httpx.Response(200, json=answer(last_user(body)))
    sid = _suite(f, [_case("김민준 학생 상담 요약", contains=["김민준"])])
    rid = _start(f, sid, repeats=1)
    _drain(f)
    _, (row,) = _run(f, rid)
    assert "김민준" not in last_user(f.sent[0]) and row.passed
