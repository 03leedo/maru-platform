"""배포 직후 확인(scripts/smoke.py). 실제 네트워크 대신 가짜 응답으로 판정만 본다."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "smoke", Path(__file__).resolve().parents[1] / "scripts" / "smoke.py"
)
smoke = importlib.util.module_from_spec(spec)
sys.modules["smoke"] = smoke  # dataclass가 모듈을 찾는다
spec.loader.exec_module(smoke)

API, FRONT = "https://api.example", "https://front.example"


def fake(table):
    def get(url, headers=None, method="GET"):
        return table.get((method, url), (404, {}, ""))

    return get


def good():
    return {
        ("GET", API + "/"): (302, {"location": FRONT + "/"}, ""),
        ("GET", API + "/privacy"): (200, {}, "개인정보"),
        ("GET", API + "/api/apps/x/dashboard"): (401, {"www-authenticate": "Bearer"}, ""),
        ("OPTIONS", API + "/api/apps/x/dashboard"): (
            200,
            {"access-control-allow-origin": FRONT},
            "",
        ),
        ("GET", FRONT + "/"): (200, {}, "마루"),
        ("GET", FRONT + "/dashboard"): (200, {}, "<html>"),
        ("GET", FRONT + "/demo/dashboard.json"): (200, {}, '{"blocks": []}'),
    }


def test_all_checks_pass_on_a_good_deploy():
    results = smoke.run(API, FRONT, get=fake(good()))
    assert results and all(r.ok for r in results), [r for r in results if not r.ok]


def test_missing_cors_and_open_api_fail():
    table = good()
    table[("OPTIONS", API + "/api/apps/x/dashboard")] = (200, {}, "")
    table[("GET", API + "/api/apps/x/dashboard")] = (200, {}, "{}")
    failed = {r.name for r in smoke.run(API, FRONT, get=fake(table)) if not r.ok}
    assert failed == {"api_cors", "api_needs_token"}


def test_home_must_point_to_front_when_split():
    table = good()
    table[("GET", API + "/")] = (200, {}, "<html>")
    failed = {r.name for r in smoke.run(API, FRONT, get=fake(table)) if not r.ok}
    assert failed == {"home_redirects"}


def test_backend_only_skips_front_checks():
    results = smoke.run(API, None, get=fake(good()))
    names = {r.name for r in results}
    assert "front_home" not in names and "api_cors" not in names and "api_needs_token" in names


def test_other_origins_must_be_refused():
    table = good()

    def get(url, headers=None, method="GET"):
        if method == "OPTIONS" and (headers or {}).get("Origin") != FRONT:
            return (200, {"access-control-allow-origin": headers["Origin"]}, "")  # 아무 출처나 허용
        return table.get((method, url), (404, {}, ""))

    failed = {r.name for r in smoke.run(API, FRONT, get=get) if not r.ok}
    assert failed == {"api_cors_only_front"}


def test_unreachable_server_is_a_failed_line_not_a_crash():
    status, headers, body = smoke.http_get("http://127.0.0.1:9/")  # 열린 곳이 없는 포트
    assert status == 0 and headers == {} and body
    results = smoke.run("http://127.0.0.1:9", None)
    assert results and not any(r.ok for r in results)
