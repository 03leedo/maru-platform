"""LLM 문 0단계 (가) Task 10: 관리 API (설계 4.3, 10장 설정)."""

from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from noticedelta import app_registry, people
from noticedelta.db import make_engine, models
from noticedelta.door.proxy import DoorConfig
from noticedelta.vault import Cipher
from noticedelta.web.app import create_app

AT = datetime(2026, 12, 11, 3, 0, tzinfo=UTC)
AGENT = {"kind": "agent", "id": "ribbon-agent", "version": 1, "title": "리본", "owner": "x",
         "sensitivity": "personal", "llm": {}}  # fmt: skip
BASE = "/api/console/apps/ribbon-agent/llm"


@pytest.fixture
def api(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'a.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    tokens = {}
    with factory() as s:
        for name in ("alice", "bob", "manager"):
            person, tokens[name] = people.create(s, at=AT)
            tokens[name + "_id"] = person.id
        s.commit()
    cfg = DoorConfig(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})), pickle_key="pk",
                     writer_thread=False)  # fmt: skip
    client = TestClient(
        create_app(factory, cipher=Cipher(Cipher.new_key()), door=cfg, now=lambda: AT)
    )
    return client, factory, tokens


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def make(api, who="alice", body=AGENT):
    client, _, t = api
    return client.post("/api/console/agent-apps", json=body, headers=bearer(t[who]))


def test_create_agent_app_makes_caller_owner(api):
    r = make(api)
    assert (
        r.status_code == 200 and r.json()["app_id"] == "ribbon-agent" and r.json()["version"] == 1
    )
    _, factory, t = api
    with factory() as s:
        assert app_registry.OWNER in app_registry.roles_of(s, "ribbon-agent", t["alice_id"])
    assert r.headers["cache-control"] == "no-store"


def test_agent_app_problems_400(api):
    r = make(api, body={**AGENT, "llm": {"record": "full"}})
    assert r.status_code == 400 and r.json()["problems"][0].startswith("llm.record")


def test_other_person_cannot_overwrite_and_version_must_rise(api):
    make(api)
    assert make(api, "bob", {**AGENT, "version": 2}).status_code == 403
    assert make(api, "alice", AGENT).status_code == 409
    assert make(api, "alice", {**AGENT, "version": 2}).status_code == 200


def test_no_token_401(api):
    client, _, _ = api
    assert client.post("/api/console/agent-apps", json=AGENT).status_code == 401


def test_issue_key_once_and_list_hides_token(api):
    client, _, t = api
    make(api)
    r = client.post(f"{BASE}/keys", json={"label": "서버"}, headers=bearer(t["alice"]))
    assert r.status_code == 200 and r.json()["token"].startswith("mk_")
    token = r.json()["token"]
    listed = client.get(BASE, headers=bearer(t["alice"]))
    assert listed.status_code == 200 and listed.json()["owner"] is True
    assert token not in listed.text and "token_hash" not in listed.text
    assert listed.json()["keys"][0]["prefix"] == token[:8]
    key_id = listed.json()["keys"][0]["id"]
    assert (
        client.post(f"{BASE}/keys/{key_id}/revoke", json={}, headers=bearer(t["alice"])).status_code
        == 200
    )
    assert client.get("/v1/models", headers=bearer(token)).status_code == 401


def test_publishable_kind_and_bad_label(api):
    client, _, t = api
    make(api)
    r = client.post(
        f"{BASE}/keys", json={"label": "웹", "kind": "publishable"}, headers=bearer(t["alice"])
    )
    assert r.json()["token"].startswith("mp_")
    assert (
        client.post(f"{BASE}/keys", json={"label": ""}, headers=bearer(t["alice"])).status_code
        == 400
    )
    assert (
        client.post(
            f"{BASE}/keys", json={"label": "x", "kind": "root"}, headers=bearer(t["alice"])
        ).status_code
        == 400
    )


def test_manager_cannot_issue_or_set_secret(api):
    client, factory, t = api
    make(api)
    with factory() as s:
        app_registry.add_member(
            s, "ribbon-agent", t["manager_id"], app_registry.MANAGER, at=AT, label="기관"
        )
        s.commit()
    h = bearer(t["manager"])
    assert client.get(BASE, headers=h).json()["owner"] is False
    assert client.post(f"{BASE}/keys", json={"label": "x"}, headers=h).status_code == 403
    assert (
        client.post(f"{BASE}/secrets/elice-luna", json={"value": "sk"}, headers=h).status_code
        == 403
    )
    assert client.get(BASE, headers=bearer(t["bob"])).status_code == 403


def test_secret_value_never_returned(api):
    client, _, t = api
    make(api)
    h = bearer(t["alice"])
    r = client.post(f"{BASE}/secrets/elice-luna", json={"value": "sk-test-secret"}, headers=h)
    assert r.status_code == 200 and "sk-test-secret" not in r.text
    listed = client.get(BASE, headers=h)
    assert (
        "sk-test-secret" not in listed.text and listed.json()["secrets"][0]["name"] == "elice-luna"
    )
    assert (
        client.post(f"{BASE}/secrets/Bad Name", json={"value": "x"}, headers=h).status_code == 400
    )
    assert client.delete(f"{BASE}/secrets/elice-luna", headers=h).status_code == 200
    assert client.get(BASE, headers=h).json()["secrets"] == []
    assert client.delete(f"{BASE}/secrets/elice-luna", headers=h).status_code == 404


