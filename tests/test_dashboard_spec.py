"""앱 정의의 대시보드 칸 (docs/superpowers/specs/2026-12-03-home-dashboard-design.md)."""

from noticedelta.appspec import AppDefinition, check_app
from noticedelta.grants import APP


def _app(dashboard=None, model="watchlist") -> dict:
    data = APP.model_dump(mode="json", by_alias=True, exclude_none=True)
    data.update(
        id="dash-app", version=1, owner="person:p1", sensitivity="public", title="대시보드 시험"
    )
    data["subjects"] = {"model": model} if model != "rules" else data["subjects"]
    data["sources"] = [{"id": "kstartup", "read": ["biz_pbanc_nm"]}]
    data["engine"]["fields"] = {
        "deadline": {"type": "datetime", "from": "extract", "guide": "마감 일시"},
        "amount": {"type": "amount", "from": "extract", "guide": "지원 금액"},
    }
    data["alerts"] = {"rules": [{"on": "field_changed", "fields": ["deadline"]}],
                      "channels": ["inbox"], "hold": {"mass_impact": 20, "min_confidence": 0.7}}  # fmt: skip
    data["labels"] = {"fields": {"deadline": "마감일", "amount": "금액"}}
    if dashboard is not None:
        data["dashboard"] = dashboard
    return data


def _where(problems: list) -> list[str]:
    return [p.path for p in problems]


ALL_BLOCKS = {
    "title": "이번 주 볼 것",
    "blocks": [
        {"type": "metric", "what": "changed_7d", "width": "half"},
        {"type": "metric", "what": "watchers", "width": "half"},
        {"type": "deadlines", "field": "deadline", "days": 14},
        {"type": "changes", "days": 7, "fields": ["amount", "deadline"]},
        {"type": "items", "fields": ["deadline", "amount"], "limit": 10},
        {"type": "alerts_trend", "title": "알림 추이"},
        {"type": "sources"},
        {"type": "search"},
    ],
}


def test_every_block_kind_passes():
    app, problems = check_app(_app(ALL_BLOCKS))
    assert problems == [] and app is not None
    assert app.dashboard is not None and len(app.dashboard.blocks) == 8
    assert app.dashboard.blocks[2].days == 14 and app.dashboard.blocks[0].width == "half"


def test_defaults_fill_in():
    app, _ = check_app(
        _app(
            {
                "blocks": [
                    {"type": "deadlines", "field": "deadline"},
                    {"type": "items", "fields": ["amount"]},
                ]
            }
        )
    )
    assert app.dashboard.blocks[0].days == 14 and app.dashboard.blocks[0].width == "full"
    assert app.dashboard.blocks[1].limit == 10


def test_unknown_key_and_kind_are_refused():
    _, p = check_app(
        _app({"blocks": [{"type": "metric", "what": "open_items", "sql": "select 1"}]})
    )
    assert any("sql" in w for w in _where(p))
    _, p = check_app(_app({"blocks": [{"type": "chart"}]}))
    assert p and any(w.startswith("dashboard") for w in _where(p))


def test_block_count_limits():
    _, p = check_app(_app({"blocks": []}))
    assert p
    _, p = check_app(_app({"blocks": [{"type": "sources"}] * 13}))
    assert p


def test_fields_must_exist():
    _, p = check_app(_app({"blocks": [{"type": "items", "fields": ["deadline", "nope"]}]}))
    assert "dashboard.blocks.0.fields" in _where(p)
    assert any("nope" in x.message for x in p)
    _, p = check_app(_app({"blocks": [{"type": "changes", "fields": ["ghost"]}]}))
    assert "dashboard.blocks.0.fields" in _where(p)


def test_deadlines_needs_a_datetime_field():
    _, p = check_app(_app({"blocks": [{"type": "deadlines", "field": "amount"}]}))
    assert "dashboard.blocks.0.field" in _where(p)
    _, p = check_app(_app({"blocks": [{"type": "deadlines", "field": "ghost"}]}))
    assert "dashboard.blocks.0.field" in _where(p)


def test_watchers_metric_only_for_watchlist_apps():
    _, p = check_app(_app({"blocks": [{"type": "metric", "what": "watchers"}]}, model="everyone"))
    assert "dashboard.blocks.0.what" in _where(p)
    _, p = check_app(_app({"blocks": [{"type": "metric", "what": "open_items"}]}, model="everyone"))
    assert p == []


def test_range_limits():
    _, p = check_app(_app({"blocks": [{"type": "deadlines", "field": "deadline", "days": 91}]}))
    assert p
    _, p = check_app(_app({"blocks": [{"type": "items", "fields": ["amount"], "limit": 51}]}))
    assert p
    _, p = check_app(_app({"blocks": [{"type": "items", "fields": []}]}))
    assert p


def test_no_dashboard_keeps_the_content_hash():
    plain = AppDefinition.model_validate(_app())
    assert plain.dashboard is None
    body = plain.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    assert "dashboard" not in body
    with_dash = AppDefinition.model_validate(_app({"blocks": [{"type": "sources"}]}))
    assert with_dash.content_hash() != plain.content_hash()


def test_schema_shows_block_kinds():
    text = str(AppDefinition.model_json_schema())
    for kind in ("metric", "deadlines", "changes", "items", "alerts_trend", "sources", "search"):
        assert kind in text
