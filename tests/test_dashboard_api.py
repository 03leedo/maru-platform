"""읽기 전용 대시보드 API (docs/superpowers/specs/2026-12-03-home-dashboard-design.md)."""

from __future__ import annotations

from datetime import timedelta

import pytest
import sqlalchemy as sa
from test_dashboard import NOW, dash_app
from test_dashboard import db as db  # noqa: F401  (픽스처)

from noticedelta import app_registry, people, vault
from noticedelta.appspec import AppDefinition
from noticedelta.db import models

pytest.importorskip("fastapi")
FRONT = "https://maru-front.example"


@pytest.fixture
def api(db):  # noqa: F811
    from fastapi.testclient import TestClient

    from noticedelta.web.app import create_app

    with db() as s:
        owner, owner_token = people.create(s, at=NOW)
        _, other_token = people.create(s, at=NOW)
        gone, gone_token = people.create(s, at=NOW)
        app_registry.register(
            s, dash_app(dashboard={"blocks": [{"type": "metric", "what": "open_items"}]}), at=NOW
        )
        app_registry.enable(s, "dash-board", 1, at=NOW)
        v2 = dash_app(dashboard={"title": "초안", "blocks": [{"type": "sources"}]}).model_dump(
            mode="json", by_alias=True
        )
        app_registry.register(s, AppDefinition.model_validate(v2 | {"version": 2}), at=NOW)
        app_registry.add_member(s, "dash-board", owner.id, app_registry.OWNER, at=NOW)
        app_registry.add_member(s, "dash-board", gone.id, app_registry.OWNER, at=NOW)
        s.execute(sa.update(models.AppMemberRow).where(models.AppMemberRow.person_id == gone.id)
                  .values(removed_at=NOW - timedelta(hours=1)))  # fmt: skip
        s.commit()
    app = create_app(db, now=lambda: NOW, cipher=vault.Cipher(vault.Cipher.new_key()),
                     front_origins=[FRONT], api_rate=3)  # fmt: skip
    return TestClient(app), {"owner": owner_token, "other": other_token, "gone": gone_token}


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_owner_gets_enabled_version_by_default(api):
    client, t = api
    r = client.get("/api/apps/dash-board/dashboard", headers=auth(t["owner"]))
    assert r.status_code == 200
    body = r.json()
    assert body["app"]["version"] == 1 and body["enabled_version"] == 1 and body["preview"] is False
    assert body["blocks"][0]["data"]["value"] == 4
    assert r.headers["cache-control"] == "no-store"


def test_draft_version_is_a_preview(api):
    client, t = api
    body = client.get("/api/apps/dash-board/dashboard?version=2", headers=auth(t["owner"])).json()
    assert body["app"]["version"] == 2 and body["preview"] is True
    assert body["dashboard"] == {"title": "초안"} and body["blocks"][0]["type"] == "sources"
    r = client.get("/api/apps/dash-board/dashboard?version=9", headers=auth(t["owner"]))
    assert r.status_code == 404


def test_auth_failures(api):
    client, t = api
    r = client.get("/api/apps/dash-board/dashboard")
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
    assert client.get("/api/apps/dash-board/dashboard", headers=auth("wrong")).status_code == 401


def test_only_members(api):
    client, t = api
    assert client.get("/api/apps/dash-board/dashboard", headers=auth(t["other"])).status_code == 403
    assert client.get("/api/apps/dash-board/dashboard", headers=auth(t["gone"])).status_code == 403
    # 없는 앱도 멤버가 아니면 403(앱이 있는지 알리지 않는다)
    assert client.get("/api/apps/nope/dashboard", headers=auth(t["owner"])).status_code == 403


def test_token_never_echoed(api):
    client, t = api
    r = client.get("/api/apps/dash-board/dashboard", headers=auth(t["other"]))
    assert t["other"] not in r.text


def test_failed_auth_is_rate_limited(api):
    client, _ = api
    codes = [
        client.get("/api/apps/dash-board/dashboard", headers=auth("bad")).status_code
        for _ in range(5)
    ]
    assert codes[:3] == [401, 401, 401] and codes[-1] == 429


def test_search_needs_words_and_returns_hits(api):
    client, t = api
    r = client.get("/api/apps/dash-board/search?q=", headers=auth(t["owner"]))
    assert r.status_code == 400
    r = client.get("/api/apps/dash-board/search?q=창업", headers=auth(t["owner"]))
    assert r.status_code == 200 and r.json()["hits"] == []
    assert (
        client.get("/api/apps/dash-board/search?q=창업", headers=auth(t["other"])).status_code
        == 403
    )


