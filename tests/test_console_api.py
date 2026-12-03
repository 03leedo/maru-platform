"""콘솔 읽기 API (docs/superpowers/specs/2026-12-03-front-split-design.md 4·5장, PR A)."""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy.orm import sessionmaker

from noticedelta import app_registry, people, vault
from noticedelta.appspec import AppDefinition
from noticedelta.db import make_engine, models
from noticedelta.grants import APP

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from noticedelta.web.app import create_app  # noqa: E402

T0 = datetime(2026, 11, 27, 9, tzinfo=UTC)
FRONT = "https://maru-front.example"


def definition(version, **change):
    data = APP.model_dump(mode="json", by_alias=True, exclude_none=True)
    data.update(id="my-watch", version=version, owner="person:x", **change)
    return AppDefinition.model_validate(data)


@pytest.fixture
def env(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'c.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as s:
        owner, token = people.create(s, at=T0)
        _, other_token = people.create(s, at=T0)
        app_registry.register(s, definition(1), at=T0)
        app_registry.enable(s, "my-watch", 1, at=T0)
        app_registry.register(s, definition(2, title="(가상) 고친 지킴이"), at=T0)
        app_registry.add_member(s, "my-watch", owner.id, "owner", at=T0)
        s.commit()
    runs = []

    def preview(draft, on):
        runs.append((draft.version, on.version))
        return {"summary": {"알림": 7}, "against_summary": {"알림": 5}, "missing_cassettes": 1,
                "against_missing": 0, "diff": {"new": 3, "gone": 1, "changed": 0,
                                               "broken_tests": 1, "fake_new": 1, "right_new": 2}}  # fmt: skip

    def build(rate=120, write_rate=30):
        app = create_app(factory, today=lambda: date(2026, 11, 27), now=lambda: T0,
                         cipher=vault.Cipher(vault.Cipher.new_key()), preview=preview,
                         front_origins=[FRONT], api_rate=rate, api_write_rate=write_rate)  # fmt: skip
        return TestClient(app)

    return build, token, other_token, runs


def auth(token):
    return {"Authorization": f"Bearer {token}"}


READS = ["/api/console", "/api/console/apps", "/api/console/apps/my-watch",
         "/api/console/sources", "/api/console/manage", "/api/console/managers"]  # fmt: skip


@pytest.mark.parametrize("path", READS)
def test_every_console_read_needs_a_bearer_token(env, path):
    build, token, _, _ = env
    client = build()
    r = client.get(path)
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
    assert client.get(path, headers=auth("not-a-token")).status_code == 401


@pytest.mark.parametrize("path", READS)
def test_console_reads_are_not_cached_and_never_echo_the_token(env, path):
    build, token, _, _ = env
    r = build().get(path, headers=auth(token))
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    assert token not in r.text
    assert set(r.json()["nav"]) == {"attention", "approvals"}


def test_home_lists_my_apps_with_cards(env):
    build, token, other, _ = env
    client = build()
    body = client.get("/api/console", headers=auth(token)).json()
    card = next(a for a in body["apps"] if a["id"] == "my-watch")
    assert card["current"] == 1 and card["versions"] == 2 and card["drafts"] == 1
    assert len(card["days"]) == 7 and card["badge"].startswith(("#", "var("))
    assert body["apps"] == client.get("/api/console/apps", headers=auth(token)).json()["apps"]
    assert {"items", "sev", "kind_counts", "grid", "tokens", "deadline"} <= set(body)
    theirs = client.get("/api/console", headers=auth(other)).json()
    assert theirs["apps"] == []  # 남의 앱은 안 보인다


def test_app_detail_is_only_for_my_apps(env):
    build, token, other, runs = env
    client = build()
    assert client.get("/api/console/apps/my-watch", headers=auth(other)).status_code == 404
    assert client.get("/api/console/apps/nope", headers=auth(token)).status_code == 404
    body = client.get("/api/console/apps/my-watch", headers=auth(token)).json()
    assert runs == []  # 열기만 해서는 돌리지 않는다
    assert (body["a"], body["b"]) == (1, 2)
    assert [v["state"] for v in body["versions"]] == ["enabled", "draft"]
    assert body["definition"]["sources"] and body["raw"].startswith("{")
    assert body["changes"] is None and body["result"] is None


def test_app_detail_compares_two_versions_only_when_asked(env):
    build, token, _, runs = env
    client = build()
    body = client.get("/api/console/apps/my-watch?a=1&b=2", headers=auth(token)).json()
    assert runs == [(2, 1)]
    assert any(c["path"] == "title" and "고친 지킴이" in c["after"] for c in body["changes"])
    assert body["result"]["diff"]["new"] == 3
    same = client.get("/api/console/apps/my-watch?a=1&b=1", headers=auth(token)).json()
    assert "같은 판끼리는" in same["note"]
    missing = client.get("/api/console/apps/my-watch?a=1&b=9", headers=auth(token)).json()
    assert "없는 판" in missing["note"]
    assert runs == [(2, 1)]


def test_sources_manage_and_managers_have_their_lists(env):
    build, token, _, _ = env
    client = build()
    src = client.get("/api/console/sources", headers=auth(token)).json()
    assert {"platform", "sources", "max_mb", "grid"} <= set(src)
    assert all({"id", "title", "kind", "readers", "held"} <= set(r) for r in src["platform"])
    manage = client.get("/api/console/manage", headers=auth(token)).json()
    assert manage["rows"] == [] and manage["label"] is None
    assert client.get("/api/console/managers", headers=auth(token)).json()["links"] == []


def test_cors_lets_only_the_front_write(env):
    build, _, _, _ = env
    client = build()
    ask = {"Access-Control-Request-Method": "POST",
           "Access-Control-Request-Headers": "authorization, content-type"}  # fmt: skip
    ok = client.options("/api/console", headers={"Origin": FRONT, **ask})
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == FRONT
    assert "POST" in ok.headers["access-control-allow-methods"]
    assert "DELETE" in ok.headers["access-control-allow-methods"]
    assert "content-type" in ok.headers["access-control-allow-headers"].lower()
    bad = client.options("/api/console", headers={"Origin": "https://evil.example", **ask})
    assert "access-control-allow-origin" not in bad.headers


def test_one_limit_covers_dashboard_and_console(env):
    build, token, _, _ = env
    client = build(rate=3)
    for path in ("/api/console", "/api/apps/my-watch/dashboard", "/api/console/sources"):
        assert client.get(path, headers=auth(token)).status_code != 429
    assert client.get("/api/console", headers=auth(token)).status_code == 429


def test_deadline_time_is_sent_with_its_zone():
    from noticedelta.web.console_api import deadline_json

    naive = {"id": "a1", "what": "켜기", "at": "2026-12-04T09:00:00", "hours": 3}
    assert deadline_json(naive)["at"] == "2026-12-04T09:00:00+00:00"  # DB 시각은 UTC
    assert deadline_json(None) is None


def test_dashboard_attach_refuses_a_rate_it_would_ignore(env):
    from fastapi import FastAPI

    from noticedelta.web import dashboard_api

    guard = dashboard_api.Guard(lambda: None, clock=lambda: T0, rate=5)
    with pytest.raises(ValueError):
        dashboard_api.attach(FastAPI(), lambda: None, clock=lambda: T0, root=lambda: None,
                             origins=(), rate=10, guard=guard)  # fmt: skip


def test_writes_have_their_own_lower_limit_per_person(env):
    build, token, _, _ = env
    url = "/api/console/sessions/nope/close"
    limited = build(write_rate=2)
    assert [limited.post(url, json={}, headers=auth(token)).status_code for _ in range(3)] == [
        404, 404, 429]  # fmt: skip
    assert limited.get("/api/console", headers=auth(token)).status_code == 200  # 읽기는 따로


def test_invite_lookups_have_their_own_address_limit(env):
    build, _, _, _ = env
    client = build(rate=2)
    for _ in range(2):  # 틀린 토큰으로 주소 한도를 채워도
        client.get("/api/console", headers=auth("wrong"))
    assert client.get("/api/console", headers=auth("wrong")).status_code == 429
    assert (
        client.post("/api/invites/peek", json={"code": "nope"}).status_code == 404
    )  # 초대 조회는 따로
