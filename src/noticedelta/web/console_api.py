"""콘솔 읽기 API (docs/superpowers/specs/2026-12-03-front-split-design.md 5장, PR A).

    GET /api/console                 주의할 일, 내 앱 카드, 수집 격자, 오늘 토큰, 승인 마감
    GET /api/console/apps            (같은 몸통: 내 앱 쪽도 이 값으로 그린다)
    GET /api/console/apps/{app}?a=&b= 앱 하나: 상태, 정의, 판, 예산. a·b를 둘 다 주면 판을 나란히 돌린다
    GET /api/console/sources         내 앱이 읽는 플랫폼 출처와 내 출처
    GET /api/console/manage          내가 맡은 사람(관리자)
    GET /api/console/managers        내 정보를 맡긴 곳
    GET /api/console/approvals       승인 카드, 연결된 에이전트, 지난 요청

쓰기(PR B). JSON 본문(Content-Type: application/json)이나 파일 올리기만 받고, 사람마다 쓰기 한도를 센다.
    POST /api/console/approvals/{id}            {"do": "approve"|"reject"|"cancel"|"edit", "body"?, "kind"?}
    POST /api/console/sessions/{id}/close
    POST /api/console/sources/{id}/drop         multipart, file
    POST /api/console/sources/drops/{id}/withdraw
    POST /api/console/manage/invite             {"code"}: 초대 토큰은 이 응답에만 있다
    POST /api/console/managers/{app}/{manager}/revoke
    POST /api/invites/peek    {"code"}          누가 초대했나(토큰 없이). 주소마다 따로 센다
    POST /api/invites/accept  {"code"}          초대를 받아들인다(Bearer). 초대 토큰은 경로에 두지 않는다

신원은 Authorization: Bearer <내 링크 토큰>뿐이고(dashboard_api.Guard, 한도도 함께 쓴다) 응답은 모두
no-store다. 토큰은 응답에 싣지 않는다. 계산은 console.py(화면과 같은 함수)를 그대로 쓰고 모양만 JSON으로 바꾼다.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from noticedelta import app_registry, budgets, managers, user_sources, vault
from noticedelta.appspec import AppDefinition
from noticedelta.db.models import AgentSessionRow, ToolActionRow
from noticedelta.sources import CATALOG, file_drop
from noticedelta.sources.base import SourceError
from noticedelta.tool_gateway import ToolGateway
from noticedelta.web import consent, front
from noticedelta.web import console as calc
from noticedelta.web.dashboard_api import PREFIX, Guard, Limiter, error
from noticedelta.web.views import GROUP_NAMES, my_programs

NOT_MINE = "없는 앱이다. 내가 소유자·관리자인 앱만 본다"
CHANGES_SHOWN = 40
MAX_JSON = 64_000  # 쓰기 본문의 상한(승인 카드의 고친 본문도 이 안에 든다)


def iso(t: datetime | str | None) -> str | None:
    """ISO 시각. 시간대 없는 DB 시각은 UTC로 본다(console.kst와 같은 규칙)."""
    if t is None or t == "":
        return None
    if isinstance(t, str):
        t = datetime.fromisoformat(t)
    return (t.replace(tzinfo=UTC) if t.tzinfo is None else t).isoformat()


def deadline_json(d: Mapping[str, Any] | None) -> dict | None:
    """승인 마감. decide_by는 게이트웨이가 시간대 없이 줄 수 있어 UTC를 붙인다."""
    return None if d is None else {**d, "at": iso(d["at"])}


def item_json(i: calc.Item) -> dict:
    return {"kind": i.kind, "name": calc.KIND_NAMES[i.kind], "severity": calc.SEVERITY[i.kind],
            "go": calc.GO_NAMES.get(i.kind, ""), "text": i.text, "detail": i.detail,
            "before": i.before, "after": i.after, "href": i.href, "apps": list(i.apps)}  # fmt: skip


def grid_json(grid: calc.RunGrid | None, titles: Mapping[str, str]) -> dict | None:
    if grid is None:
        return None
    return {"ok": grid.ok, "total": grid.total, "failed": grid.failed, "overall": grid.overall(),
            "last": iso(grid.last),
            "rows": [{"id": sid, "title": titles.get(sid, sid), "cells": cells}
                     for sid, cells in grid.rows.items()]}  # fmt: skip


def _drafts(v: calc.AppView) -> int:
    return sum(r.enabled_at is None for r in v.versions)


def app_json(v: calc.AppView, mine: int, days: list[int]) -> dict:
    st = v.status
    status = None
    if st:
        c = st["collect"]
        status = {"sent": st["alerts"]["sent"], "held": st["alerts"]["held"],
                  "runs": c["runs"] if c else None,
                  "longest_gap_hours": c["longest_gap_hours"] if c else None}  # fmt: skip
    return {"id": v.id, "title": v.latest.title, "badge": calc.badge(v.id),
            "current": v.current.version if v.current else None, "latest": v.latest.version,
            "versions": len(v.versions), "drafts": _drafts(v), "mine": mine, "days": days,
            "status": status, "budget": calc.budget_view(st) if st else None}  # fmt: skip


def _shared(b: Mapping[str, Any] | None) -> dict | None:
    """다른 앱들의 공동 몫(주 앱이 아닌 앱만 있다)."""
    if b is None:
        return None
    return {"today": b["shared_today"], "daily": b["shared_daily"], "ratio": b["shared_ratio"]}


def overview(ctx: Mapping[str, Any], at: datetime) -> dict:
    """주의할 일 쪽과 내 앱 쪽이 함께 쓰는 몸통."""
    apps = ctx["apps"]
    by_day = ctx["by_day"]
    tokens = ctx["tokens"]
    shared = next((b for _, b in tokens if b["shared_daily"] is not None), None)
    return {
        "as_of": iso(at),
        "items": [item_json(i) for i in ctx["items"]],
        "kind_counts": [
            {"kind": k, "name": calc.KIND_NAMES[k], "severity": calc.SEVERITY[k], "n": n}
            for k, n in ctx["kind_counts"]
        ],  # fmt: skip
        "sev": ctx["sev"],
        "apps": [app_json(v, ctx["per_app"][v.id], by_day.per_app[v.id]) for v in apps],
        "waiting": ctx["waiting"],
        "grid": grid_json(ctx["grid"], ctx["grid_titles"]) if apps else None,
        "has_apps": bool(apps),
        "alerts_by_day": by_day.total,
        "tokens": [{"app_id": v.id, "title": v.latest.title, **b} for v, b in tokens],
        "shared": _shared(shared),
        "shared_pct": round(budgets.OTHERS_SHARE * 100),
        "deadline": deadline_json(ctx["deadline"]),
        "quiet": ctx["quiet"],
        "warn": calc.BUDGET_WARN,
    }


def versions_json(view: calc.AppView) -> list[dict]:
    on = view.current.version if view.current else None
    return [{"version": r.version, "created_at": iso(r.created_at),
             "state": "enabled" if r.version == on else ("was" if r.enabled_at else "draft")}
            for r in view.versions]  # fmt: skip


def compare(bodies: Mapping[int, dict], enabled: int | None, a: int | None, b: int | None,
            preview: Callable[[AppDefinition, AppDefinition], dict]) -> dict:  # fmt: skip
    """판 고르기와 나란히 돌리기. 고르고 보낸 때(a·b 둘 다)만 돌린다(콘솔 화면과 같은 규칙)."""
    asked = a is not None and b is not None
    numbers = list(bodies)
    if a is None:  # 기본: 켠 판 대 그 밖의 가장 새 판
        a = enabled if enabled is not None else (numbers[0] if numbers else None)
    if b is None:
        b = next((n for n in reversed(numbers) if n != a), a)
    note = changes = result = None
    total = 0
    if asked and (a not in bodies or b not in bodies):
        note = "없는 판입니다. 위 목록에서 고릅니다."
    elif asked and a == b:
        note = "같은 판끼리는 비교할 것이 없습니다. 서로 다른 두 판을 고릅니다."
    elif asked:
        found = calc.changed_paths(calc.full(bodies[a]), calc.full(bodies[b]))
        total = len(found)
        changes = [{"path": p, "before": calc.show(x), "after": calc.show(y)}
                   for p, x, y in found[:CHANGES_SHOWN]]  # fmt: skip
        result = preview(AppDefinition.model_validate(bodies[b]),
                         AppDefinition.model_validate(bodies[a]))  # fmt: skip
    return {"a": a, "b": b, "asked": asked, "note": note, "changes": changes,
            "changes_total": total, "result": result}  # fmt: skip


@dataclass(frozen=True)
class Deps:
    """create_app이 주는 것: 콘솔 문맥(console_ctx), 수집 기록 폴더, 판 미리 돌리기, 금고, 오늘."""

    factory: Callable[[], Session]
    guard: Guard
    context: Callable[[Session, str], dict]  # (세션, 사람) -> console_ctx
    clock: Callable[[], datetime]
    root: Callable[[], Path | None]
    preview: Callable[[AppDefinition, AppDefinition], dict]
    cipher: vault.Cipher
    today: Callable[[], date]
    daily: int
    gate: ToolGateway


def _ok(body: dict) -> JSONResponse:
    return JSONResponse(body, headers={"cache-control": "no-store"})


def nav_of(ctx: Mapping[str, Any]) -> dict:
    """옆 메뉴의 수(주의할 일, 승인함). 다른 콘솔 API(LLM 문)도 같은 틀을 쓴다."""
    return {"attention": ctx["counts"]["attention"], "approvals": ctx["counts"]["approvals"]}


_nav = nav_of


def _done(message: str = "") -> JSONResponse:
    return _ok({"ok": True, **({"say": message} if message else {})})


async def json_body(request: Request) -> dict | JSONResponse:
    """쓰기 본문. JSON만 받는다(폼으로 오는 요청은 다른 사이트가 꾸며 보낼 수 있는 모양이라 거절한다)."""
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind != "application/json":
        return error(415)
    size = request.headers.get("content-length", "")
    if size.isdigit() and int(size) > MAX_JSON:
        return error(413, f"본문은 {MAX_JSON // 1000}KB까지다")
    try:
        got = await request.json()
    except ValueError:
        return error(400, "JSON 본문을 읽지 못했다")
    return got if isinstance(got, dict) else error(400, "JSON 본문은 객체로 준다")


def card_json(c: Mapping[str, Any], at: datetime) -> dict:
    """승인 카드. 시각에 시간대를 붙이고, 남은 시간(left)을 더한다."""
    deadline = calc.next_deadline([c], now=at)
    return {**c, "decide_by": iso(c.get("decide_by")), "commit_after": iso(c.get("commit_after")),
            "status_name": calc.ACTION_STATUS_NAMES.get(c["status"], c["status"]),
            "left": deadline["hours"] if deadline else None,
            "evidence": [{**e, "at": iso(e.get("at"))} for e in c.get("evidence") or []]}  # fmt: skip


def attach(app: FastAPI, d: Deps) -> None:
    base = PREFIX + "console"

    def me(request: Request, *, write: bool = False) -> tuple[JSONResponse | None, str | None]:
        status, person = d.guard.check(request, write=write)
        return (error(status) if status != 200 else None), person

    def own_action(s: Session, person: str, action_id: str) -> ToolActionRow | None:
        a = s.get(ToolActionRow, action_id)
        owner = s.get(AgentSessionRow, a.session_id) if a is not None else None
        if owner is None or owner.person_id != person or (owner.mode or "live") != "live":
            return None
        return a

    def home(request: Request):
        fail, person = me(request)
        if fail:
            return fail
        with d.factory() as s:
            ctx = d.context(s, person)
        return _ok({"nav": _nav(ctx), **overview(ctx, d.clock())})

    app.get(base)(home)
    app.get(base + "/apps")(home)

    @app.get(base + "/apps/{app_id}")
    def app_detail(request: Request, app_id: str, a: int | None = None, b: int | None = None):
        fail, person = me(request)
        if fail:
            return fail
        with d.factory() as s:
            ctx = d.context(s, person)
            view = next((v for v in ctx["apps"] if v.id == app_id), None)
            if view is None:
                return error(404, NOT_MINE)
            sheets = {**CATALOG, **user_sources.sheets(s, owner=person)}
            cap = budgets.cap_of(s, app_id, primary=consent.APP.id, daily=d.daily)
            watchers = front.watchers(s, app_id)
        at = d.clock()
        bodies = {v.version: v.body for v in view.versions}
        enabled = view.current.version if view.current else None
        picked = compare(bodies, enabled, a, b, d.preview)
        shown = picked["b"] if (picked["asked"] and picked["b"] in bodies) else (
            enabled if enabled is not None else view.latest.version)  # fmt: skip
        definition = calc.definition_view(view.latest, sheets)
        raw = view.latest.model_dump(mode="json", by_alias=True, exclude_none=True)
        grid = calc.run_grid(d.root(), [u.id for u in view.latest.sources],
                             since=at - calc.WINDOW, now=at)  # fmt: skip
        titles = {src["id"]: src["title"] for src in definition["sources"]}
        return _ok({
            "nav": _nav(ctx),
            "app": app_json(view, ctx["per_app"][view.id], ctx["by_day"].per_app[view.id]),
            "sensitivity": calc.SENSITIVITY[view.latest.sensitivity],
            "watchers": watchers,
            "mine": [item_json(i) for i in ctx["items"] if app_id in i.apps],
            "lines": list(view.lines),
            "definition": definition,
            "raw": json.dumps(raw, ensure_ascii=False, indent=2),
            "versions": versions_json(view),
            **picked,
            "grid": grid_json(grid, titles),
            "cap": cap,
            "dashboard_version": shown if (bodies.get(shown) or {}).get("dashboard") else None,
            "front_page": view.current is not None,
            "warn": calc.BUDGET_WARN,
            "shared_pct": round(budgets.OTHERS_SHARE * 100),
        })  # fmt: skip

    @app.get(base + "/sources")
    def sources(request: Request):
        fail, person = me(request)
        if fail:
            return fail
        with d.factory() as s:
            ctx = d.context(s, person)
            rows = []
            for sid, sheet in ctx["sheets"].items():
                kind = sheet.connector.kind
                drops = user_sources.drops(s, sid, limit=10) if kind == "file_drop" else []
                rows.append({
                    "id": sid, "title": sheet.title, "kind": kind,
                    "kind_name": calc.CONNECTORS.get(kind, kind),
                    "item": {"id": sheet.item.id, "title": sheet.item.title},
                    "drops": [{"id": x.id, "seq": x.seq, "filename": x.filename, "rows": x.rows,
                               "uploaded_at": iso(x.uploaded_at),
                               "withdrawn": x.withdrawn_at is not None} for x in drops],
                    "readers": [{"app_id": v.id, "title": v.latest.title, "read": list(u.read)}
                                for v in ctx["apps"] for u in v.latest.sources if u.id == sid],
                    "held": [{"key": x.key, "kind": x.kind, "changed": x.changed,
                              "compared": x.compared} for x in ctx["drifts"] if x.source == sid],
                })  # fmt: skip
        grid = ctx["grid"]
        platform = calc.platform_sources(ctx["apps"], CATALOG, ctx["drifts"])
        for r in [*platform, *rows]:
            r["cells"] = grid.rows.get(r["id"]) if grid else None
            for h in r["held"]:
                h["kind_name"] = calc.DRIFT_KINDS.get(h["kind"], h["kind"])
        return _ok({"nav": _nav(ctx), "platform": platform, "sources": rows,
                    "max_mb": file_drop.MAX_BYTES // 10**6,
                    "grid": grid_json(grid, ctx["grid_titles"])})  # fmt: skip

    @app.get(base + "/manage")
    def manage(request: Request):
        fail, person = me(request)
        if fail:
            return fail
        with d.factory() as s:
            ctx = d.context(s, person)
            label = app_registry.manager_label(s, consent.APP.id, person)
            rows = []
            for link in managers.managed(s, person, consent.APP.id):
                try:
                    values = managers.read(s, d.cipher, link.app_id, person, link.person_id,
                                           now=d.clock())  # fmt: skip
                except vault.VaultError:  # 동의를 거둔 사람은 보이지 않는다
                    continue
                counts = my_programs(s, values, d.today()).counts()
                rows.append({"person": link.person_id[:8], "since": iso(link.created_at),
                             "counts": [{"group": g, "name": GROUP_NAMES[g], "n": n}
                                        for g, n in counts.items()]})  # fmt: skip
            s.commit()  # 접근 기록
        return _ok({"nav": _nav(ctx), "label": label, "rows": rows})

    @app.get(base + "/managers")
    def my_managers(request: Request):
        fail, person = me(request)
        if fail:
            return fail
        with d.factory() as s:
            ctx = d.context(s, person)
            links = [{"app_id": x.app_id, "manager_id": x.manager_id, "label": x.label,
                      "since": iso(x.created_at)} for x in managers.managers_of(s, person)]  # fmt: skip
        return _ok({"nav": _nav(ctx), "links": links})

    # --- 승인함 ---

    @app.get(base + "/approvals")
    def approvals(request: Request):
        fail, person = me(request)
        if fail:
            return fail
        at = d.clock()
        with d.factory() as s:
            ctx = d.context(s, person)
            sessions = s.scalars(
                sa.select(AgentSessionRow)
                .where(AgentSessionRow.person_id == person, AgentSessionRow.status == "open",
                       AgentSessionRow.mode != "replay")  # 재생 세션은 운영 화면에 보이지 않는다
                .order_by(AgentSessionRow.last_seen_at.desc())
            ).all()  # fmt: skip
            done = s.scalars(
                sa.select(ToolActionRow)
                .join(AgentSessionRow, AgentSessionRow.id == ToolActionRow.session_id)
                .where(AgentSessionRow.person_id == person, AgentSessionRow.mode != "replay",
                       ToolActionRow.status.not_in(("held", "approved")))
                .order_by(ToolActionRow.requested_at.desc())
                .limit(20)
            ).all()  # fmt: skip
            body = {
                "nav": _nav(ctx),
                "cards": [card_json(c, at) for c in ctx["cards"]],
                "deadline": deadline_json(ctx["deadline"]),
                "sessions": [{"id": x.id, "agent": x.agent, "last_seen_at": iso(x.last_seen_at),
                              "flags": [calc.FLAG_NAMES.get(f, f) for f in x.flags or []]}
                             for x in sessions],
                "done": [{"id": a.id, "tool": a.tool, "requested_at": iso(a.requested_at),
                          "status_name": calc.ACTION_STATUS_NAMES.get(a.status, a.status)}
                         for a in done],
            }  # fmt: skip
        return _ok(body)

    @app.post(base + "/approvals/{action_id}")
    async def decide(request: Request, action_id: str):
        fail, person = me(request, write=True)  # 본문을 읽기 전에 신원과 한도를 본다
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        do = got.get("do")
        if do not in ("approve", "reject", "cancel", "edit"):
            return error(400, "do는 approve, reject, cancel, edit 가운데 하나다")
        with d.factory() as s:
            if own_action(s, person, action_id) is None:
                return error(404, "없는 요청이다")
            by = f"person:{person}"
            try:
                if do == "approve":
                    d.gate.approve(s, action_id, by=by, now=d.clock())
                elif do == "edit":
                    edits = {k: got[k] for k in ("body", "kind") if isinstance(got.get(k), str)}
                    if not edits:
                        return error(400, "고칠 body나 kind를 글로 준다")
                    d.gate.edit(s, action_id, edits, by=by, now=d.clock())
                else:
                    why = "사람이 거절했다" if do == "reject" else "사람이 보류 중에 취소했다"
                    d.gate.discard(s, action_id, by=by, now=d.clock(), why=why)
            except (ValueError, TypeError) as e:
                s.rollback()  # 기한이 지나 닫은 것은 게이트웨이가 이미 커밋했다
                return error(409, str(e))
            s.commit()
        return _done()

    @app.post(base + "/sessions/{session_id}/close")
    async def close_session(request: Request, session_id: str):
        fail, person = me(request, write=True)  # 본문을 읽기 전에 신원과 한도를 본다
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with d.factory() as s:
            row = s.get(AgentSessionRow, session_id)
            if row is None or row.person_id != person:
                return error(404, "없는 세션이다")
            d.gate.close_session(s, session_id, now=d.clock(), by=f"person:{person}")
            s.commit()
        return _done()

    # --- 내 출처: 파일 올리기와 거두기 ---

    @app.post(base + "/sources/{source_id}/drop")
    async def drop(request: Request, source_id: str):
        kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if kind != "multipart/form-data":
            return error(400, "올릴 파일을 file 칸에 multipart로 준다")
        fail, person = me(request, write=True)
        if fail:
            return fail
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            return error(400, "올릴 파일을 고른다")
        data = await upload.read(file_drop.MAX_BYTES + 1)
        with d.factory() as s:
            try:
                row, new = user_sources.drop(s, source_id, data, upload.filename or "upload",
                                             by=person, at=d.clock())  # fmt: skip
            except user_sources.NotYours:
                return error(404, "없는 출처다")
            except (ValueError, SourceError) as e:
                return error(400, str(e))
            s.commit()
            return _ok({"ok": True, "edition": row.seq, "rows": row.rows, "new": new})

    @app.post(base + "/sources/drops/{drop_id}/withdraw")
    async def withdraw(request: Request, drop_id: str):
        fail, person = me(request, write=True)  # 본문을 읽기 전에 신원과 한도를 본다
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with d.factory() as s:
            try:
                user_sources.withdraw_drop(s, drop_id, by=person, at=d.clock())
            except (user_sources.NotYours, ValueError):
                return error(404, "없는 판이다")
            s.commit()
        return _done()

    # --- 관리자: 초대 만들기·받기, 끊기 ---

    @app.post(base + "/manage/invite")
    async def invite(request: Request):
        fail, person = me(request, write=True)  # 본문을 읽기 전에 신원과 한도를 본다
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with d.factory() as s:
            try:
                code = managers.invite(s, consent.APP.id, person, at=d.clock())
            except managers.NotAManager as e:
                return error(403, str(e))
            s.commit()
        return _ok({"ok": True, "code": code, "days": managers.INVITE_TTL.days})

    invites = Limiter(d.guard.limits.rate)  # 초대 조회는 따로 센다(틀린 토큰 한도와 나누지 않는다)

    def code_of(got: dict) -> str:
        code = got.get("code")
        return code if isinstance(code, str) else ""

    # 초대 토큰은 경로가 아니라 본문으로 받는다(경로는 접근 기록에 남는다)
    @app.post(PREFIX + "invites/peek")
    async def invite_peek(request: Request):
        if invites.hit(d.guard.address(request)):  # 초대 토큰을 맞혀 보지 못하게 주소마다 센다
            return error(429)
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with d.factory() as s:
            inv = managers.peek(s, code_of(got), at=d.clock())
            if inv is None:
                return error(404, "없거나 기한이 지난 초대다")
            return _ok({"label": inv.label})

    @app.post(PREFIX + "invites/accept")
    async def invite_accept(request: Request):
        fail, person = me(request, write=True)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with d.factory() as s:
            try:
                managers.accept(s, code_of(got), person, at=d.clock(),
                                text_version=consent.VERSION)  # fmt: skip
            except ValueError as e:
                return error(400, str(e))
            s.commit()
        return _done()

    @app.post(base + "/managers/{app_id}/{manager_id}/revoke")
    async def revoke(request: Request, app_id: str, manager_id: str):
        fail, person = me(request, write=True)  # 본문을 읽기 전에 신원과 한도를 본다
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with d.factory() as s:
            if not managers.revoke(s, app_id, manager_id, person, at=d.clock()):
                return error(404, "없는 관리자다")
            s.commit()
        return _done()
