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
    assert items[2].href == "apps/watch#status" and items[2].apps == ("watch",)
    assert items[3].apps == ("watch",) and items[4].apps == ("watch",)  # 출처·수집도 앱에 붙는다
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


def test_attention_is_empty_without_problems():
    assert attention([view("watch", status=st())], [], [], now=T0) == []
    assert attention([view("watch", status=None)], [], [], now=T0) == []  # 켠 판이 없음


def test_attention_says_when_collect_records_cannot_be_read():
    # 스냅샷 폴더가 없는 서버: 조용히 넘어가지 않고 볼 수 없다고 알린다(리뷰 #87)
    [item] = attention([view("watch", status=st(collect=False))], [], [], now=T0)
    assert item.kind == "collect" and "수집 기록을 볼 수 없습니다" in item.text
    assert item.apps == ("watch",)


def test_attention_reports_daily_total_and_attachment_problems():
    full = st()
    full["budget"] |= {"all_today": 160_000, "all_daily": 200_000}  # 하루 전체의 80%
    assert [i.text for i in attention([view("watch", status=full)], [], [], now=T0)] == [
        "하루 전체 한도의 오늘 토큰이 160,000 / 200,000입니다."
    ]
    att = st()
    att["collect"]["sources"]["bizinfo"]["attachment_errors"] = 2
    assert (
        "첨부를 받지 못한 적이 2번"
        in attention([view("watch", status=att)], [], [], now=T0)[0].text
    )
    parse = st()
    parse["attachments"] = {"ok": 6, "needs_review": 3, "unsupported": 1}  # 40%
    [item] = attention([view("watch", status=parse)], [], [], now=T0)
    assert item.kind == "review" and "새 첨부 10개 중 4개" in item.text


def test_attention_ignores_drift_on_sources_no_app_reads_and_merges_shared_problems():
    two = [view("app-a", status=st(failed={"kstartup": 1})),
           view("app-b", status=st(failed={"kstartup": 1}))]  # fmt: skip
    items = attention(two, [], [drift("kstartup", "x"), drift("nowhere", "y")], now=T0)
    assert [i.kind for i in items] == ["drift", "collect"]  # 같은 출처의 문제는 한 줄에
    assert items[0].apps == ("app-a", "app-b") and items[1].apps == ("app-a", "app-b")


def test_attention_keeps_items_from_different_apps_and_requests():
    two = [view("app-a", status=st(held=1)), view("app-b", status=st(held=1))]
    mail = [card("send_inquiry", "held", what="문의 메일을 보낸다"),
            {**card("send_inquiry", "held", what="문의 메일을 보낸다"), "id": "c-2"}]  # fmt: skip
    items = attention(two, mail, [], now=T0)
    assert [i.kind for i in items] == ["approval", "approval", "held_alerts", "held_alerts"]
    assert [i.apps for i in items[2:]] == [("app-a",), ("app-b",)]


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
    from noticedelta.agent import build_gateway

    gate = build_gateway(factory)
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
        snapshots=write_runs(tmp_path / "snap"),  # 지난 7일 6시간마다 모두 정상
        gateway=gate,
    )
    client = TestClient(app, follow_redirects=False)
    return SimpleNamespace(client=client, token=token, other=other_token, factory=factory,
                           owner_id=owner_id, tmp=tmp_path, gate=gate)  # fmt: skip


def write_runs(root, sources=("bizinfo", "kstartup")):
    import json
    from datetime import timedelta

    (root / "runs").mkdir(parents=True, exist_ok=True)
    for i in range(28):
        at = (T0 - timedelta(hours=6 * i)).astimezone().replace(tzinfo=None)
        body = {"sources": {src: {"changed": 0} for src in sources}}
        (root / "runs" / f"{at:%Y%m%dT%H%M%S}.json").write_text(json.dumps(body), encoding="utf-8")
    return root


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
    assert "지금 확인할 일이 없습니다" in page and "수집 28번이 모두 제대로 돌았고" in page


def test_console_home_warns_when_the_snapshot_folder_is_missing(web):
    import shutil

    shutil.rmtree(web.tmp / "snap")  # 경로가 틀렸거나 웹만 띄운 서버
    page = web.client.get(f"/p/{web.token}/console").text
    assert "수집 기록을 볼 수 없습니다" in page and "지금 확인할 일이 없습니다" not in page
    assert page.count("수집 기록을 볼 수 없습니다") >= 2  # 수집 칸과 오른쪽 열