def test_names_put_validates_and_counts(api):
    client, _, t = api
    make(api)
    h = bearer(t["alice"])
    assert (
        client.post(f"{BASE}/names", json={"people": [{"full": "A"}]}, headers=h).status_code == 400
    )
    r = client.post(
        f"{BASE}/names",
        json={"people": [{"full": "김민준"}, {"full": "이지수", "aliases": ["지수야"]}]},
        headers=h,
    )
    assert r.status_code == 200 and r.json() == {"count": 2}
    assert client.get(BASE, headers=h).json()["names"] == 2


def test_issued_key_works_on_v1(api):
    client, _, t = api
    make(api)
    token = client.post(f"{BASE}/keys", json={"label": "서버"}, headers=bearer(t["alice"])).json()[
        "token"
    ]
    r = client.get("/v1/models", headers=bearer(token))
    assert r.status_code == 200 and r.json()["data"][0]["id"] == "maru:default"


# --- (나) Task 2: 콘솔 읽기 API ---


def seed_calls(factory, app_id="ribbon-agent", *, n_runs=3, body=True):
    from datetime import timedelta

    from noticedelta.db.models import LlmBodyRow, LlmCallRow

    with factory() as s:
        k = 0
        for r in range(n_runs):
            for i, (step, outcome) in enumerate(
                [("초안", "ok"), ("검토", "timeout" if r == 0 else "ok")]
            ):
                k += 1
                cid = f"call{k:022d}"
                s.add(LlmCallRow(id=cid, app_id=app_id, app_version=1, session=f"run-{r}", step=step,
                                 outcome=outcome, created_at=AT - timedelta(minutes=30 - r * 5 - i),
                                 cost_krw=12.5, elapsed_ms=800, input_tokens=100, output_tokens=30,
                                 upstream="pickle", model="pickle-general", alias="maru:default"))  # fmt: skip
                if body:
                    s.add(LlmBodyRow(call_id=cid, level="masked", request={"messages": [{"role": "user", "content": "가명"}]},
                                     response={"content": "답"}, expires_at=AT + timedelta(days=30)))  # fmt: skip
        s.commit()


def test_agent_apps_lists_only_mine(api):
    client, _, t = api
    make(api)
    make(api, "bob", {**AGENT, "id": "bob-agent", "title": "밥"})
    r = client.get("/api/console/agent-apps", headers=bearer(t["alice"]))
    assert r.status_code == 200 and [a["id"] for a in r.json()["apps"]] == ["ribbon-agent"]
    assert r.json()["apps"][0]["owner"] is True and r.json()["apps"][0]["today"] == {
        "calls": 0,
        "cost_krw": None,
    }
    assert r.headers["cache-control"] == "no-store"


def test_llm_view_empty_app_has_empty_tables(api):
    client, _, t = api
    make(api)
    d = client.get(BASE, headers=bearer(t["alice"])).json()
    assert d["runs"] == [] and d["flows"] == [] and d["diagnosis"]["judged"] is False
    assert d["summary"]["today"]["calls"] == 0 and d["title"] == "리본" and d["record"] == "meta"
    assert d["models"]["maru:default"] == ["pickle/pickle-general"]


def test_llm_view_has_summary_runs_flows(api):
    client, factory, t = api
    make(api)
    seed_calls(factory)
    d = client.get(BASE, headers=bearer(t["alice"])).json()
    assert d["summary"]["today"]["calls"] == 6 and d["summary"]["today"]["cost_krw"] == 75.0
    assert [r["session"] for r in d["runs"]] == ["run-2", "run-1", "run-0"]
    assert d["runs"][2]["pattern"] == "초안→검토(timeout)" and d["runs"][2]["failed"] is True
    assert {f["pattern"]: f["runs"] for f in d["flows"]} == {
        "초안→검토": 2,
        "초안→검토(timeout)": 1,
    }


def test_run_detail_bodies_owner_only(api):
    client, factory, t = api
    make(api)
    seed_calls(factory)
    with factory() as s:
        app_registry.add_member(
            s, "ribbon-agent", t["manager_id"], app_registry.MANAGER, at=AT, label="기관"
        )
        s.commit()
    mine = client.get(f"{BASE}/runs/run-0", headers=bearer(t["alice"]))
    assert mine.status_code == 200 and mine.json()["bodies"] is True
    assert [c["step"] for c in mine.json()["calls"]] == ["초안", "검토"]
    assert mine.json()["calls"][0]["body"]["request"]["messages"][0]["content"] == "가명"
    theirs = client.get(f"{BASE}/runs/run-0", headers=bearer(t["manager"])).json()
    assert theirs["bodies"] is False and "body" not in theirs["calls"][0]
    assert client.get(f"{BASE}/runs/run-0", headers=bearer(t["bob"])).status_code == 403


def test_run_detail_unknown_session_404(api):
    client, _, t = api
    make(api)
    assert client.get(f"{BASE}/runs/nope", headers=bearer(t["alice"])).status_code == 404


def test_llm_pages_carry_console_nav(api):
    """콘솔 화면 틀이 메뉴 숫자(nav)를 읽는다 (Task 6)."""
    client, factory, t = api
    make(api)
    seed_calls(factory, n_runs=1)
    h = bearer(t["alice"])
    for path in ("/api/console/agent-apps", BASE, f"{BASE}/runs/run-0"):
        nav = client.get(path, headers=h).json()["nav"]
        assert set(nav) == {"attention", "approvals"}, path
