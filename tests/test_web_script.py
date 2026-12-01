"""scripts/web.py: 운영 모드에서도 웹이 수집 기록 폴더를 본다(배포 준비, 2026-12-01)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_script():
    spec = importlib.util.spec_from_file_location("web_script", ROOT / "scripts" / "web.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_main(monkeypatch, tmp_path, argv):
    pytest.importorskip("fastapi")
    web = load_script()
    seen = {}
    monkeypatch.setattr(sys, "argv", ["web.py", *argv])
    monkeypatch.setattr(web, "load_env", lambda: None)
    # 운영 DB(data/dev.db)는 열지 않는다
    monkeypatch.setattr(web, "open_db", lambda url=None: web_open(tmp_path, url))
    monkeypatch.setattr(web, "create_app", lambda factory, **kw: seen.update(kw) or object())
    monkeypatch.setattr(web.uvicorn, "run", lambda *a, **kw: None)
    web.main()
    return seen


def web_open(tmp_path, url):
    from noticedelta.config import open_db

    return open_db(f"sqlite:///{tmp_path / 'w.db'}")


def test_production_web_reads_the_collector_snapshots(monkeypatch, tmp_path):
    snaps = tmp_path / "snaps"
    (snaps / "runs").mkdir(parents=True)
    monkeypatch.setenv("NOTICEDELTA_SNAPSHOTS", str(snaps))
    seen = run_main(monkeypatch, tmp_path, [])
    assert seen["snapshots"] == snaps and seen["demo_link"] is None