def test_console_home_counts_a_held_alert(web):
    add_held_alert(web.factory, "my-watch")
    page = web.client.get(f"/p/{web.token}/console").text
    assert "붙잡힌 알림" in page and f'href="/p/{web.token}/apps/my-watch#status"' in page


def test_console_home_says_when_no_collect_ran(web):
    import shutil

    shutil.rmtree(web.tmp / "snap" / "runs")  # 폴더는 있는데 수집이 아직 한 번도 돌지 않았다
    page = web.client.get(f"/p/{web.token}/console").text
    assert "수집 문제" in page and "한 번도 돌지 않았습니다" in page


def test_an_app_reading_a_held_source_is_not_shown_as_fine(web):
    add_drift(web.factory, "kstartup", "biz_trgt_age")
    page = web.client.get(f"/p/{web.token}/console").text
    assert (
        'class="pill hold">확인 1<' in page and 'class="pill ok">정상<' not in page
    )  # 앱 카드의 상태 알약
    detail = web.client.get(f"/p/{web.token}/apps/my-watch").text
    assert "출처 형식 변화" in detail  # 앱 상세의 개요에도


def test_my_file_source_drift_uses_its_name_and_shows_on_my_sources(web):
    from noticedelta import user_sources
    from noticedelta.catalog import SourceSheet

    sheet = {"kind": "source", "id": "f_mine", "title": "(가상) 내 공고 목록", "status": "private",
             "owner": f"person:{web.owner_id}", "connector": {"kind": "file_drop", "format": "csv"},
             "fetch": {"every_hours": 6, "rate_per_second": 1},
             "item": {"id": "번호", "title": "사업명"},
             "keys": {"번호": {"about": "칸 번호"}, "사업명": {"about": "칸 사업명"}},
             "terms": {"license": "올린 사람의 파일", "quote_limit": 300}}  # fmt: skip
    with web.factory() as s:
        user_sources.register(s, SourceSheet.model_validate(sheet), owner=web.owner_id, at=T0,
                              operator=CATALOG)  # fmt: skip
        data = definition("mine-app", 1).model_dump(mode="json", by_alias=True, exclude_none=True)
        data["sources"] = [{"id": "f_mine", "read": ["사업명"]}]
        app_registry.register(s, AppDefinition.model_validate(data), at=T0)
        app_registry.enable(s, "mine-app", 1, at=T0)
        app_registry.add_member(s, "mine-app", web.owner_id, "owner", at=T0)
        s.commit()
    add_drift(web.factory, "f_mine", "사업명")
    home = web.client.get(f"/p/{web.token}/console").text
    assert "(가상) 내 공고 목록의 사업명 값이" in home  # id(f_mine)가 아니라 이름
    mine = web.client.get(f"/p/{web.token}/sources").text.split("내 출처", 1)[1]
    assert "사업명" in mine and "40개 중 32개" in mine  # 내 출처에도 붙잡은 키


def test_budget_wording_follows_the_constants(web, monkeypatch):
    from fastapi.testclient import TestClient

    from noticedelta import budgets
    from noticedelta.web import console
    from noticedelta.web.app import create_app

    monkeypatch.setattr(budgets, "OTHERS_SHARE", 0.4)
    monkeypatch.setattr(console, "BUDGET_WARN", 0.0)  # 0 토큰도 경고 색
    app = create_app(web.factory, now=lambda: T0, cipher=vault.Cipher(vault.Cipher.new_key()),
                     snapshots=web.tmp / "snap")  # fmt: skip
    c = TestClient(app)
    assert "하루 전체 한도의 40%" in c.get(f"/p/{web.token}/apps/my-watch").text
    assert 'class="warn-num"' in c.get(f"/p/{web.token}/console").text


def test_approvals_reads_the_inbox_once(web):
    calls = []
    real = web.gate.inbox
    web.gate.inbox = lambda *a, **k: calls.append(1) or real(*a, **k)
    web.client.get(f"/p/{web.token}/approvals")
    assert len(calls) == 1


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


