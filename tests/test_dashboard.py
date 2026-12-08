"""대시보드 블록 데이터 (docs/superpowers/specs/2026-12-03-home-dashboard-design.md)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from noticedelta.appspec import AppDefinition
from noticedelta.db import make_engine, models
from noticedelta.grants import APP

NOW = datetime(2026, 12, 3, 3, tzinfo=UTC)  # 한국 시각 12시


def dash_app(app_id="dash-board", dashboard=None, sources=("kstartup",)):
    data = APP.model_dump(mode="json", by_alias=True, exclude_none=True)
    data.update(
        id=app_id, version=1, title="(가상) 대시보드", owner="person:x", sensitivity="public"
    )
    data["subjects"] = {"model": "watchlist"}
    data["sources"] = [{"id": s, "read": ["biz_pbanc_nm"]} for s in sources]
    data["engine"]["fields"] = {
        "deadline": {"type": "datetime", "from": "extract", "guide": "마감"},
        "amount": {"type": "amount", "from": "extract", "guide": "금액"},
    }
    data["alerts"] = {"rules": [{"on": "field_changed", "fields": ["deadline"]}], "channels": ["inbox"],
                      "hold": {"mass_impact": 20, "min_confidence": 0.7}}  # fmt: skip
    data["labels"] = {"fields": {"deadline": "마감일", "amount": "금액"}}
    data["dashboard"] = dashboard or {"blocks": [{"type": "sources"}]}
    return AppDefinition.model_validate(data)


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'd.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as s:
        for sid in ("kstartup", "other"):
            s.add(models.Source(id=sid, name=sid))
        s.flush()

        def item(key, source, status="open", versions=1):
            s.add(models.Item(id=key, title=f"공고 {key}", title_key=key, org="기관",
                              current_version_no=versions))  # fmt: skip
            s.flush()
            s.add(models.Notice(id=f"n{key}", source_id=source, external_id=key, title=f"공고 {key}",
                                item_id=key, url=f"https://example.org/{key}", status=status))  # fmt: skip
            s.flush()
            for no in range(1, versions + 1):
                s.add(models.NoticeVersion(id=f"nv{key}{no}", notice_id=f"n{key}", version_no=no,
                                           kind="original", content_hash=f"{key}{no}"))  # fmt: skip
                s.flush()
                s.add(models.ItemVersion(id=f"{key}v{no}", item_id=key, version_no=no,
                                         notice_version_id=f"nv{key}{no}", content_hash=f"{key}{no}"))  # fmt: skip
            s.flush()

        def value(key, no, name, v, app_id="dash-board"):
            s.add(models.FieldValueRow(item_id=key, item_version_id=f"{key}v{no}", name=name, value=v,
                                       value_type="datetime" if name == "deadline" else "amount",
                                       app_id=app_id, app_version=1))  # fmt: skip

        item("A", "kstartup", versions=2)  # 바뀐 항목: 마감 12/10 → 12/17, 금액 그대로
        value("A", 1, "deadline", "2026-12-10 18:00")
        value("A", 2, "deadline", "2026-12-17 18:00")
        value("A", 1, "amount", 5000000)
        value("A", 2, "amount", 5000000)
        s.add(models.ChangeEvent(item_id="A", from_version_id="Av1", to_version_id="Av2",
                                 changed_lineages={"p3": "modified", "p7": "modified"},
                                 created_at=NOW - timedelta(days=2)))  # fmt: skip
        item("B", "kstartup")  # 마감이 기간 밖(40일 뒤)
        value("B", 1, "deadline", "2027-01-12 18:00")
        item("C", "kstartup")  # 마감이 내일, 다른 앱의 값도 있다
        value("C", 1, "deadline", "2026-12-04 10:00")
        value("C", 1, "deadline", "2026-12-05 10:00", app_id="someone-else")
        item("OLD", "kstartup", status="closed")  # 닫힌 항목
        value("OLD", 1, "deadline", "2026-12-06 10:00")
        item("X", "other", versions=2)  # 이 앱이 읽지 않는 출처
        value("X", 1, "deadline", "2026-12-05 10:00")
        s.add(models.ChangeEvent(item_id="X", from_version_id="Xv1", to_version_id="Xv2",
                                 changed_lineages={"p1": "modified"}, created_at=NOW - timedelta(days=1)))  # fmt: skip
        item("Z", "kstartup", versions=2)  # 오래전에 바뀐 항목(기간 밖)
        s.add(models.ChangeEvent(item_id="Z", from_version_id="Zv1", to_version_id="Zv2",
                                 changed_lineages={}, created_at=NOW - timedelta(days=9)))  # fmt: skip
        for pid in ("p1", "p2", "p3"):
            s.add(models.Person(id=pid, created_at=NOW))
        s.flush()
        for i, (app_id, person) in enumerate(
            (("dash-board", "p1"), ("dash-board", "p2"), ("other-app", "p3"))
        ):
            s.add(models.OutboxAlert(idempotency_key=f"k{i}", person_id=person, item_id="A",
                                     status="sent", payload={"message": "개인 알림 내용"},
                                     app_id=app_id, app_version=1, sent_at=NOW - timedelta(hours=5)))  # fmt: skip
            s.add(models.SubscriptionRow(person_id=person, item_id="ABC"[i], app_id=app_id,
                                         app_version=1, fields=["deadline"]))  # fmt: skip
        s.commit()
    return factory


def build(factory, blocks, **kw):
    from noticedelta.web.dashboard import build as run

    app = dash_app(dashboard={"blocks": blocks}, **kw)
    with factory() as s:
        return run(s, app, now=NOW, root=None)


def test_metrics_count_only_this_app(db):
    out = build(
        db,
        [
            {"type": "metric", "what": w}
            for w in ("open_items", "changed_7d", "alerts_7d", "watchers")
        ],
    )
    values = [b["data"]["value"] for b in out["blocks"]]
    # 열린 항목 A·B·C·Z(닫힌 OLD, 다른 출처 X는 뺀다), 7일 안에 바뀐 것은 A뿐, 알림 2, 지켜보는 사람 2
    assert values == [4, 1, 2, 2]
    assert [b["type"] for b in out["blocks"]] == ["metric"] * 4


def test_deadlines_are_in_range_sorted_and_scoped(db):
    out = build(db, [{"type": "deadlines", "field": "deadline", "days": 14}])
    rows = out["blocks"][0]["data"]["rows"]
    assert [r["item_id"] for r in rows] == [
        "C",
        "A",
    ]  # 이른 순. B는 기간 밖, OLD는 닫힘, X는 다른 출처
    assert rows[0]["value"].startswith("2026-12-04")  # 다른 앱의 값(12/05)이 아니다
    assert rows[0]["days_left"] == 1 and rows[0]["url"] == "https://example.org/C"


def test_changes_show_before_and_after(db):
    out = build(db, [{"type": "changes", "days": 7, "fields": ["deadline", "amount"]}])
    rows = out["blocks"][0]["data"]["rows"]
    assert [r["item_id"] for r in rows] == ["A"]  # X는 다른 출처, Z는 기간 밖
    a = rows[0]
    assert a["paragraphs"] == 2
    assert a["fields"] == [{"name": "deadline", "label": "마감일",
                            "before": "2026-12-10 18:00", "after": "2026-12-17 18:00"}]  # 금액은 그대로라 뺀다  # fmt: skip


def test_items_table_has_chosen_columns(db):
    out = build(db, [{"type": "items", "fields": ["deadline", "amount"], "limit": 2}])
    data = out["blocks"][0]["data"]
    assert data["columns"] == [
        {"name": "deadline", "label": "마감일"},
        {"name": "amount", "label": "금액"},
    ]
    assert len(data["rows"]) == 2
    a = next(
        r
        for r in build(db, [{"type": "items", "fields": ["deadline", "amount"], "limit": 50}])[
            "blocks"
        ][0]["data"]["rows"]
        if r["item_id"] == "A"
    )
    assert a["values"] == ["2026-12-17 18:00", "5000000"]  # 지금 판의 값


def test_alerts_trend_is_counts_only(db):
    out = build(db, [{"type": "alerts_trend"}, {"type": "search"}, {"type": "sources"}])
    trend, search, sources = (b["data"] for b in out["blocks"])
    assert trend["days"][-1] == 2 and len(trend["days"]) == 7 and sum(trend["days"]) == 2
    assert "개인 알림 내용" not in str(out)  # 사람 단위 내용은 나가지 않는다
    assert search == {}
    assert sources == {"available": False}  # 수집 기록 폴더가 없다


def test_titles_widths_and_header(db):
    out = build(
        db, [{"type": "metric", "what": "open_items", "width": "half", "title": "열린 공고"}]
    )
    b = out["blocks"][0]
    assert (b["title"], b["width"]) == ("열린 공고", "half")
    assert out["app"] == {"id": "dash-board", "title": "(가상) 대시보드", "version": 1}
    assert out["generated_at"] == NOW.isoformat()
    default = build(db, [{"type": "metric", "what": "open_items"}])["blocks"][0]
    assert default["title"]  # 제목이 없으면 블록 종류에 맞는 기본 제목


def test_app_without_dashboard_gives_no_blocks(db):
    from noticedelta.web.dashboard import build as run

    app = dash_app()
    plain = AppDefinition.model_validate(
        app.model_dump(mode="json", by_alias=True) | {"dashboard": None}
    )
    with db() as s:
        out = run(s, plain, now=NOW, root=None)
    assert out["blocks"] == [] and out["dashboard"] is None


def test_values_follow_the_viewed_app_version(db):
    # 2판으로 다시 계산한 값이 있어도, 1판을 보면 1판의 값을 쓴다(repo.for_version과 같은 규칙)
    with db() as s:
        s.add(models.FieldValueRow(item_id="C", item_version_id="Cv1", name="deadline",
                                   value="2026-12-09 10:00", value_type="datetime",
                                   app_id="dash-board", app_version=2))  # fmt: skip
        s.commit()
    rows = build(db, [{"type": "deadlines", "field": "deadline"}])["blocks"][0]["data"]["rows"]
    assert next(r for r in rows if r["item_id"] == "C")["value"].startswith("2026-12-04")


def test_change_rows_are_capped(db, monkeypatch):
    from noticedelta.web import dashboard

    monkeypatch.setattr(dashboard, "MAX_ROWS", 0)
    out = build(db, [{"type": "changes", "days": 7}])
    assert out["blocks"][0]["data"]["rows"] == []


def _statements(factory):
    import sqlalchemy as sa

    seen: list[str] = []
    engine = factory.kw["bind"]
    sa.event.listen(engine, "before_cursor_execute", lambda *a: seen.append(a[2].lower()))
    return seen


def test_changed_metric_reads_item_ids_not_event_rows(db):
    # 7일 숫자 하나에 바뀜 기록 전체(변경 내용 JSON 포함)를 읽어 오지 않는다
    seen = _statements(db)
    out = build(db, [{"type": "metric", "what": "changed_7d"}])
    assert out["blocks"][0]["data"]["value"] == 1
    reads = [q for q in seen if "change_event" in q]
    assert reads and not any("changed_lineages" in q for q in reads)


def test_changed_metric_boundary_is_exact(db):
    with db() as s:  # 7일 하고 1시간 전: 넉넉한 아래 경계 안이지만 기간 밖
        s.add(models.ChangeEvent(item_id="B", from_version_id=None, to_version_id="Bv1",
                                 changed_lineages={}, created_at=NOW - timedelta(days=7, hours=1)))  # fmt: skip
        s.commit()
    out = build(db, [{"type": "metric", "what": "changed_7d"}])
    assert out["blocks"][0]["data"]["value"] == 1


def test_change_rows_query_is_limited(db):
    seen = _statements(db)
    build(db, [{"type": "changes", "days": 7}])
    reads = [q for q in seen if "from change_event" in q]
    assert reads and all(" limit " in q for q in reads)


def test_paragraphs_count_changed_lists_in_recorded_shape(db):
    # 실제 수집(history.record_change)이 남기는 모양: 목록마다 문단 id
    with db() as s:
        ev = s.query(models.ChangeEvent).filter_by(item_id="A").one()
        ev.changed_lineages = {"added": ["p9"], "removed": [], "modified": ["p3", "p7"],
                               "unknown": [], "unchanged": ["p1", "p2", "p4"]}  # fmt: skip
        s.commit()
    rows = build(db, [{"type": "changes", "days": 7}])["blocks"][0]["data"]["rows"]
    assert rows[0]["paragraphs"] == 3  # 더한 1 + 고친 2, 그대로인 문단은 세지 않는다


def test_limit_keeps_every_in_range_row(db, monkeypatch):
    from noticedelta.web import dashboard

    with db() as s:  # 기간 안 1개를 더하고(B), 경계 밖이지만 넉넉한 아래 경계 안인 줄(C)
        s.add(models.ChangeEvent(item_id="B", from_version_id=None, to_version_id="Bv1",
                                 changed_lineages={}, created_at=NOW - timedelta(days=3)))  # fmt: skip
        s.add(models.ChangeEvent(item_id="C", from_version_id=None, to_version_id="Cv1",
                                 changed_lineages={}, created_at=NOW - timedelta(days=7, hours=1)))  # fmt: skip
        s.commit()
    monkeypatch.setattr(dashboard, "MAX_ROWS", 2)
    rows = build(db, [{"type": "changes", "days": 7}])["blocks"][0]["data"]["rows"]
    assert [r["item_id"] for r in rows] == ["A", "B"]
