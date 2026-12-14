"""1단계 (나) Task 2: 시험 호출은 HTTP 없이 문의 길(가리기·예산·기록)을 지나고 대체하지 않는다."""

from __future__ import annotations

import asyncio

import httpx
from test_door_proxy import TEXT, answer, last_user
from test_door_proxy import Door as Fixture

from noticedelta.door.spec import Target
from noticedelta.quality import EVAL_MODE


def _done(f: Fixture, body: dict, model: str = "maru:default"):
    door = f.app.state.door
    return asyncio.run(door.complete("ribbon-agent", body, model, session="eval-r1", step="c1"))


def _ask(text: str) -> dict:
    return {"messages": [{"role": "user", "content": text}]}


def test_complete_goes_through_the_door_and_records_eval_mode(tmp_path):
    f = Fixture(tmp_path)
    done = _done(f, _ask("안녕"))
    assert done.answer["choices"][0]["message"]["content"] == TEXT
    assert f.sent[0]["model"] == "pickle-general"
    (row,) = f.calls()
    assert (row.mode, row.session, row.step, row.outcome, row.alias) == (
        EVAL_MODE,
        "eval-r1",
        "c1",
        "ok",
        "maru:default",
    )
    assert done.call.id == row.id and done.call.input_tokens == 812


def test_complete_masks_names_both_ways(tmp_path):
    f = Fixture(tmp_path)
    f.reply = lambda body, url: httpx.Response(200, json=answer(last_user(body)))
    done = _done(f, _ask("김민준 학생 상담 요약"))
    assert "김민준" not in last_user(f.sent[0])
    assert done.answer["choices"][0]["message"]["content"] == "김민준 학생 상담 요약"


def test_complete_does_not_fall_back(tmp_path):
    f = Fixture(tmp_path)
    f.reply = lambda body, url: httpx.Response(503)
    done = _done(f, _ask("x"), model="maru:review")
    assert len(f.urls) == 1 and "elice" in f.urls[0]  # 첫 대상만 부른다
    assert done.answer is None and done.call.outcome == "upstream_error"
    assert f.calls()[0].mode == EVAL_MODE


def test_complete_budget_block_is_recorded_not_sent(tmp_path):
    f = Fixture(tmp_path)
    f.app.state.door.spend.add("ribbon-agent", Target("pickle", "pickle-general"), tokens=20_000,
                               krw=None, session=None)  # fmt: skip
    done = _done(f, _ask("x"))
    assert f.sent == [] and done.answer is None and done.call.outcome == "blocked_budget"
    assert f.calls()[0].mode == EVAL_MODE