def test_font_stylesheet_is_pinned_to_a_commit(web):
    page = web.client.get("/").text
    assert "SUIT@55118d981336d8fce005eb62888c12c0568ef7b0/" in page and "SUIT@2/" not in page


# --- 다시 꾸미기 (docs/superpowers/specs/2026-12-01-console-look-design.md) ---


def text(page):
    """태그를 뗀 글(읽는 사람이 보는 그대로)."""
    import re

    return re.sub(r"<[^>]+>", "", page)


def fail_run(root, at, source):
    import json

    path = root / "runs" / f"{at.astimezone().replace(tzinfo=None):%Y%m%dT%H%M%S}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["sources"][source]["error"] = "timeout"
    path.write_text(json.dumps(data), encoding="utf-8")


def add_sent_alerts(factory, app_id, *, hours_ago, aware=False, key="s"):
    from datetime import timedelta

    with factory() as s:
        for i, h in enumerate(hours_ago):
            at = T0 - timedelta(hours=h)
            s.add(models.OutboxAlert(idempotency_key=f"{key}-{app_id}-{i}", person_id="someone",
                                     item_id=f"item-{key}-{i}", payload={}, status="sent",
                                     app_id=app_id, app_version=1,
                                     sent_at=at if aware else at.replace(tzinfo=None)))  # fmt: skip
        s.commit()


def test_runs_in_keeps_status_numbers(tmp_path):
    from datetime import timedelta

    from noticedelta import app_status

    root = write_runs(tmp_path / "snap")
    got = app_status.runs_in(root, T0 - timedelta(days=7), T0)
    assert len(got) == 28 and got[0][0] < got[-1][0]


def test_run_grid_counts_ok_and_failed_runs(tmp_path):
    from datetime import timedelta

    from noticedelta.web import console

    root = write_runs(tmp_path / "snap")
    fail_run(root, T0 - timedelta(hours=6 * 9), "bizinfo")  # 그 실행의 bizinfo에 error
    g = console.run_grid(root, ["bizinfo", "kstartup"], since=T0 - timedelta(days=7), now=T0)
    assert g.total == 28 and g.ok == 27
    assert g.rows["bizinfo"].count("fail") == 1 and set(g.rows["kstartup"]) == {"ok"}
    assert g.last is not None and len(g.rows["bizinfo"]) == len(g.times) == 28


def test_run_grid_marks_missing_and_unreadable_runs(tmp_path):
    from datetime import timedelta

    from noticedelta.web import console

    root = write_runs(tmp_path / "snap", sources=("bizinfo",))  # kstartup이 빠진 실행
    (root / "runs" / "20261130T230000.json").write_text("{깨짐", encoding="utf-8")
    g = console.run_grid(root, ["bizinfo", "kstartup"], since=T0 - timedelta(days=7), now=T0)
    assert set(g.rows["kstartup"]) == {"none"} and g.total == 29
    # 받을 때가 아니어서 빠진 출처는 실패가 아니다. 안 읽히는 실행은 빠짐(회색)이다.
    assert g.ok == 28 and g.failed == 0
    assert g.overall().count("none") == 1 and "fail" not in g.overall()


def test_run_grid_without_root_is_none():
    from noticedelta.web import console

    assert console.run_grid(None, ["bizinfo"], since=T0, now=T0) is None


def test_alerts_by_day_sums_match_status(web):
    from noticedelta.web import console

    add_sent_alerts(
        web.factory, "my-watch", hours_ago=[1, 30, 30, 100, 167, 200]
    )  # 200시간 전은 기간 밖
    with web.factory() as s:
        days = console.alerts_by_day(s, ["my-watch"], now=T0)
    assert (
        days.per_app["my-watch"] == [1, 0, 1, 0, 0, 2, 1] and days.total == days.per_app["my-watch"]
    )
    assert sum(days.total) == 5  # 상태 보고(sent_at >= now-7일)의 수와 같다


def test_alerts_by_day_reads_aware_and_naive_times(web):
    from noticedelta.web import console

    add_sent_alerts(web.factory, "my-watch", hours_ago=[2], aware=True)
    add_sent_alerts(web.factory, "my-watch", hours_ago=[3], aware=False, key="n")
    with web.factory() as s:
        assert sum(console.alerts_by_day(s, ["my-watch"], now=T0).total) == 2


