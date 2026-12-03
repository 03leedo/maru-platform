"""프론트 데모 자료(web/public/demo/dashboard.json)가 API와 같은 모양인지."""

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
ROOT = Path(__file__).resolve().parents[1]


def _export():
    spec = importlib.util.spec_from_file_location(
        "export_dashboard_demo", ROOT / "scripts" / "export_dashboard_demo.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.export


def _shape(body: dict) -> list:
    return [(b["type"], b["width"], sorted(b["data"])) for b in body["blocks"]]


def test_demo_export_follows_the_demo_dashboard():
    from noticedelta.web.demo import WATCH_DASHBOARD

    body = _export()(datetime(2026, 12, 3, 3, tzinfo=UTC))
    assert body["demo"] is True and body["preview"] is False and body["app"]["version"] == 2
    assert [b["type"] for b in body["blocks"]] == [b["type"] for b in WATCH_DASHBOARD["blocks"]]
    deadlines = next(b for b in body["blocks"] if b["type"] == "deadlines")["data"]["rows"]
    assert [r["item_id"] for r in deadlines] == ["demo-k2", "demo-k1"]  # k3은 40일 뒤라 30일 밖
    changes = next(b for b in body["blocks"] if b["type"] == "changes")["data"]["rows"]
    assert changes[0]["fields"][0]["name"] == "deadline"
    json.dumps(body)  # 그대로 파일에 쓸 수 있다


def test_committed_demo_file_has_the_same_shape():
    committed = json.loads(
        (ROOT / "web" / "public" / "demo" / "dashboard.json").read_text(encoding="utf-8")
    )
    fresh = _export()(datetime(2026, 12, 3, 3, tzinfo=UTC))
    assert _shape(committed) == _shape(fresh)
