"""앱의 앞문: 마루가 앱 정의에서 만드는 화면 (docs/superpowers/specs/2026-12-02-app-front-design.md)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import sessionmaker

from noticedelta import app_registry, people, vault
from noticedelta.appspec import AppDefinition
from noticedelta.db import make_engine, models
from noticedelta.grants import APP

pytest.importorskip("fastapi")

T0 = datetime(2026, 12, 2, 0, tzinfo=UTC)


def watch_app(app_id="watch-board", *, model="watchlist"):
    data = APP.model_dump(mode="json", by_alias=True, exclude_none=True)
    data.update(
        id=app_id, version=1, title="(가상) 공고 지켜보기", owner="person:x", sensitivity="public"
    )
    data["subjects"] = {"model": model}
    data["sources"] = [{"id": "kstartup", "read": ["biz_pbanc_nm", "pbanc_rcpt_end_dt"]}]
    data["engine"]["fields"] = {"deadline": {"type": "datetime", "from": {"meta": "apply_end"}}}
    data["alerts"] = {"rules": [{"on": "field_changed", "fields": ["deadline"]}], "channels": ["inbox"],
                      "hold": {"mass_impact": 20, "min_confidence": 0.7}}  # fmt: skip
    data["labels"] = {"fields": {"deadline": "마감일"}}
    return AppDefinition.model_validate(data)


@pytest.fixture
def web(tmp_path):
    from fastapi.testclient import TestClient

    from noticedelta.web.app import create_app

    engine = make_engine(f"sqlite:///{tmp_path / 'f.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as s:
        for sid in ("kstartup", "demo"):
            s.add(models.Source(id=sid, name=sid))
        s.flush()
        for key, title, source in (("K1", "(가상) 청년 창업 지원", "kstartup"),
                                   ("K2", "(가상) 수출 바우처", "kstartup"),
                                   ("K3", "(가상) 지난 공고", "kstartup"),
                                   ("D1", "(가상) 다른 출처 공고", "demo")):  # fmt: skip
            s.add(models.Item(id=key, title=title, title_key=key, org="기관", current_version_no=1))
            s.flush()
            s.add(models.Notice(id=f"n{key}", source_id=source, external_id=key, title=title,
                                item_id=key, url=f"https://example.org/{key}",
                                status="closed" if key == "K3" else "open"))  # fmt: skip
        owner, owner_token = people.create(s, at=T0)
        s.add(models.Profile(person_id=owner.id, attributes={}))
        other, other_token = people.create(s, at=T0)
        for app in (watch_app(), watch_app("rule-board", model="rules")):
            app_registry.register(s, app, at=T0)
            app_registry.enable(s, app.id, 1, at=T0)
            app_registry.add_member(s, app.id, owner.id, app_registry.OWNER, at=T0)
        app_registry.register(s, watch_app("draft-board"), at=T0)  # 켜지 않은 앱
        s.commit()
        ids = {"owner": owner.id, "other": other.id}
    app = create_app(factory, now=lambda: T0, cipher=vault.Cipher(vault.Cipher.new_key()))
    client = TestClient(app)
    tokens = {"owner": owner_token, "other": other_token}
    return client, factory, tokens, ids


def rows(factory, person_id=None):
    with factory() as s:
        q = s.query(models.SubscriptionRow)
        if person_id:
            q = q.filter_by(person_id=person_id)
        return sorted((r.person_id, r.item_id, r.app_id) for r in q.all())


def test_public_app_page_shows_what_it_watches(web):
    client, *_ = web
    page = client.get("/a/watch-board").text
    assert "(가상) 공고 지켜보기" in page and "마감일" in page
    assert "공공누리" in page or "이용" in page  # 출처 표기
    assert "(가상) 청년 창업 지원" in page and "(가상) 수출 바우처" in page
    assert (
        "(가상) 지난 공고" not in page and "(가상) 다른 출처 공고" not in page
    )  # 닫힌 것, 다른 출처
    assert "(가상) 수출 바우처" not in client.get("/a/watch-board?q=청년").text
    assert 'name="item"' in page and 'action="/a/watch-board/watch"' in page


def test_first_visit_makes_a_link_and_watches(web):
    client, factory, *_ = web
    r = client.post("/a/watch-board/watch", data={"item": ["K1", "K2"]}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/p/")
    token = r.headers["location"].split("/")[2]
    with factory() as s:
        person = people.resolve(s, token)
    assert rows(factory, person) == [(person, "K1", "watch-board"), (person, "K2", "watch-board")]
    page = client.get(r.headers["location"]).text
    assert "(가상) 청년 창업 지원" in page and "열쇠" in page


def test_watching_with_my_token_adds_to_me(web):
    client, factory, tokens, ids = web
    r = client.post("/a/watch-board/watch", data={"item": ["K1"], "token": tokens["other"]},
                    follow_redirects=False)  # fmt: skip
    assert r.headers["location"] == f"/p/{tokens['other']}/a/watch-board"
    assert rows(factory, ids["other"]) == [(ids["other"], "K1", "watch-board")]


def test_watching_twice_keeps_one_row(web):
    client, factory, tokens, ids = web
    for _ in range(2):
        client.post("/a/watch-board/watch", data={"item": ["K1"], "token": tokens["other"]})
    assert rows(factory, ids["other"]) == [(ids["other"], "K1", "watch-board")]


def test_watch_rejects_items_outside_the_app(web):
    client, factory, tokens, _ = web
    for item in ("D1", "nope", "K3"):  # 다른 출처, 없는 것, 닫힌 공고
        r = client.post("/a/watch-board/watch", data={"item": [item], "token": tokens["other"]})
        assert r.status_code == 400
    assert rows(factory) == []


def test_non_watchlist_apps_cannot_be_watched(web):
    client, factory, tokens, _ = web
    page = client.get("/a/rule-board").text
    assert 'name="item"' not in page and "아직 이 화면에서 구독할 수 없습니다" in page
    assert client.post("/a/rule-board/watch", data={"item": ["K1"]}).status_code == 400
    assert client.get("/a/draft-board").status_code == 404  # 켜지 않은 앱
    assert client.get("/a/nope").status_code == 404
    assert rows(factory) == []


def test_grants_app_redirects_to_its_own_page(web):
    client, *_ = web
    r = client.get(f"/a/{APP.id}", follow_redirects=False)
    assert r.status_code in (302, 303, 307) and r.headers["location"] == "/grants"


def test_unwatch_removes_the_row(web):
    client, factory, tokens, ids = web
    client.post("/a/watch-board/watch", data={"item": ["K1", "K2"], "token": tokens["other"]})
    r = client.post(f"/p/{tokens['other']}/a/watch-board/unwatch/K1", follow_redirects=False)
    assert r.status_code == 303
    assert rows(factory, ids["other"]) == [(ids["other"], "K2", "watch-board")]


def test_my_app_page_needs_my_token(web):
    client, factory, tokens, ids = web
    client.post("/a/watch-board/watch", data={"item": ["K1"], "token": tokens["other"]})
    assert client.get("/p/nope/a/watch-board").status_code == 404
    assert client.post("/p/nope/a/watch-board/unwatch/K1").status_code == 404
    assert client.get(f"/p/{tokens['other']}/a/nope").status_code == 404
    assert rows(factory, ids["other"]) == [(ids["other"], "K1", "watch-board")]


def test_my_app_page_shows_only_this_apps_alerts(web):
    client, factory, tokens, ids = web
    with factory() as s:
        for app_id, text in (("watch-board", "마감이 12월 12일로 늦춰졌습니다"),
                             ("rule-board", "다른 앱의 알림")):  # fmt: skip
            s.add(models.OutboxAlert(idempotency_key=f"a-{app_id}", person_id=ids["other"],
                                     item_id="K1", payload={"message": text, "field": "deadline"},
                                     status="sent", app_id=app_id, app_version=1, sent_at=T0))  # fmt: skip
        s.commit()
    page = client.get(f"/p/{tokens['other']}/a/watch-board").text
    assert "마감이 12월 12일로 늦춰졌습니다" in page and "다른 앱의 알림" not in page


def test_console_app_detail_links_the_app_page(web):
    client, factory, tokens, _ = web
    client.post("/a/watch-board/watch", data={"item": ["K1"], "token": tokens["other"]})
    page = client.get(f"/p/{tokens['owner']}/apps/watch-board").text
    assert 'href="/a/watch-board"' in page and "지켜보는 사람 1명" in page


def test_deleting_me_removes_my_watches(web):
    client, factory, tokens, ids = web
    client.post("/a/watch-board/watch", data={"item": ["K1"], "token": tokens["owner"]})
    assert rows(factory, ids["owner"])
    client.post(f"/p/{tokens['owner']}/delete")
    assert rows(factory, ids["owner"]) == []


def test_a_front_visitor_can_delete_themselves(web):
    client, factory, *_ = web
    r = client.post("/a/watch-board/watch", data={"item": ["K1"]}, follow_redirects=False)
    token = r.headers["location"].split("/")[2]
    assert (
        "/p/" + token + "/delete" in client.get(r.headers["location"]).text
    )  # 내 앱 화면에 지우기 길
    assert client.get(f"/p/{token}/delete").status_code == 200  # 지원사업 프로필이 없어도
    assert client.post(f"/p/{token}/delete", follow_redirects=False).status_code == 303
    assert rows(factory) == []
    with factory() as s:
        assert people.resolve(s, token) is None


def test_watching_again_refreshes_fields_and_version(web):
    client, factory, tokens, ids = web
    with factory() as s:
        s.add(models.SubscriptionRow(person_id=ids["other"], item_id="K1", app_id="watch-board",
                                     app_version=0, fields=["old"]))  # fmt: skip
        s.commit()
    client.post("/a/watch-board/watch", data={"item": ["K1"], "token": tokens["other"]})
    with factory() as s:
        row = s.query(models.SubscriptionRow).filter_by(person_id=ids["other"]).one()
        assert (row.fields, row.app_version) == (["deadline"], 1)


def test_watchlist_app_without_field_rules_is_not_watchable(web):
    client, factory, *_ = web
    data = watch_app("quiet-board").model_dump(mode="json", by_alias=True, exclude_none=True)
    data["alerts"]["rules"] = [{"on": "verdict_changed"}]
    with factory() as s:
        app_registry.register(s, AppDefinition.model_validate(data), at=T0)
        app_registry.enable(s, "quiet-board", 1, at=T0)
        s.commit()
    page = client.get("/a/quiet-board").text
    assert 'name="item"' not in page and "아직 이 화면에서 구독할 수 없습니다" in page
    assert client.post("/a/quiet-board/watch", data={"item": ["K1"]}).status_code == 400


def test_double_submit_does_not_fail(web, monkeypatch):
    import sqlalchemy.exc

    from noticedelta.web import front

    client, _, tokens, _ = web

    def raced(*a, **k):
        raise sqlalchemy.exc.IntegrityError("insert", {}, Exception("UNIQUE constraint failed"))

    monkeypatch.setattr(front, "watch", raced)  # 다른 요청이 같은 행을 먼저 넣었다
    r = client.post("/a/watch-board/watch", data={"item": ["K1"], "token": tokens["other"]},
                    follow_redirects=False)  # fmt: skip
    assert r.status_code == 303


def test_original_links_are_only_http(web):
    client, factory, *_ = web
    with factory() as s:
        s.add(
            models.Item(
                id="K4", title="(가상) 링크 이상한 공고", title_key="K4", current_version_no=1
            )
        )
        s.flush()
        s.add(models.Notice(id="nK4", source_id="kstartup", external_id="K4", title="t", item_id="K4",
                            url="javascript:alert(1)", status="open"))  # fmt: skip
        s.commit()
    page = client.get("/a/watch-board").text
    assert "(가상) 링크 이상한 공고" in page and "javascript:" not in page


def test_mine_and_unwatch_respect_the_app_kind(web):
    client, factory, tokens, ids = web
    r = client.get(f"/p/{tokens['other']}/a/{APP.id}", follow_redirects=False)
    assert r.status_code in (302, 303, 307) and r.headers["location"] == "/grants"
    with factory() as s:
        s.add(models.SubscriptionRow(person_id=ids["other"], item_id="K2", app_id="rule-board",
                                     app_version=1, fields=[]))  # fmt: skip
        s.commit()
    assert client.post(f"/p/{tokens['other']}/a/rule-board/unwatch/K2").status_code == 400
    assert rows(factory, ids["other"]) == [(ids["other"], "K2", "rule-board")]


def test_title_search_treats_wildcards_literally(web):
    client, *_ = web
    assert "(가상) 청년 창업 지원" not in client.get("/a/watch-board?q=%25").text
    assert "(가상) 청년 창업 지원" not in client.get("/a/watch-board?q=_").text


# --- 앱의 앞문 API (front-split 설계 PR C) ---


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_api_front_is_public_and_lists_open_items(web):
    client, *_ = web
    r = client.get("/api/apps/watch-board/front")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["app"]["title"] == "(가상) 공고 지켜보기" and body["field_labels"] == ["마감일"]
    assert body["watchable"] is True and body["grants"] is False
    assert {i["item_id"] for i in body["items"]} == {"K1", "K2"}  # 닫힌 것, 다른 출처는 없다
    assert body["sources"][0]["license"]
    assert [
        i["item_id"] for i in client.get("/api/apps/watch-board/front?q=청년").json()["items"]
    ] == ["K1"]
    assert client.get("/api/apps/draft-board/front").status_code == 404  # 켜지 않은 앱
    assert client.get("/api/apps/rule-board/front").json()["watchable"] is False
    assert client.get(f"/api/apps/{APP.id}/front").json()["grants"] is True


def test_api_first_watch_makes_a_link_once(web):
    client, factory, *_ = web
    r = client.post("/api/apps/watch-board/watch", json={"items": ["K1", "K2"]})
    assert r.status_code == 200
    token = r.json()["token"]
    with factory() as s:
        person = people.resolve(s, token)
    assert rows(factory, person) == [(person, "K1", "watch-board"), (person, "K2", "watch-board")]
    mine = client.get("/api/me/apps/watch-board", headers=bearer(token))
    assert mine.status_code == 200 and token not in mine.text
    assert {m["item_id"] for m in mine.json()["mine"]} == {"K1", "K2"}


def test_api_watch_with_my_token_adds_to_me_and_checks_items(web):
    client, factory, tokens, ids = web
    me = bearer(tokens["other"])
    r = client.post("/api/apps/watch-board/watch", json={"items": ["K1"]}, headers=me)
    assert r.status_code == 200 and "token" not in r.json()
    assert rows(factory, ids["other"]) == [(ids["other"], "K1", "watch-board")]
    assert (
        client.post("/api/apps/watch-board/watch", json={"items": ["D1"]}, headers=me).status_code
        == 400
    )
    assert (
        client.post("/api/apps/rule-board/watch", json={"items": ["K1"]}, headers=me).status_code
        == 400
    )
    assert (
        client.post(
            "/api/apps/watch-board/watch", json={"items": ["K1"]}, headers=bearer("nope")
        ).status_code
        == 401
    )  # 틀린 토큰으로 새 사람을 만들지 않는다
    assert client.post("/api/apps/watch-board/watch", data={"item": "K1"}).status_code == 415
    assert client.post("/api/apps/watch-board/watch", json={"items": "K1"}).status_code == 400


def test_api_my_app_shows_only_this_apps_alerts_and_unwatches(web):
    client, factory, tokens, ids = web
    me = bearer(tokens["other"])
    client.post("/api/apps/watch-board/watch", json={"items": ["K1", "K2"]}, headers=me)
    with factory() as s:
        for app_id, text in (
            ("watch-board", "마감이 늦춰졌습니다"),
            ("rule-board", "다른 앱 알림"),
        ):
            s.add(models.OutboxAlert(idempotency_key=f"api-{app_id}", person_id=ids["other"],
                                     item_id="K1", payload={"message": text}, status="sent",
                                     app_id=app_id, app_version=1, sent_at=T0))  # fmt: skip
        s.commit()
    body = client.get("/api/me/apps/watch-board", headers=me).json()
    assert [a["message"] for a in body["alerts"]] == ["마감이 늦춰졌습니다"]
    assert body["alerts"][0]["sent_at"].endswith("+00:00")
    assert client.get("/api/me/apps/watch-board").status_code == 401
    assert client.delete("/api/me/apps/watch-board/watch/K1", headers=me).status_code == 200
    assert rows(factory, ids["other"]) == [(ids["other"], "K2", "watch-board")]
    assert client.delete("/api/me/apps/watch-board/watch/K1").status_code == 401


def test_api_unwatch_works_even_when_the_app_is_no_longer_watchable(web):
    client, factory, tokens, ids = web
    me = bearer(tokens["other"])
    with factory() as s:
        for app_id, item in (
            ("rule-board", "K2"),
            ("draft-board", "K1"),
        ):  # 지켜보기 앱이 아닌 판, 꺼진 앱
            s.add(models.SubscriptionRow(person_id=ids["other"], item_id=item, app_id=app_id,
                                         app_version=1, fields=["deadline"]))  # fmt: skip
        s.commit()
    assert client.delete("/api/me/apps/rule-board/watch/K2", headers=me).status_code == 200
    assert client.delete("/api/me/apps/draft-board/watch/K1", headers=me).status_code == 200
    assert rows(factory, ids["other"]) == []
