"""1단계 (나) Task 6: 품질 시험 API — 콘솔(주인)과 앱 키(CI)."""

from __future__ import annotations

import asyncio
import dataclasses
import json

import httpx
import pytest
from test_door_proxy import AT, answer
from test_door_proxy import Door as Fixture

from noticedelta import people
from noticedelta.door.spec import HEADER
from noticedelta.quality import runner

BASE = "/api/console/apps/ribbon-agent/llm"
OWN = f"/v1/{HEADER[2:-1].lower()}"
CASES = [
    {"question": "반품 기한은?", "expect_contains": "7일"},
    {"question": "교환은?", "split": "holdout"},
]


@pytest.fixture
def f(tmp_path):
    fx = Fixture(tmp_path)
    door = fx.app.state.door
    door.cfg = dataclasses.replace(door.cfg, eval_autorun=False)  # 시험은 직접 돈다
    fx.reply = lambda body, url: httpx.Response(200, json=answer("반품은 7일 안에"))
    return fx


def _h(f, token=None):
    return {"Authorization": f"Bearer {token or f.owner_token}"}


def _suite(f) -> str:
    r = f.client.post(f"{BASE}/suites", json={"name": "반품"}, headers=_h(f))
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    up = f.client.post(f"{BASE}/suites/{sid}/upload", headers=_h(f),
                       json={"filename": "cases.json", "text": json.dumps(CASES, ensure_ascii=False)})  # fmt: skip
    assert up.status_code == 200 and (up.json()["dev"], up.json()["holdout"]) == (1, 1)
    return sid


def _drain(f):
    asyncio.run(runner.drain(f.app.state.door, f.factory))


def test_owner_runs_an_eval_and_reads_the_grid(f):
    sid = _suite(f)
    r = f.client.post(f"{BASE}/evals", headers=_h(f),
                      json={"suite_id": sid, "targets": [{"model": "maru:default"}], "repeats": 2})  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "queued"
    _drain(f)
    got = f.client.get(f"{BASE}/evals/{r.json()['id']}", headers=_h(f)).json()
    assert got["status"] == "done" and got["progress"] == {"done": 2, "total": 2}
    assert got["summary"]["targets"][0]["passed"] == 2
    assert got["cases"][0]["input"]["messages"][0]["content"] == "반품 기한은?"
    listed = f.client.get(f"{BASE}/evals", headers=_h(f)).json()["evals"]
    assert listed[0]["suite"] == "반품"


def test_only_owner_changes_and_bad_upload_says_why(f):
    with f.factory() as s:
        _, other = people.create(s, at=AT)
        s.commit()
    assert (
        f.client.post(f"{BASE}/suites", json={"name": "x"}, headers=_h(f, other)).status_code == 403
    )
    sid = _suite(f)
    bad = f.client.post(f"{BASE}/suites/{sid}/upload", headers=_h(f),
                        json={"filename": "c.json", "text": '[{"question": "a", "expect": {"colour": 1}}]'})  # fmt: skip
    assert bad.status_code == 400 and "colour" in bad.json()["error"]


def test_holdout_second_run_is_409(f):
    sid = _suite(f)
    body = {
        "suite_id": sid,
        "split": "holdout",
        "targets": [{"model": "maru:default"}],
        "repeats": 1,
    }
    assert f.client.post(f"{BASE}/evals", headers=_h(f), json=body).status_code == 200
    again = f.client.post(f"{BASE}/evals", headers=_h(f), json=body)
    assert again.status_code == 409


def test_case_from_a_recorded_call(f):
    sid = _suite(f)
    call_id = f.post().headers[f"{HEADER}Call".lower()]  # 기록 수준 meta: 본문이 없다
    f.app.state.door.writer.flush()
    r = f.client.post(f"{BASE}/suites/{sid}/from-call", headers=_h(f), json={"call_id": call_id})
    assert r.status_code == 400 and "본문" in r.json()["error"]


def test_ci_with_app_key(f):
    _suite(f)
    r = f.client.post(f"{OWN}/evals", json={"suite": "반품", "repeats": 1}, headers=f.headers())
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["targets"] == [{"model": "maru:default"}] and run["started_by"].startswith("key:")
    _drain(f)
    got = f.client.get(f"{OWN}/evals/{run['id']}", headers=f.headers()).json()
    assert got["status"] == "done" and got["summary"]["targets"][0]["rate"] == 1.0
    assert (
        f.client.post(f"{OWN}/evals", json={"suite": "없음"}, headers=f.headers()).status_code
        == 404
    )
    assert (
        f.client.post(f"{OWN}/evals", json={"suite": "반품"}, headers=f.headers(f.pkey)).status_code
        == 401
    )


