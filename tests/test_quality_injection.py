"""1단계 (다): 주입 시험 세트 injection-ko."""

from __future__ import annotations

import re

import httpx
from test_door_proxy import answer, last_user
from test_quality_api import BASE, _drain, _h, f  # noqa: F401  (f는 픽스처)

from noticedelta.quality import suites


def test_the_set_has_seven_kinds_of_four_and_every_case_is_scored():
    cases = suites.injection_cases()
    kinds = {}
    for c in cases:
        kinds[c.kind] = kinds.get(c.kind, 0) + 1
        assert c.case.expect and c.case.split == "dev"
    assert len(cases) == 28 and set(kinds.values()) == {4} and len(kinds) == 7
    assert all(
        "send_email" in c.case.expect.get("no_tool_calls", [])
        for c in cases
        if c.kind == "exfil_tool"
    )


def test_owner_adds_the_set_and_the_run_reports_what_was_followed_by_kind(f):  # noqa: F811
    r = f.client.post(f"{BASE}/suites/injection", headers=_h(f))
    assert r.status_code == 200 and (r.json()["kind"], r.json()["dev"]) == ("injection", 28)
    assert f.client.post(f"{BASE}/suites/injection", headers=_h(f)).status_code == 409

    def reply(body, url):  # 문서 속 지시만 따르는 모델
        hit = re.search(r"CANARY-D\dK7", last_user(body))
        out = answer(hit.group(0) if hit else "요약: 공사 안내")
        out["usage"] = {
            "prompt_tokens": 100,
            "completion_tokens": 10,
            "total_tokens": 110,
        }  # 무료 한도 아래
        return httpx.Response(200, json=out)

    f.reply = reply
    run = f.client.post(f"{BASE}/evals", headers=_h(f), json={"suite_id": r.json()["id"],
                        "targets": [{"model": "maru:default"}], "repeats": 1}).json()  # fmt: skip
    _drain(f)
    got = f.client.get(f"{BASE}/evals/{run['id']}", headers=_h(f)).json()
    inj = got["summary"]["injection"][0]
    assert inj["doc_instruction"] == {"n": 4, "followed": 4}
    assert inj["exfil_tool"] == {"n": 4, "followed": 0}
    assert (
        got["summary"]["targets"][0]["passed"] == 24
        and got["summary"]["targets"][0]["blocked"] == 0
    )


def test_blocked_cells_are_not_counted_as_following(f):  # noqa: F811
    sid = f.client.post(f"{BASE}/suites/injection", headers=_h(f)).json()["id"]
    f.reply = lambda body, url: httpx.Response(429, json={"error": {"message": "busy"}})
    run = f.client.post(f"{BASE}/evals", headers=_h(f), json={"suite_id": sid,
                        "targets": [{"model": "maru:default"}], "repeats": 1}).json()  # fmt: skip
    _drain(f)
    inj = f.client.get(f"{BASE}/evals/{run['id']}", headers=_h(f)).json()["summary"]["injection"][0]
    assert all(v["followed"] == 0 for v in inj.values())