def test_severity_counts_and_next_deadline():
    from datetime import timedelta

    from noticedelta.web import console

    items = [
        console.Item("approval", "a"),
        console.Item("drift", "b"),
        console.Item("collect", "c"),
    ]
    assert console.severity_counts(items) == {"hold": 1, "block": 2, "info": 0}
    first = (T0 + timedelta(hours=14, minutes=40)).isoformat()
    cards = [
        {"id": "x", "what": "앱 켜기", "status": "held", "decide_by": first},
        {"id": "y", "what": "늦음", "status": "held", "decide_by": (T0 + timedelta(hours=20)).isoformat()},
        {"id": "z", "what": "승인됨", "status": "approved", "decide_by": None},
    ]  # fmt: skip
    assert console.next_deadline(cards, now=T0) == {
        "id": "x",
        "what": "앱 켜기",
        "at": first,
        "hours": 14,
    }
    assert console.next_deadline([], now=T0) is None


def test_badge_is_stable_and_from_the_palette():
    from noticedelta.web import console

    assert console.badge("deadline-watch") == console.badge("deadline-watch")
    assert console.badge("deadline-watch") in console.BADGE_COLORS
    assert console.badge("deadline-watch") != console.badge(
        "busan-watch"
    )  # 데모 두 앱은 색이 다르다


@pytest.mark.parametrize("path", ["console", "apps", "apps/my-watch", "sources", "approvals"])
def test_every_console_page_has_the_navy_frame(web, path):
    page = web.client.get(f"/p/{web.token}/{path}").text
    assert 'class="band"' in page and 'class="sheet"' in page
    assert page.count('<svg class="ic"') >= 5  # 메뉴 아이콘 다섯
    assert 'aria-current="page"' in page


def test_items_carry_a_colored_edge_and_kind(web):
    add_held_alert(web.factory, "my-watch")
    page = web.client.get(f"/p/{web.token}/console").text
    assert 'class="item hold"' in page and 'class="kind hold">붙잡힌 알림' in page


def test_console_home_tiles_show_real_numbers(web):
    from datetime import timedelta

    add_held_alert(web.factory, "my-watch")
    add_drift(web.factory, "kstartup", "biz_trgt_age")
    fail_run(web.tmp / "snap", T0 - timedelta(hours=6 * 9), "bizinfo")
    add_sent_alerts(web.factory, "my-watch", hours_ago=[1, 30])
    page = web.client.get(f"/p/{web.token}/console").text
    assert "확인 1, 막힘 2" in page  # 붙잡힌 알림, 형식 변화와 수집 문제
    assert (
        "27 / 28번 정상" in text(page) and page.count("cell fail") >= 2
    )  # 수집 칸과 오른쪽 열 bizinfo 줄
    assert 'aria-label="지난 7일 알림 2개"' in page
    assert "마지막 수집" in page and "새 앱 만들기" in page


def test_console_home_rail_shows_the_next_deadline(web):
    request_enable(web, "my-watch", 2)
    page = web.client.get(f"/p/{web.token}/console").text
    assert "시간 남음" in page and "초안 1개가 승인을 기다립니다" in page


def test_console_home_without_enabled_apps(web):
    page = web.client.get(f"/p/{web.other}/console").text  # 앱이 없는 사람
    assert page.count('class="tile') == 4 and "아직 만든 앱이 없습니다" in page


def test_apps_page_uses_cards_with_badges(web):
    from noticedelta.web import console

    page = web.client.get(f"/p/{web.token}/apps").text
    assert f'style="background: {console.badge("my-watch")}"' in page and "판 1 켜 있음" in page
    assert "새 앱 만들기" in page and page.count('class="tile') == 4


def test_app_detail_band_has_its_tiles(web):
    from datetime import timedelta

    fail_run(web.tmp / "snap", T0 - timedelta(hours=6 * 3), "bizinfo")
    page = web.client.get(f"/p/{web.token}/apps/my-watch").text
    assert page.count('class="tile') == 4 and "cell fail" in page
    assert '<header class="band">' in page and 'class="title-row"' in page
    for anchor in ('id="status"', 'id="definition"', 'id="versions"', 'id="budget"'):
        assert anchor in page


