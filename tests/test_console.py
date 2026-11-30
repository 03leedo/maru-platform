"""플랫폼 콘솔: 주의할 일, 예산, 정의, 플랫폼 출처 (docs/superpowers/specs/2026-11-30-platform-console-design.md)."""

from __future__ import annotations

import copy
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from noticedelta import app_registry, people, vault
from noticedelta.appspec import AppDefinition
from noticedelta.db import make_engine, models
from noticedelta.grants import APP
from noticedelta.sources import CATALOG
from noticedelta.web import brand
from noticedelta.web.console import (
    AppView,
    attention,
    budget_view,
    definition_view,
    kst,
    platform_sources,
)

T0 = datetime(2026, 12, 1, 0, tzinfo=UTC)


def body(app_id, version, *, title="(가상) 지킴이", alert_fields=("deadline",)):
    data = APP.model_dump(mode="json", by_alias=True, exclude_none=True)
    data.update(id=app_id, version=version, title=title, owner="person:x")
    data["alerts"]["rules"] = [{"on": "field_changed", "fields": list(alert_fields)}]
    return data


def row(app_id, version, **kw):
    return models.AppDefinitionRow(
        app_id=app_id, version=version, body=body(app_id, version, **kw), content_hash="x",
        created_at=T0, enabled_at=T0 if version <= 2 else None,
    )  # fmt: skip


def view(app_id, status, *, title="(가상) 지킴이", requested=("deadline",)):
    from noticedelta.appspec import AppDefinition

    versions = [row(app_id, 1, title=title), row(app_id, 2, title=title),
                row(app_id, 3, title=title, alert_fields=requested)]  # fmt: skip
    current = AppDefinition.model_validate(versions[1].body)
    lines = [] if status is None else ["(상태 문장)"]
    return AppView(app_id, current if status is not None else None, current, versions, status,
                   lines)  # fmt: skip


def st(*, held=0, today=0, daily=20_000, failed=None, gap=6.0, fields=None, collect=True,
       runs=28, shared_today=None, shared_daily=None):  # fmt: skip
    failed = failed or {}
    sources = ("bizinfo", "kstartup")
    return {
        "app": "w@2",
        "since": "2026-11-24T00:00",
        "collect": {
            "runs": runs,
            "longest_gap_hours": gap,
            "sources": {s: {"runs": runs, "failed": failed.get(s, 0)} for s in sources},
        }
        if collect
        else None,
        "drift_held": [],
        "attachments": {},
        "fields": fields or {},
        "alerts": {"held": held, "sent": 3},
        "budget": {
            "daily": daily,
            "today": today,
            "period": today * 3,
            "all_daily": 200_000,
            "all_today": today,
            "shared_daily": shared_daily,
            "shared_today": shared_today,
        },  # fmt: skip
    }


def card(tool, status, *, what="앱을 켠다", **arguments):
    return {"id": f"c-{tool}", "tool": tool, "status": status, "what": what,
            "arguments": arguments, "decide_by": "2026-12-01T09:00:00+00:00",
            "commit_after": "2026-12-01T03:40:00+00:00" if status == "approved" else None}  # fmt: skip


def drift(source, key, *, kind="changed", changed=32, compared=40):
    return SimpleNamespace(source=source, key=key, kind=kind, changed=changed, compared=compared)


def kinds(status):
    return [i.kind for i in attention([view("watch", status=status)], [], [], now=T0)]