def test_cors_only_for_allowed_front_on_api(api):
    client, t = api
    pre = client.options("/api/apps/dash-board/dashboard", headers={
        "Origin": FRONT, "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization"})  # fmt: skip
    assert pre.status_code == 200
    assert pre.headers["access-control-allow-origin"] == FRONT
    assert "authorization" in pre.headers["access-control-allow-headers"].lower()
    got = client.get(
        "/api/apps/dash-board/dashboard", headers={**auth(t["owner"]), "Origin": FRONT}
    )
    assert got.headers["access-control-allow-origin"] == FRONT
    evil = client.get(
        "/api/apps/dash-board/dashboard",
        headers={**auth(t["owner"]), "Origin": "https://evil.example"},
    )
    assert "access-control-allow-origin" not in evil.headers
    page = client.get("/", headers={"Origin": FRONT})
    assert "access-control-allow-origin" not in page.headers


def test_front_url_moves_home_and_console_links_the_dashboard(db):  # noqa: F811
    from fastapi.testclient import TestClient

    from noticedelta.web.app import create_app

    with db() as s:
        owner, token = people.create(s, at=NOW)
        s.add(models.Profile(person_id=owner.id, attributes={}))
        app_registry.register(s, dash_app(), at=NOW)
        app_registry.enable(s, "dash-board", 1, at=NOW)
        app_registry.add_member(s, "dash-board", owner.id, app_registry.OWNER, at=NOW)
        s.commit()
    client = TestClient(create_app(db, now=lambda: NOW, cipher=vault.Cipher(vault.Cipher.new_key()),
                                   front_url=FRONT + "/"), follow_redirects=False)  # fmt: skip
    home = client.get("/")
    assert home.status_code == 302 and home.headers["location"] == FRONT + "/"
    old = client.get(f"/p/{token}/apps/dash-board")  # 옛 화면은 프론트의 콘솔로 넘긴다
    assert old.headers["location"] == f"{FRONT}/console/app?app=dash-board#token={token}"
    got = client.get("/api/console/apps/dash-board", headers={"Authorization": f"Bearer {token}"})
    assert got.json()["dashboard_version"] == 1  # 프론트가 탭의 토큰으로 대시보드 링크를 만든다
    plain = TestClient(create_app(db, now=lambda: NOW, cipher=vault.Cipher(vault.Cipher.new_key())))
    assert plain.get("/").status_code == 200  # 프론트 주소가 없으면 지금 홈
    assert "/dashboard#" not in plain.get(f"/p/{token}/apps/dash-board").text


def test_bad_tokens_do_not_lock_out_members(api):
    client, t = api
    for _ in range(5):
        client.get("/api/apps/dash-board/dashboard", headers=auth("bad"))
    # 같은 주소(프록시 뒤라면 모두 같은 주소)라도 맞는 토큰은 막지 않는다
    r = client.get("/api/apps/dash-board/dashboard", headers=auth(t["owner"]))
    assert r.status_code == 200


def test_limiter_does_not_grow_on_reads():
    from noticedelta.web.dashboard_api import Limiter

    limits = Limiter(2)
    assert limits.full("a") is False and limits.calls == {}


def test_search_merges_sources_by_score():
    from noticedelta.web.dashboard_api import merge_hits

    a = {"hits": [{"text": "창업", "source": "a", "url": "javascript:x"}] * 3,
         "attribution": [{"source": "a"}]}  # fmt: skip
    b = {"hits": [{"text": "창업 창업 창업", "source": "b", "url": "https://b"}],
         "attribution": [{"source": "b"}]}  # fmt: skip
    out = merge_hits([a, b], ["창업"], limit=2)
    assert [h["source"] for h in out["hits"]] == ["b", "a"]
    assert out["hits"][1]["url"] is None
    c = merge_hits([a, b], ["창업"], limit=1)
    assert c["attribution"] == [{"source": "b"}]  # 잘려 나간 출처는 출처 표시에서도 뺀다


def test_console_hides_dashboard_link_without_a_dashboard(db):  # noqa: F811
    from fastapi.testclient import TestClient

    from noticedelta.web.app import create_app

    plain = dash_app().model_dump(mode="json", by_alias=True) | {"dashboard": None}
    with db() as s:
        owner, token = people.create(s, at=NOW)
        s.add(models.Profile(person_id=owner.id, attributes={}))
        app_registry.register(s, AppDefinition.model_validate(plain), at=NOW)
        app_registry.enable(s, "dash-board", 1, at=NOW)
        app_registry.add_member(s, "dash-board", owner.id, app_registry.OWNER, at=NOW)
        s.commit()
    client = TestClient(create_app(db, now=lambda: NOW, cipher=vault.Cipher(vault.Cipher.new_key()),
                                   front_url=FRONT))  # fmt: skip
    assert "/dashboard#" not in client.get(f"/p/{token}/apps/dash-board").text
