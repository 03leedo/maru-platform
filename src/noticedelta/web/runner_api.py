"""러너 API (runner-v0 설계 5장).

GET  /api/console/apps/{app}/runners               그 앱 멤버만. 러너 목록과 마지막 보고
POST /api/console/apps/{app}/runners               앱 주인만. {label} → 토큰을 이 응답에서 한 번만
POST /api/console/apps/{app}/runners/{id}/revoke   앱 주인만
POST /api/runner/report                            러너 토큰만. 러너마다 1분에 REPORTS_PER_MINUTE번
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from noticedelta import app_registry, runners
from noticedelta.db.models import RunnerRow
from noticedelta.web.console_api import iso, json_body
from noticedelta.web.dashboard_api import PREFIX, Guard, Limiter, error
from noticedelta.web.mcp_http import bearer

OWNER_ONLY = "러너는 앱 주인만 만들고 끊는다"


@dataclass(frozen=True)
class Deps:
    factory: Callable[[], Session]
    guard: Guard
    clock: Callable[[], datetime]


def _ok(body: dict) -> JSONResponse:
    return JSONResponse(body, headers={"cache-control": "no-store"})


def runner_json(r: RunnerRow) -> dict:
    """토큰 해시는 내지 않는다."""
    return {"id": r.id, "label": r.label, "created_at": iso(r.created_at),
            "revoked_at": iso(r.revoked_at), "last_seen_at": iso(r.last_seen_at),
            "report": r.last_report}  # fmt: skip


def attach(app: FastAPI, d: Deps) -> None:
    base = PREFIX + "console/apps/{app_id}/runners"

    def owner(request: Request, app_id: str) -> tuple[JSONResponse | None, str | None]:
        status, person = d.guard.check(request, app_id, write=True)  # 본문을 읽기 전에 신원과 한도
        if status != 200:
            return error(status), person
        with d.factory() as s:
            if app_registry.OWNER not in app_registry.roles_of(s, app_id, person):
                return error(403, OWNER_ONLY), person
        return None, person

    @app.get(base)
    def listed(request: Request, app_id: str):
        status, person = d.guard.check(request, app_id)
        if status != 200:
            return error(status)
        with d.factory() as s:
            mine = app_registry.OWNER in app_registry.roles_of(s, app_id, person)
            return _ok({"owner": mine,  # 화면이 만들기·끊기 단추를 주인에게만 보인다
                        "runners": [runner_json(r) for r in runners.of_app(s, app_id)]})  # fmt: skip

    @app.post(base)
    async def make(request: Request, app_id: str):
        fail, person = owner(request, app_id)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        label = got.get("label")
        label = label.strip() if isinstance(label, str) else ""
        if not 0 < len(label) <= runners.MAX_LABEL:
            return error(400, f"이름표는 1~{runners.MAX_LABEL}자다(예: 1층 상담실 PC)")
        with d.factory() as s:
            row, token = runners.issue(s, app_id, label, by=person, at=d.clock())
            s.commit()
            return _ok({**runner_json(row), "token": token})

    @app.post(base + "/{runner_id}/revoke")
    async def revoke(request: Request, app_id: str, runner_id: str):
        fail, _ = owner(request, app_id)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with d.factory() as s:
            if not runners.revoke(s, app_id, runner_id, at=d.clock()):
                return error(404, "없는 러너다")
            s.commit()
        return _ok({"ok": True})

    reports = Limiter(runners.REPORTS_PER_MINUTE)

    @app.post(PREFIX + "runner/report")
    async def report(request: Request):
        address = d.guard.address(request)
        token = bearer(request.headers)
        if d.guard.limits.full(address):  # 틀린 토큰을 맞혀 보지 못하게 주소 한도를 같이 쓴다
            return error(429)
        with d.factory() as s:
            row = runners.resolve(s, token) if token else None
            if row is None:
                return error(429 if d.guard.limits.hit(address) else 401)
            runner_id = row.id
        if reports.hit(runner_id):
            return error(429)
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with d.factory() as s:
            row = s.get(RunnerRow, runner_id)
            if row is None or row.revoked_at is not None:
                return error(401)
            try:
                runners.record(row, got, at=d.clock())
            except runners.BadReport as e:
                return error(400, str(e))
            s.commit()
        return _ok({"ok": True})