def test_attention_orders_kinds_and_reads_each_condition():
    items = attention([view("watch", status=st(held=1, today=16_000, daily=20_000,
                                            failed={"bizinfo": 1}, gap=13.0,
                                            fields={"ok": 6, "needs_review": 4}))],
                      [card("enable_app", "held", app_id="watch", version=3),
                       card("send_inquiry", "approved", what="문의 메일을 보낸다")],
                      [drift("kstartup", "biz_trgt_age", changed=32, compared=40)], now=T0)  # fmt: skip
    assert [i.kind for i in items] == ["approval", "outgoing", "held_alerts", "drift",
                                       "collect", "collect", "budget", "review"]  # fmt: skip
    assert "「(가상) 지킴이」 판 3을 켜려 합니다" in items[0].text and items[0].href == "approvals"
    assert "12월 1일 18:00까지 승인하지 않으면 버립니다" in items[0].detail
    assert "문의 메일을 보낸다" in items[1].text  # enable_app이 아닌 카드는 what으로
    assert "12월 1일 12:40에 나갑니다" in items[1].detail
    assert items[2].href == "apps/watch#status" and items[2].app_id == "watch"
    assert "40개 중 32개" in items[3].text and items[3].href == "sources"
    assert CATALOG["kstartup"].title in items[3].text
    assert "bizinfo 1번" in items[4].text and "13.0시간" in items[5].text
    assert items[6].href == "apps/watch#budget" and "16,000 / 20,000" in items[6].text
    assert "10개 중 4개" in items[7].text


def test_attention_thresholds():
    assert not kinds(st(today=15_999, daily=20_000))  # 79.995%: 없음
    assert kinds(st(today=16_000, daily=20_000)) == ["budget"]  # 80%
    assert not kinds(st(gap=12.0)) and kinds(st(gap=12.1)) == ["collect"]
    assert not kinds(st(fields={"ok": 7, "needs_review": 3}))  # 30%: 없음
    assert kinds(st(fields={"ok": 6, "needs_review": 4})) == ["review"]
    assert kinds(st(shared_today=48_000, shared_daily=60_000)) == ["budget"]  # 공동 몫 80%
    assert kinds(st(runs=0)) == ["collect"]


def test_attention_is_empty_without_problems_and_without_snapshots():
    assert attention([view("watch", status=st())], [], [], now=T0) == []
    assert attention([view("watch", status=st(collect=False))], [], [], now=T0) == []
    assert attention([view("watch", status=None)], [], [], now=T0) == []  # 켠 판이 없음


def test_attention_ignores_drift_on_sources_no_app_reads_and_dedupes():
    two = [view("app-a", status=st(failed={"kstartup": 1})),
           view("app-b", status=st(failed={"kstartup": 1}))]  # fmt: skip
    items = attention(two, [], [drift("kstartup", "x"), drift("nowhere", "y")], now=T0)
    assert [i.kind for i in items] == ["drift", "collect"]  # 같은 수집 문장은 한 번


def test_enable_request_shows_alert_fields_before_and_after():
    w = view("watch", status=st(), requested=("deadline", "amount"))
    [item] = attention([w], [card("enable_app", "held", app_id="watch", version=3)], [], now=T0)
    assert item.before == "마감일" and item.after == "마감일, 지원 금액"
    same = view("watch", status=st())  # 알림 필드가 같으면 고친 곳 수를 적는다
    [item] = attention([same], [card("enable_app", "held", app_id="watch", version=3)], [], now=T0)
    assert item.before is None and item.after is None and "판 2 대비 고친 곳" in item.detail
    unknown = card("enable_app", "held", what="앱을 켠다", app_id="gone", version=1)
    [item] = attention([same], [unknown], [], now=T0)  # 내 앱 목록에 없는 앱
    assert "앱을 켠다" in item.text


def test_budget_view_and_kst():
    assert budget_view(st(today=18_400, daily=20_000))["ratio"] == 0.92
    assert budget_view(st(today=5, daily=0))["ratio"] == 0
    assert budget_view(st(today=30_000, daily=20_000))["ratio"] == 1
    view_ = budget_view(st(today=1, shared_today=30_000, shared_daily=60_000))
    assert view_["shared_ratio"] == 0.5 and budget_view(st())["shared_ratio"] is None
    assert kst(datetime(2026, 12, 1, 9, tzinfo=UTC)) == "12월 1일 18:00"
    assert kst(datetime(2026, 12, 1, 9)) == "12월 1일 18:00"  # 시간대 없으면 UTC
    assert kst("2026-12-01T09:00:00+00:00") == "12월 1일 18:00" and kst(None) == ""


