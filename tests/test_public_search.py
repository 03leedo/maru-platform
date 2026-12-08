"""공개 검색: 토큰 없이, 앱 관리자가 허용한 사이트에서만, 주소·앱 한도. 앱 검색의 하이브리드."""

from __future__ import annotations

import pytest
from test_app_search import Fake, add_item
from test_dashboard import NOW, dash_app
from test_dashboard import db as db  # noqa: F401  (픽스처)

from noticedelta import app_registry, people, vault, vector_index
from noticedelta.appspec import AppDefinition

pytest.importorskip("fastapi")
SHOP = "https://shop.example"
PUBLIC = {
    "embedding": "intfloat/multilingual-e5-small",
    "public": {"origins": [SHOP], "per_minute": 5},
}


def _put(s, app):
    app_registry.register(s, app, at=NOW)


def _with_search(app_id, search, version=1):
    data = dash_app(app_id=app_id).model_dump(mode="json", by_alias=True)
    return AppDefinition.model_validate(data | {"search": search, "version": version})


def _build(db, embedder):  # noqa: F811
    from fastapi.testclient import TestClient

    from noticedelta.web.app import create_app

    fake = Fake()
    with db() as s:
        owner, token = people.create(s, at=NOW)
        add_item(s, "kstartup", "faq-1", [["교환·환불은 받은 날부터 7일 안에 신청합니다"]])
        add_item(s, "kstartup", "faq-2", [["오후 2시 전 주문은 당일 출고합니다"]])
        _put(s, _with_search("shop", PUBLIC))
        app_registry.enable(s, "shop", 1, at=NOW)
        app_registry.add_member(s, "shop", owner.id, app_registry.OWNER, at=NOW)
        _put(s, _with_search("draft-pub", None))
        app_registry.enable(s, "draft-pub", 1, at=NOW)
        _put(s, _with_search("draft-pub", PUBLIC, version=2))  # 미리보기 판에만 공개
        _put(s, _with_search("plain", None))
        app_registry.enable(s, "plain", 1, at=NOW)
        vector_index.embed_sources(s, ["kstartup"], fake)
        s.commit()
    app = create_app(db, now=lambda: NOW, cipher=vault.Cipher(vault.Cipher.new_key()),
                     front_origins=["https://maru-front.example"],
                     embedder_for=lambda model, sensitive: embedder or fake)  # fmt: skip
    return TestClient(app), token, app


@pytest.fixture
def api(db):  # noqa: F811
    client, token, _ = _build(db, None)
    return client, token


def pub(client, q="반품 기한", app="shop", origin=SHOP):
    headers = {"Origin": origin} if origin else {}
    return client.get(f"/api/public/apps/{app}/search", params={"q": q}, headers=headers)


def test_public_search_ok_with_listed_origin(api):
    client, _ = api
    r = pub(client)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == SHOP
    assert "origin" in r.headers["vary"].lower() and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["vectors"] is True
    assert body["hits"][0]["text"].startswith("교환·환불은")
    assert set(body["hits"][0]) == {"title", "where", "text", "url", "source"}
    assert "segment_id" not in r.text and "item_id" not in r.text


def test_public_search_requires_listed_origin(api):
    client, _ = api
    for origin in (None, "https://evil.example"):
        r = pub(client, origin=origin)
        assert r.status_code == 403
        assert "access-control-allow-origin" not in r.headers


def test_public_search_off_or_missing(api):
    client, _ = api
    assert pub(client, app="plain").status_code == 404
    assert pub(client, app="nope").status_code == 404


def test_public_search_uses_enabled_version(api):
    client, _ = api
    assert pub(client, app="draft-pub").status_code == 404


def test_public_search_rate_per_address(api):
    client, _ = api
    codes = [pub(client).status_code for _ in range(6)]
    assert codes[:5] == [200] * 5 and codes[5] == 429


def test_public_search_global_cap(api, monkeypatch):
    from noticedelta.web import dashboard_api

    monkeypatch.setattr(dashboard_api, "PUBLIC_APP_RATE", 3)
    client, _ = api
    codes = [pub(client).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_public_search_query_limits(api):
    client, _ = api
    assert pub(client, q="  ").status_code == 400
    assert pub(client, q="가" * 201).status_code == 400


def test_app_search_uses_hybrid_when_embedding_on(api):
    client, token = api
    r = client.get("/api/apps/shop/search", params={"q": "반품 기한"},
                   headers={"Authorization": f"Bearer {token}"})  # fmt: skip
    assert r.status_code == 200
    assert r.json()["hits"][0]["text"].startswith("교환·환불은")


def test_one_address_cannot_use_up_the_app_cap(db, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    from noticedelta.web import dashboard_api

    monkeypatch.setattr(dashboard_api, "PUBLIC_APP_RATE", 8)
    client, _, app = _build(db, None)
    codes = [pub(client).status_code for _ in range(12)]  # 한 주소: 5번만 된다
    assert codes.count(200) == 5
    other = TestClient(app, client=("10.0.0.2", 5000))
    assert pub(other).status_code == 200  # 거절된 요청은 앱 한도에 세지 않았다


def test_rejections_after_origin_check_carry_cors(api):
    client, _ = api
    for _ in range(5):
        pub(client)
    r = pub(client)
    assert r.status_code == 429 and r.headers["access-control-allow-origin"] == SHOP
    r = pub(client, q="  ")
    assert r.status_code == 400 and r.headers["access-control-allow-origin"] == SHOP


def test_public_search_falls_back_to_keywords_when_model_fails(db):  # noqa: F811
    from test_app_search import Boom

    client, _, _ = _build(db, Boom())
    r = pub(client, q="교환·환불은")
    assert r.status_code == 200 and r.json()["vectors"] is False
    assert r.json()["hits"][0]["text"].startswith("교환·환불은")


def test_rejected_calls_count_against_the_address(api, monkeypatch):
    from noticedelta.web import dashboard_api

    monkeypatch.setattr(dashboard_api, "PUBLIC_ADDRESS_RATE", 3)
    client, _ = api
    codes = [pub(client, origin=None).status_code for _ in range(4)]
    assert codes == [403, 403, 403, 429]


def test_limiter_forgets_old_keys(monkeypatch):
    from noticedelta.web import dashboard_api

    now = [0.0]
    monkeypatch.setattr(dashboard_api.time, "monotonic", lambda: now[0])
    lim = dashboard_api.Limiter(5)
    for i in range(100):
        lim.hit(f"k{i}")
    now[0] = 200.0
    lim.hit("new")
    assert list(lim.calls) == ["new"]
