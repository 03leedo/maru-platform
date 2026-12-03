"""지원사업 화면의 JSON API (프론트 분리 D). 가상 사업 셋으로 조건 입력·내 사업·고치기·알림·지우기를 본다."""

from datetime import UTC, date, datetime

import pytest

pytest.importorskip("fastapi")

import sqlalchemy as sa  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from noticedelta import people  # noqa: E402
from noticedelta.db import make_engine, models  # noqa: E402
from noticedelta.web import consent  # noqa: E402
from noticedelta.web.app import create_app  # noqa: E402
from noticedelta.web.demo import seed_demo  # noqa: E402
from noticedelta.web.grants_api import attributes_from_json  # noqa: E402

TODAY = date(2026, 10, 30)
YOUTH = "(가상) 2026 부산 청년 창업 지원사업"
BUSAN = {
    "founded_on": "2021-01-01",
    "ceo_birth_date": "1993-05-01",
    "region_sido": "부산",
    "revenue_krw": 300_000_000,
}


@pytest.fixture
def env(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'g.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as s:
        seed_demo(s, TODAY)
        s.commit()
    app = create_app(factory, today=lambda: TODAY, contact="beta@example.org")
    return TestClient(app, follow_redirects=False), factory


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def make(client, **extra):
    r = client.post("/api/profiles", json={"agree": True, "attributes": BUSAN, **extra})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def test_json_attributes_are_cleaned_like_the_form():
    got = attributes_from_json({
        "founded_on": "2021-01-01", "region_sido": "달나라", "revenue_krw": "300,000,000",
        "employees": 3, "is_restart": True, "is_women_owned": "yes", "business_type": "corporation",
        "ceo_birth_date": "not a date",
    })  # fmt: skip
    assert got == {"founded_on": "2021-01-01", "revenue_krw": 300_000_000, "employees": 3,
                   "is_restart": True, "is_women_owned": False, "is_pre_founder": False,
                   "business_type": "corporation"}  # fmt: skip


def test_site_gives_consent_text_and_contact(env):
    client, _ = env
    r = client.get("/api/site")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["contact"] == "beta@example.org"
    assert body["consent"] == {"version": consent.VERSION, "items": consent.ITEMS,
                               "keep_until": consent.KEEP_UNTIL}  # fmt: skip
    assert "부산" in body["sido"] and body["group_names"]["near"] == "거의 해당"


def test_profile_needs_the_required_consent_and_saves_nothing_without_it(env):
    client, factory = env
    with factory() as s:
        before = s.scalar(sa.select(sa.func.count()).select_from(models.Profile))
    r = client.post("/api/profiles", json={"attributes": BUSAN})
    assert r.status_code == 400 and "동의" in r.json()["error"]
    assert client.post("/api/profiles", data={"agree": "on"}).status_code == 415
    with factory() as s:
        assert s.scalar(sa.select(sa.func.count()).select_from(models.Profile)) == before


def test_new_profile_returns_its_link_once_and_records_consent(env):
    client, factory = env
    token = make(client, research_ok=True)
    assert len(token) >= 24
    with factory() as s:
        p = s.get(models.Profile, people.resolve(s, token))
        assert p.attributes == {} and p.research_ok and p.consent_version == consent.VERSION
    got = client.get("/api/me/profile", headers=bearer(token))
    assert got.status_code == 200 and token not in got.text
    assert got.json() == {"attributes": {**BUSAN, "is_pre_founder": False, "is_women_owned": False,
                                         "is_restart": False},
                          "research_ok": True, "assist_ok": False}  # fmt: skip


def test_profile_with_my_link_attaches_to_me_instead_of_a_new_person(env):
    client, factory = env
    with factory() as s:  # 앱의 앞문이나 콘솔로 먼저 온 사람
        row, watcher = people.create(s, at=datetime.now(UTC))
        s.commit()
        pid = row.id
    body = {"agree": True, "attributes": BUSAN}
    r = client.post("/api/profiles", json=body, headers=bearer(watcher))
    assert r.status_code == 200 and "token" not in r.json()
    with factory() as s:
        assert s.get(models.Profile, pid) is not None
    assert client.get("/api/me/programs", headers=bearer(watcher)).status_code == 200
    assert client.post("/api/profiles", json=body, headers=bearer(watcher)).status_code == 409
    assert client.post("/api/profiles", json=body, headers=bearer("nope")).status_code == 401


def test_my_programs_groups_reasons_quotes_and_change_days(env):
    client, _ = env
    token = make(client, attributes={**BUSAN, "founded_on": "2019-10-20"})
    r = client.get("/api/me/programs", headers=bearer(token))
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["as_of"] == "2026-10-30" and body["group"] == "eligible"
    youth = next(p for p in body["items"] if p["title"] == YOUTH)
    assert youth["next_change"]["on"] == "2026-11-20"
    assert youth["next_change"]["before_name"] and youth["next_change"]["after_name"]
    assert any(
        r["quote"] == "○ 신청 자격: 공고일 기준 창업 7년 이내 기업" for r in youth["reasons"]
    )
    assert any("업력(개월)" in r["detail"] for r in youth["reasons"])
    near = client.get("/api/me/programs?group=near", headers=bearer(token)).json()
    assert near["group"] == "near" and all(p["near"] for p in near["items"])
    assert client.get("/api/me/programs?group=bogus", headers=bearer(token)).json()["group"] == (
        "eligible"
    )
    assert set(body["counts"]) == {"eligible", "near", "unknown"}


def test_me_needs_a_link_and_grants_needs_a_profile(env):
    client, factory = env
    assert client.get("/api/me/programs").status_code == 401
    assert client.get("/api/me/programs", headers=bearer("nope")).status_code == 401
    with factory() as s:  # 앱의 앞문으로만 온 사람: 지원사업 조건이 없다
        _, watcher = people.create(s, at=datetime.now(UTC))
        s.commit()
    assert client.get("/api/me/programs", headers=bearer(watcher)).status_code == 404
    assert client.get("/api/me/profile", headers=bearer(watcher)).status_code == 404


def test_saving_the_profile_changes_values_and_optional_consents(env):
    client, factory = env
    token = make(client, research_ok=True)
    r = client.post("/api/me/profile", headers=bearer(token),
                    json={"attributes": {**BUSAN, "region_sido": "서울"}, "assist_ok": True})  # fmt: skip
    assert r.status_code == 200
    got = client.get("/api/me/profile", headers=bearer(token)).json()
    assert got["attributes"]["region_sido"] == "서울"
    assert got["research_ok"] is False and got["assist_ok"] is True  # 빠진 선택 동의는 끈다
    assert client.get("/api/me/programs", headers=bearer(token)).json()["counts"]["eligible"] == 0
    r = client.post("/api/me/profile", headers=bearer(token), json={"attributes": {}})
    assert (
        "founded_on"
        not in client.get("/api/me/profile", headers=bearer(token)).json()["attributes"]
    )  # 비운 칸은 금고에서도 지운다
    assert client.post("/api/me/profile", headers=bearer(token), data={"x": "1"}).status_code == 415


def test_alerts_list_and_evidence_only_show_my_own(env):
    client, factory = env
    token, other = make(client), make(client)
    with factory() as s:
        pid = people.resolve(s, token)
        s.add(models.OutboxAlert(app_id="grant-alerts", app_version=1, idempotency_key="g-1",
                                 person_id=pid, item_id="demo-youth",
                                 payload={"message": "판정이 해당에서 비해당으로 바뀌었습니다."},
                                 status="sent", sent_at=datetime(2026, 10, 30, 9, 0)))  # fmt: skip
        s.commit()
        alert_id = s.scalar(sa.select(models.OutboxAlert.id))
    got = client.get("/api/me/alerts", headers=bearer(token)).json()["alerts"]
    assert [a["message"] for a in got] == ["판정이 해당에서 비해당으로 바뀌었습니다."]
    assert got[0]["sent_at"] == "2026-10-30T09:00:00+00:00" and got[0]["evidence"] is True
    assert client.get("/api/me/alerts", headers=bearer(other)).json()["alerts"] == []
    assert client.get(f"/api/me/alerts/{alert_id}", headers=bearer(other)).status_code == 404
    ev = client.get(f"/api/me/alerts/{alert_id}", headers=bearer(token))
    assert ev.status_code == 200
    assert ev.json()["item_id"] == "demo-youth" and isinstance(ev.json()["pairs"], list)


def test_delete_removes_everything_and_the_link_stops_working(env):
    client, factory = env
    token = make(client)
    assert client.delete("/api/me").status_code == 401
    r = client.delete("/api/me", headers=bearer(token))
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert client.get("/api/me/programs", headers=bearer(token)).status_code == 401
    with factory() as s:  # 앞문으로만 온 사람도 지울 수 있다
        _, watcher = people.create(s, at=datetime.now(UTC))
        s.commit()
    assert client.delete("/api/me", headers=bearer(watcher)).status_code == 200
    assert client.get("/api/me/apps/watch-board", headers=bearer(watcher)).status_code == 401


def test_program_page_is_public_with_fields_and_corrections(env):
    client, _ = env
    r = client.get("/api/programs/demo-youth")
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == YOUTH and isinstance(body["corrections"], list)
    assert all(f["name"] != "eligibility_rules" for f in body["fields"])
    assert all(set(f) == {"name", "label", "value", "verified"} for f in body["fields"])
    assert client.get("/api/programs/nope").status_code == 404


def test_saving_without_attributes_is_refused_instead_of_wiping_everything(env):
    client, _ = env
    token = make(client)
    r = client.post("/api/me/profile", headers=bearer(token), json={"assist_ok": True})
    assert r.status_code == 400
    assert client.get("/api/me/profile", headers=bearer(token)).json()["attributes"]["founded_on"]


def test_two_profiles_at_once_on_my_link_give_409_not_500(env, monkeypatch):
    from noticedelta.web import grants_api

    client, factory = env
    with factory() as s:
        row, watcher = people.create(s, at=datetime.now(UTC))
        s.commit()
        pid = row.id
    real = grants_api.consent.record

    def racing(s, profile, **kw):  # 다른 요청이 먼저 같은 사람의 조건을 넣었다(같은 기본 키)
        s.add(models.Profile(person_id=pid, attributes={}))
        s.flush()
        return real(s, profile, **kw)

    monkeypatch.setattr(grants_api.consent, "record", racing)
    r = client.post("/api/profiles", json={"agree": True, "attributes": BUSAN},
                    headers=bearer(watcher))  # fmt: skip
    assert r.status_code == 409