def test_definition_view_reads_labels_and_where_values_come_from():
    d = definition_view(APP, CATALOG)
    assert d["sources"][0]["title"] == CATALOG["bizinfo"].title
    assert "pblancNm" in d["sources"][0]["read"]
    deadline = next(f for f in d["fields"] if f["name"] == "deadline")
    assert deadline["label"] == "마감일" and deadline["from"] == "출처 값(apply_end)"
    assert deadline["fallback"] == "글에서 뽑음" and deadline["type"] == "날짜·시각"
    assert any(f["from"] == "글에서 뽑음" for f in d["fields"])
    assert d["subjects"]["attributes"][0]["label"] == "창업일"
    rule = d["alerts"]["rules"][1]
    assert rule["fields"] == ["마감일", "지원 금액", "제출 서류"]
    assert d["alerts"]["rules"][0]["urgent"] == ["해당→비해당"]  # 코드 대신 표시 이름
    assert d["alerts"]["hold"]["mass_impact"] == APP.alerts.hold.mass_impact


def test_definition_view_names_unknown_sources_by_id():
    data = copy.deepcopy(body("watch", 1))
    data["sources"] = [{"id": "f_mine", "read": ["사업명"]}]
    from noticedelta.appspec import AppDefinition

    d = definition_view(AppDefinition.model_validate(data), {})
    assert d["sources"][0]["title"] == "f_mine"


def test_platform_sources_lists_readers_and_held_keys():
    two = [
        view("app-a", status=st(), title="(가상) 가"),
        view("app-b", status=st(), title="(가상) 나"),
    ]
    rows = platform_sources(two, CATALOG, [drift("kstartup", "biz_trgt_age")])
    ks = next(r for r in rows if r["id"] == "kstartup")
    assert [r["app_id"] for r in ks["readers"]] == ["app-a", "app-b"] and ks["kind"] == "API"
    assert ks["held"] == [{"key": "biz_trgt_age", "kind": "changed", "changed": 32,
                           "compared": 40}]  # fmt: skip
    assert next(r for r in rows if r["id"] == "bizinfo")["held"] == []
    assert platform_sources([], CATALOG, []) == []  # 내 앱이 읽지 않는 출처는 보이지 않는다


# --- 웹: 콘솔 쪽들 ---


def definition(app_id, version, **change):
    data = APP.model_dump(mode="json", by_alias=True, exclude_none=True)
    data.update(id=app_id, version=version, owner="person:x", **change)
    return AppDefinition.model_validate(data)