def test_sources_rows_have_their_collect_strip(web):
    page = web.client.get(f"/p/{web.token}/sources").text
    assert page.count('class="strip"') >= 3 and "28 / 28번 정상" in text(
        page
    )  # 칸 하나와 출처 줄 둘
    assert page.count('class="tile') == 4


def test_approvals_band_shows_count_and_time_left(web):
    request_enable(web, "my-watch", 2)
    page = web.client.get(f"/p/{web.token}/approvals").text
    assert "기다리는 결정" in page and "시간 남음" in page and "승인" in page
    assert page.count('class="tile') == 2


def test_user_titles_are_escaped_in_new_cards(web):
    register_draft_only(web.factory, web.owner_id, "xss-app", title="<script>x</script>")
    for path in ("apps", "console", "apps/xss-app", "sources"):
        page = web.client.get(f"/p/{web.token}/{path}").text
        assert "<script>x</script>" not in page


def test_intro_home_shows_the_console_and_marks_examples(web):
    page = web.client.get("/").text
    assert 'src="/static/console-shot.png"' in page and 'alt="데모 콘솔 화면"' in page
    assert page.count("(예시)") >= 3  # 지어낸 공고·알림·구독자 정보
    assert web.client.get("/static/console-shot.png").status_code == 200


def test_alerts_by_day_keeps_an_app_called_all_apart(web):
    from noticedelta.web import console

    add_sent_alerts(web.factory, "all", hours_ago=[1])
    add_sent_alerts(web.factory, "my-watch", hours_ago=[2, 3], key="m")
    with web.factory() as s:
        days = console.alerts_by_day(s, ["all", "my-watch"], now=T0)
    assert sum(days.per_app["all"]) == 1 and sum(days.total) == 3


def test_alerts_by_day_bounds_the_query(web):
    from sqlalchemy import event

    from noticedelta.web import console

    seen = []
    with web.factory() as s:
        engine = s.get_bind()
        hook = lambda *a: seen.append(a[2])  # noqa: E731 (statement)
        event.listen(engine, "before_cursor_execute", hook)
        try:
            console.alerts_by_day(s, ["my-watch"], now=T0)
        finally:
            event.remove(engine, "before_cursor_execute", hook)
    assert any("sent_at >=" in q for q in seen)  # 지금까지 보낸 알림을 다 읽지 않는다


def test_next_deadline_mixes_aware_and_naive_times():
    from datetime import timedelta

    from noticedelta.web import console

    cards = [
        {"id": "a", "what": "가", "status": "held", "decide_by": (T0 + timedelta(hours=5)).isoformat()},
        {"id": "b", "what": "나", "status": "held",
         "decide_by": (T0 + timedelta(hours=3)).replace(tzinfo=None).isoformat()},
    ]  # fmt: skip
    assert console.next_deadline(cards, now=T0)["id"] == "b"


def test_skipped_sources_do_not_paint_the_collect_tile_red(web):
    import json

    for path in (web.tmp / "snap" / "runs").glob("*.json"):  # kstartup은 하루 한 번만 받는다
        data = json.loads(path.read_text(encoding="utf-8"))
        if not path.stem.endswith("T090000"):
            data["sources"].pop("kstartup")
        path.write_text(json.dumps(data), encoding="utf-8")
    page = web.client.get(f"/p/{web.token}/console").text
    assert "28 / 28번 정상" in text(page) and "cell fail" not in page


def test_platform_name_is_not_hard_coded_in_python():
    """사용자에게 보이는 글(문자열 상수)에 플랫폼 이름을 직접 적지 않는다. 주석·독스트링은 괜찮다."""
    import ast
    from pathlib import Path

    root = Path(brand.__file__).resolve().parents[1]
    names = (brand.PLATFORM_NAME, brand.PLATFORM_LATIN.lower())
    found = []
    for path in root.rglob("*.py"):
        if path.name == "brand.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
                and n.body and isinstance(n.body[0], ast.Expr)}  # fmt: skip
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str | bytes)
                and id(node) not in docs
            ):
                text = node.value.decode("latin-1") if isinstance(node.value, bytes) else node.value
                if any(n in text.lower() if n.isascii() else n in text for n in names):
                    found.append(f"{path.relative_to(root)}:{node.lineno}")
    assert found == []