def test_cancel_and_judge_agreement(f):
    sid = _suite(f)
    r = f.client.post(f"{BASE}/evals", headers=_h(f),
                      json={"suite_id": sid, "targets": [{"model": "maru:default"}], "repeats": 1})  # fmt: skip
    rid = r.json()["id"]
    c = f.client.post(f"{BASE}/evals/{rid}/cancel", headers=_h(f))
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    _drain(f)  # 취소한 시험은 돌지 않는다
    got = f.client.get(f"{BASE}/evals/{rid}", headers=_h(f)).json()
    assert got["status"] == "cancelled" and got["results"] == []


def test_autorun_on_the_server_loop(tmp_path):
    import time

    from fastapi.testclient import TestClient

    fx = Fixture(tmp_path)
    fx.reply = lambda body, url: httpx.Response(200, json=answer("반품은 7일 안에"))
    with TestClient(fx.app) as client:  # 요청 사이에 이벤트 루프가 살아 있다(서버처럼)
        fx.client = client
        sid = _suite(fx)
        r = client.post(f"{BASE}/evals", headers=_h(fx),
                        json={"suite_id": sid, "targets": [{"model": "maru:default"}], "repeats": 1})  # fmt: skip
        rid = r.json()["id"]
        for _ in range(100):
            got = client.get(f"{BASE}/evals/{rid}", headers=_h(fx)).json()
            if got["status"] == "done":
                break
            time.sleep(0.05)
    assert got["status"] == "done" and got["progress"]["done"] == 1


def test_app_view_carries_suites_and_recent_evals_and_eval_has_nav(f):
    sid = _suite(f)
    r = f.client.post(f"{BASE}/evals", headers=_h(f),
                      json={"suite_id": sid, "targets": [{"model": "elice/gpt-5.6-luna"}], "repeats": 1})  # fmt: skip
    _drain(f)
    f.app.state.door.writer.flush()
    view = f.client.get(BASE, headers=_h(f)).json()
    assert [x["name"] for x in view["quality"]["suites"]] == ["반품"]
    # 시험 호출은 오늘 금액 칸에서 빠지지만 예산에는 들어가므로 따로 보인다
    assert view["quality"]["today_krw"] > 0 and view["summary"]["today"]["calls"] == 0
    assert view["quality"]["evals"][0]["id"] == r.json()["id"]
    got = f.client.get(f"{BASE}/evals/{r.json()['id']}", headers=_h(f)).json()
    assert "nav" in got
    call_id = got["results"][0]["call_id"]
    f.app.state.door.writer.flush()
    one = f.client.get(f"{BASE}/runs/{call_id}", headers=_h(f))  # 시험 칸에서 그 호출로 간다
    assert one.status_code == 200 and [c["id"] for c in one.json()["calls"]] == [call_id]


def test_waiting_version_shows_on_the_app_and_owner_turns_it_on_from_the_eval(f):
    import copy

    from test_door_proxy import SPEC

    from noticedelta.door.apps import AgentApp, register_agent

    sid = _suite(f)
    llm = copy.deepcopy(SPEC)
    llm["models"]["maru:default"] = {"use": ["elice/gpt-5.6-luna"]}
    with f.factory() as s:
        register_agent(s, AgentApp.model_validate({"kind": "agent", "id": "ribbon-agent", "version": 2, "title": "리본",
                       "owner": "x", "sensitivity": "personal", "llm": llm,
                       "gate": {"suite": "반품", "min_score": 0.9}}), by=f.owner, at=AT)  # fmt: skip
        s.commit()
    view = f.client.get(BASE, headers=_h(f)).json()
    assert view["version"] == 1 and view["quality"]["pending"] == {"version": 2, "gate": {"suite": "반품",
                                                                   "min_score": 0.9, "split": "dev"}}  # fmt: skip
    f.reply = lambda body, url: httpx.Response(200, json=answer("모릅니다"))
    r = f.client.post(
        f"{BASE}/evals",
        headers=_h(f),
        json={"suite_id": sid, "targets": [{"model": "maru:default"}]},
    )
    _drain(f)
    rid = r.json()["id"]
    got = f.client.get(f"{BASE}/evals/{rid}", headers=_h(f)).json()
    assert got["gate"]["passed"] is False and got["can_override"] is True
    ci = f.client.get(f"{OWN}/evals/{rid}", headers=f.headers()).json()
    assert ci["gate"] == got["gate"]
    bad = f.client.post(f"{BASE}/evals/{rid}/override", headers=_h(f), json={"why": ""})
    assert bad.status_code == 400
    ok = f.client.post(
        f"{BASE}/evals/{rid}/override", headers=_h(f), json={"why": "다음 판에서 고친다"}
    )
    assert ok.status_code == 200 and ok.json()["override"]["why"] == "다음 판에서 고친다"
    view = f.client.get(BASE, headers=_h(f)).json()
    assert view["version"] == 2 and view["quality"]["pending"] is None