@pytest.fixture
def web(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from noticedelta.web.app import create_app

    engine = make_engine(f"sqlite:///{tmp_path / 'c.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as s:
        owner, token = people.create(s, at=T0)
        other, other_token = people.create(s, at=T0)
        for p in (owner, other):
            s.add(models.Profile(person_id=p.id, attributes={}))
        app_registry.register(s, definition("my-watch", 1), at=T0)
        app_registry.enable(s, "my-watch", 1, at=T0)
        app_registry.register(s, definition("my-watch", 2, title="(가상) 고친 지킴이"), at=T0)
        app_registry.add_member(s, "my-watch", owner.id, "owner", at=T0)
        s.commit()
        owner_id = owner.id
    app = create_app(
        factory,
        today=lambda: date(2026, 12, 1),
        now=lambda: T0,
        cipher=vault.Cipher(vault.Cipher.new_key()),
        preview=lambda draft, on: {"summary": {}, "diff": {}},
        snapshots=tmp_path / "snap",  # 수집 기록이 없는 서버
    )
    client = TestClient(app, follow_redirects=False)
    return SimpleNamespace(client=client, token=token, other=other_token, factory=factory,
                           owner_id=owner_id, tmp=tmp_path)  # fmt: skip


def add_held_alert(factory, app_id):
    with factory() as s:
        s.add(models.OutboxAlert(idempotency_key=f"held-{app_id}", person_id="someone",
                                 item_id="item-1", payload={}, status="held", app_id=app_id,
                                 app_version=1))  # fmt: skip
        s.commit()


def register_draft_only(factory, owner_id, app_id, **change):
    with factory() as s:
        app_registry.register(s, definition(app_id, 1, **change), at=T0)
        app_registry.add_member(s, app_id, owner_id, "owner", at=T0)
        s.commit()


def test_console_home_shows_attention_then_apps(web):
    client, token, other_token = web.client, web.token, web.other
    page = client.get(f"/p/{token}/console").text
    assert "주의할 일" in page and "내 앱" in page and "my-watch" in page
    assert page.index("주의할 일") < page.index("내 앱")
    assert 'href="/static/console.css"' in page and 'content="no-referrer"' in page
    assert brand.PLATFORM_NAME in page and f'href="/p/{token}"' in page  # 앱 화면으로 가는 길
    assert "my-watch" not in client.get(f"/p/{other_token}/console").text
    assert "아직 만든 앱이 없습니다" in client.get(f"/p/{other_token}/console").text
    assert client.get("/p/nope/console").status_code == 404


def test_console_home_with_nothing_to_do_says_so(web):
    page = web.client.get(f"/p/{web.token}/console").text
    assert "지금 확인할 일이 없습니다" in page
    assert "수집이 한 번도" not in page  # 수집 기록이 없는 서버라고 경고하지 않는다


def test_console_home_counts_a_held_alert(web):
    add_held_alert(web.factory, "my-watch")
    page = web.client.get(f"/p/{web.token}/console").text
    assert "붙잡힌 알림" in page and f'href="/p/{web.token}/apps/my-watch#status"' in page


def test_console_home_reads_snapshot_runs_when_there_are_some(web):
    (web.tmp / "snap" / "runs").mkdir(parents=True)  # 폴더는 있는데 이 기간 실행이 없다
    page = web.client.get(f"/p/{web.token}/console").text
    assert "수집 문제" in page and "한 번도 돌지 않았습니다" in page


def test_an_app_with_drafts_only_still_renders(web):
    register_draft_only(web.factory, web.owner_id, "draft-only")  # 켜지 않은 판 1
    page = web.client.get(f"/p/{web.token}/console").text
    assert "draft-only" in page and "아직 켜지 않음" in page


def test_static_css_is_served(web):
    r = web.client.get("/static/console.css")
    assert r.status_code == 200 and "#B3261E" in r.text


def test_app_detail_shows_definition_budget_and_versions(web):
    page = web.client.get(f"/p/{web.token}/apps/my-watch").text
    for anchor in ('id="status"', 'id="definition"', 'id="versions"', 'id="budget"'):
        assert anchor in page
    assert "pblancNm" in page and "마감일" in page and "출처 값(apply_end)" in page
    assert "하루 한도" in page and "/ 20,000" in page  # 다른 앱의 기본 한도
    assert "공동 몫" in page
    assert "<details>" in page  # 원본 JSON
    assert "켜 있음" in page and "초안" in page  # 판 표의 상태


def test_compare_uses_the_ledger_pattern(web):
    page = web.client.get(f"/p/{web.token}/apps/my-watch?a=1&b=2").text
    assert '<s class="before">' in page and '<strong class="after">(가상) 고친 지킴이' in page


def test_user_titles_are_escaped_in_console(web):
    register_draft_only(web.factory, web.owner_id, "xss-app", title="<script>x</script>")
    for path in ("apps", "console", "apps/xss-app"):
        page = web.client.get(f"/p/{web.token}/{path}").text
        assert "<script>x</script>" not in page and "&lt;script&gt;" in page


def test_draft_only_app_detail_shows_latest_definition(web):
    register_draft_only(web.factory, web.owner_id, "draft-only")
    page = web.client.get(f"/p/{web.token}/apps/draft-only").text
    assert "아직 켜지 않음" in page and "pblancNm" in page and 'id="budget"' in page


def add_drift(factory, source, key, *, changed=32, compared=40):
    with factory() as s:
        s.add(models.SourceDrift(source=source, key=key, kind="changed", status="held",
                                 first_run="20261130T060000", last_run="20261130T060000", runs=1,
                                 changed=changed, compared=compared, samples=[]))  # fmt: skip
        s.commit()


def request_enable(web, app_id, version):
    from noticedelta.agent import build_gateway

    gate = build_gateway(web.factory)
    with web.factory() as s:
        sid = gate.open_session(s, app_id=APP.id, agent="builder", person_id=web.owner_id,
                                now=T0).id  # fmt: skip
        s.commit()
    with web.factory() as s:
        return gate.call(s, sid, "enable_app", {"app_id": app_id, "version": version}, now=T0)[
            "action"
        ]


def test_sources_page_lists_platform_sources_read_by_my_apps(web):
    add_drift(web.factory, "kstartup", "biz_trgt_age", changed=32, compared=40)
    page = web.client.get(f"/p/{web.token}/sources").text
    assert CATALOG["bizinfo"].title in page and CATALOG["kstartup"].title in page
    assert "my-watch" in page and "pblancNm" in page
    assert "biz_trgt_age" in page and "40개 중 32개" in page
    assert "내가 등록한 출처가 없습니다" in page
    other = web.client.get(f"/p/{web.other}/sources").text  # 앱이 없으면 플랫폼 출처도 없다
    assert CATALOG["bizinfo"].title not in other


def test_approvals_moved_into_console_and_show_kst(web):
    held = request_enable(web, "my-watch", 2)
    assert held["status"] == "held"
    page = web.client.get(f"/p/{web.token}/approvals").text
    assert 'class="console' in page and "승인" in page and "거절" in page
    assert kst(held["decide_by"]) in page and "(UTC)" not in page
    home = web.client.get(f"/p/{web.token}/console").text
    assert "승인 기다림" in home and "판 2를 켜려 합니다" in home  # 2는 '를'


# --- 소개 홈과 콘솔 열기 ---


def test_intro_home_is_the_platforms_not_the_apps(web):
    page = web.client.get("/").text
    assert "앱은 설정 한 장," in page and f"나머지는 {brand.PLATFORM_NAME}가 합니다" in page
    assert f"<title>{brand.PLATFORM_NAME}" in page
    assert "문의처도 알리기" in page and "120건" in page and "80건" in page  # 판 대비표(F15)
    assert 'id="apps"' in page and brand.APP_NAME in page and 'href="/grants"' in page
    assert "앱이 고른다" in page  # 엔진은 바꿔 끼울 수 있다
    for n in ("0 / 375", "72%", "68%", "94%", "22개"):
        assert n in page
    assert "재현율 0.91" in page  # 숫자에 조건을 붙인다
    assert 'action="/console"' in page  # 데모가 아니면 링크 붙여 넣기 폼
    assert 'content="no-referrer"' in page


def test_platform_name_lives_in_one_place():
    from noticedelta.web.app import TEMPLATES

    # 새 템플릿에 이름 글자가 직접 적혀 있지 않다(바꿀 때 brand.py만 고친다)
    for path in [*(TEMPLATES / "console").glob("*.html"), TEMPLATES / "site.html",
                 TEMPLATES / "home.html"]:  # fmt: skip
        text = path.read_text(encoding="utf-8")
        assert brand.PLATFORM_NAME not in text and brand.PLATFORM_LATIN not in text, path.name


def test_intro_links_straight_to_demo_console(web):
    from fastapi.testclient import TestClient

    from noticedelta.web.app import create_app

    app = create_app(web.factory, now=lambda: T0, cipher=vault.Cipher(vault.Cipher.new_key()),
                     demo_link="/p/demo-console/console")  # fmt: skip
    page = TestClient(app).get("/").text
    assert 'href="/p/demo-console/console"' in page and 'action="/console"' not in page


def test_console_link_form_accepts_any_shape_of_my_link(web):
    token = web.token
    for link in (f"http://x/p/{token}", f"http://x/p/{token}/", f"http://x/p/{token}/alerts",
                 f"http://x/p/{token}?group=near#top", f"  {token}  ", f"/p/{token}/console"):  # fmt: skip
        r = web.client.post("/console", data={"link": link})
        assert r.status_code == 303 and r.headers["location"] == f"/p/{token}/console", link
    assert web.client.post("/console", data={"link": "http://x/p/nope"}).status_code == 400
    assert web.client.post("/console", data={"link": ""}).status_code == 400


def test_subscriber_screens_link_to_the_console_and_the_new_form_address(web):
    page = web.client.get(f"/p/{web.token}").text
    assert f'href="/p/{web.token}/console"' in page
    assert 'href="/grants"' in web.client.get("/privacy").text
