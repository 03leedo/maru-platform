"""LLM 문 관리 API (설계 4.3, 10장 설정). 콘솔이 부른다. 인증은 내 링크 토큰(Bearer)이다.

POST   /api/console/agent-apps                       에이전트 앱 판 넣기(처음이면 부른 사람이 주인)
GET    /api/console/agent-apps                       내가 멤버인 에이전트 앱과 오늘 호출·금액
GET    /api/console/apps/{app}/llm                   멤버. 요약·실행·흐름·진단 + 키(원문 없음)·비밀값 이름·이름 명단 수
GET    /api/console/apps/{app}/llm/runs/{session}    멤버. 실행 하나의 호출(시간순). 본문 기록은 주인만
POST   /api/console/apps/{app}/llm/keys              주인만. {label, kind} → 원문 token은 이 응답에서 한 번만
POST   /api/console/apps/{app}/llm/keys/{id}/revoke  주인만
POST   /api/console/apps/{app}/llm/secrets/{name}    주인만. {value}. 값은 어떤 응답에도 없다
DELETE /api/console/apps/{app}/llm/secrets/{name}    주인만
POST   /api/console/apps/{app}/llm/names             주인만. {people: [...]} → {count}

PUT 대신 POST다: 프론트 CORS(dashboard_api.ApiCors)가 GET·POST·DELETE만 받는다. 꼴은 web/runner_api.py를 따른다: 본문을 읽기 전에 신원과 한도(guard.check), 주인 확인.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timedelta

import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from noticedelta import app_registry
from noticedelta.db.models import AppDefinitionRow, AppMemberRow, LlmBodyRow, LlmCallRow
from noticedelta.door import app_secrets, diagnose, insight, keys
from noticedelta.door.apps import DoorApp, check_agent, load, register_agent
from noticedelta.door.names import parse_people
from noticedelta.door.proxy import Door
from noticedelta.door.spec import aliases
from noticedelta.quality import EVAL_MODE
from noticedelta.vault import Cipher
from noticedelta.web.console_api import iso, json_body
from noticedelta.web.dashboard_api import PREFIX, Guard, error

OWNER_ONLY = "LLM 문 설정은 앱 주인만 바꾼다"


def _ok(body: dict) -> JSONResponse:
    return JSONResponse(body, headers={"cache-control": "no-store"})


def key_json(k) -> dict:
    """토큰 해시는 내지 않는다."""
    return {"id": k.id, "label": k.label, "kind": k.kind, "prefix": k.prefix, "created_at": iso(k.created_at),
            "last_used_at": iso(k.last_used_at), "revoked_at": iso(k.revoked_at)}  # fmt: skip


RUNS_SHOWN = 50
DEFAULT_TIMEOUT_S = 120


def _body(s: Session, app_id: str) -> dict:
    row = s.scalars(sa.select(AppDefinitionRow).where(AppDefinitionRow.app_id == app_id)
                    .order_by(AppDefinitionRow.version.desc()).limit(1)).first()  # fmt: skip
    return row.body if row is not None else {}


def call_json(r: LlmCallRow) -> dict:
    """호출 한 줄. user_ref는 내지 않는다."""
    return {"id": r.id, "step": r.step, "prompt_name": r.prompt_name, "prompt_fingerprint": r.prompt_fingerprint,
            "alias": r.alias, "upstream": r.upstream, "model": r.model, "mode": r.mode, "stream": r.stream,
            "input_tokens": r.input_tokens, "cached_input_tokens": r.cached_input_tokens,
            "output_tokens": r.output_tokens, "reasoning_tokens": r.reasoning_tokens, "cost_krw": r.cost_krw,
            "outcome": r.outcome, "http_status": r.http_status, "elapsed_ms": r.elapsed_ms, "ttft_ms": r.ttft_ms,
            "fallback_from": r.fallback_from, "dropped_params": r.dropped_params, "mask_counts": r.mask_counts,
            "discarded": r.discarded, "created_at": iso(insight.utc(r.created_at))}  # fmt: skip


def run_json(r: insight.Run) -> dict:
    return {**asdict(r), "started_at": iso(r.started_at), "ended_at": iso(r.ended_at)}


def rows_since(s: Session, app_id: str, since: datetime) -> list[LlmCallRow]:
    return list(s.scalars(sa.select(LlmCallRow).where(LlmCallRow.app_id == app_id, LlmCallRow.created_at >= since,
                                                      LlmCallRow.mode != EVAL_MODE)  # 시험 호출은 뺀다
                          .order_by(LlmCallRow.created_at, LlmCallRow.id)))  # fmt: skip


def timeout_ms(a: DoorApp) -> int:
    limits = [m.timeout_s for up in a.llm.upstreams.values() for m in up.models.values()]
    return int(max(limits, default=DEFAULT_TIMEOUT_S) * 1000)


def view(s: Session, a: DoorApp, now: datetime, secret_names: set[str]) -> dict:
    """LLM 화면 한 장: 요약(오늘·7일), 실행(최근 50), 흐름·진단(최근 24시간, 진단은 그 앞 24시간과 비교)."""
    rows = rows_since(s, a.app_id, now - timedelta(days=8))
    day = now - timedelta(hours=24)
    recent = [r for r in rows if insight.utc(r.created_at) >= day]
    before = [r for r in rows if day - timedelta(hours=24) <= insight.utc(r.created_at) < day]
    found = diagnose.diagnose(recent, before, timeout_ms=timeout_ms(a))
    upstreams = {name: {"base_url": up.base_url, "models": {m: {"key": spec.key, "has_secret": spec.key in secret_names,
                                                               "price_krw_per_m": spec.price_krw_per_m.model_dump() if spec.price_krw_per_m else None}
                                                           for m, spec in up.models.items()}}
                 for name, up in a.llm.upstreams.items()}  # fmt: skip
    return {
        "app_id": a.app_id, "title": a.title, "version": a.version, "record": a.llm.record,
        "retention_days": a.llm.retention_days, "models": aliases(a.llm), "upstreams": upstreams,
        "budget": a.llm.budget.model_dump(),
        "summary": insight.summary(rows, now, daily_krw=a.llm.budget.daily_krw),
        "runs": [run_json(r) for r in insight.runs(rows)[:RUNS_SHOWN]],
        "flows": insight.flows(insight.runs(recent)),
        "diagnosis": {**found, "findings": [asdict(f) for f in found["findings"]], "hours": 24},
    }  # fmt: skip


NO_NAV = {"attention": 0, "approvals": 0}


def attach(app: FastAPI, factory: Callable[[], Session], cipher: Cipher, guard: Guard, door: Door, *,
           clock: Callable[[], datetime], nav: Callable[[Session, str], dict] | None = None) -> None:  # fmt: skip
    def nav_for(s: Session, person: str) -> dict:
        return nav(s, person) if nav is not None else NO_NAV

    base = PREFIX + "console/apps/{app_id}/llm"

    def owner(request: Request, app_id: str) -> tuple[JSONResponse | None, str | None]:
        status, person = guard.check(request, app_id, write=True)
        if status != 200:
            return error(status), person
        with factory() as s:
            if app_registry.OWNER not in app_registry.roles_of(s, app_id, person):
                return error(403, OWNER_ONLY), person
        return None, person

    @app.post(PREFIX + "console/agent-apps")
    async def make_agent(request: Request):
        status, person = guard.check(request, write=True)
        if status != 200:
            return error(status)
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        agent, problems = check_agent({**got, "owner": person})
        if agent is None:
            return JSONResponse(
                {"error": "에이전트 앱 정의에 문제가 있다", "problems": problems}, status_code=400
            )
        with factory() as s:
            try:
                state = register_agent(s, agent, by=str(person), at=clock())
            except PermissionError:
                return error(403, "다른 사람의 앱이다")
            except app_registry.VersionConflict as e:
                return error(409, str(e))
            s.commit()
        return _ok({"app_id": agent.id, "version": agent.version, "status": state})

    @app.get(base)
    def listed(request: Request, app_id: str):
        status, person = guard.check(request, app_id)
        if status != 200:
            return error(status)
        with factory() as s:
            mine = app_registry.OWNER in app_registry.roles_of(s, app_id, person)
            names = len(app_secrets.get_names(s, cipher, app_id)) if mine else None
            secrets = [
                {"name": x["name"], "updated_at": iso(x["updated_at"])}
                for x in app_secrets.listed(s, app_id)
            ]
            a = load(s, app_id)
            if a is None:
                return error(404, "LLM 문을 쓰는 에이전트 앱이 아니다")
            body = view(s, a, clock(), {x["name"] for x in secrets})
            from noticedelta.quality.api import (
                overview,  # 품질 시험이 문을 쓰므로 여기서는 늦게 읽는다
            )

            body["quality"] = overview(s, app_id, clock())
            return _ok({**body, "nav": nav_for(s, person), "owner": mine, "names": names,
                        "keys": [key_json(k) for k in keys.of_app(s, app_id)], "secrets": secrets,
                        "dropped": door.writer.dropped})  # fmt: skip

    @app.get(PREFIX + "console/agent-apps")
    def agent_apps(request: Request):
        status, person = guard.check(request)
        if status != 200:
            return error(status)
        start = insight.kst_midnight(clock())
        out = []
        with factory() as s:
            ids = sorted(set(s.scalars(sa.select(AppMemberRow.app_id).where(
                AppMemberRow.person_id == person, AppMemberRow.removed_at.is_(None)))))  # fmt: skip
            for app_id in ids:
                a = load(s, app_id)
                if a is None or not app_registry.is_agent(_body(s, app_id)):
                    continue
                today = rows_since(s, app_id, start)
                out.append({"id": app_id, "title": a.title, "version": a.version,
                            "owner": app_registry.OWNER in app_registry.roles_of(s, app_id, person),
                            "today": {"calls": len(today), "cost_krw": insight.total_cost(today)}})  # fmt: skip
            menu = nav_for(s, person)
        return _ok({"nav": menu, "apps": out})

    @app.get(base + "/runs/{session}")
    def run_detail(request: Request, app_id: str, session: str):
        status, person = guard.check(request, app_id)
        if status != 200:
            return error(status)
        with factory() as s:
            mine = app_registry.OWNER in app_registry.roles_of(s, app_id, person)
            rows = list(s.scalars(sa.select(LlmCallRow).where(
                LlmCallRow.app_id == app_id,
                sa.or_(LlmCallRow.session == session, LlmCallRow.id == session),  # 호출 id로도 연다(시험 칸에서)
            ).order_by(LlmCallRow.created_at, LlmCallRow.id)))  # fmt: skip
            if not rows:
                return error(404, "없는 실행이다")
            calls = [call_json(r) for r in rows]
            if mine:
                bodies = {
                    b.call_id: b
                    for b in s.scalars(
                        sa.select(LlmBodyRow).where(LlmBodyRow.call_id.in_([r.id for r in rows]))
                    )
                }
                for c in calls:
                    b = bodies.get(c["id"])
                    c["body"] = (
                        {"level": b.level, "request": b.request, "response": b.response}
                        if b
                        else None
                    )
            return _ok(
                {"nav": nav_for(s, person), "session": session, "calls": calls, "bodies": mine}
            )

    @app.post(base + "/keys")
    async def issue(request: Request, app_id: str):
        fail, person = owner(request, app_id)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        label = got.get("label")
        label = label.strip() if isinstance(label, str) else ""
        kind = got.get("kind", "secret")
        if not 0 < len(label) <= keys.MAX_LABEL:
            return error(400, f"이름표는 1~{keys.MAX_LABEL}자다(예: 운영 서버)")
        if kind not in keys.KINDS:
            return error(400, "kind는 secret이나 publishable이다")
        with factory() as s:
            row, token = keys.issue(s, app_id, label, kind=kind, by=str(person), at=clock())
            s.commit()
            return _ok({**key_json(row), "token": token})

    @app.post(base + "/keys/{key_id}/revoke")
    async def revoke(request: Request, app_id: str, key_id: str):
        fail, _ = owner(request, app_id)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with factory() as s:
            if not keys.revoke(s, app_id, key_id, at=clock()):
                return error(404, "없는 키다")
            s.commit()
        return _ok({"ok": True})

    @app.post(base + "/secrets/{name}")
    async def put_secret(request: Request, app_id: str, name: str):
        fail, person = owner(request, app_id)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        value = got.get("value")
        with factory() as s:
            try:
                app_secrets.put(
                    s,
                    cipher,
                    app_id,
                    name,
                    value if isinstance(value, str) else "",
                    by=str(person),
                    at=clock(),
                )
            except ValueError as e:
                return error(400, str(e))
            s.commit()
        return _ok({"name": name, "ok": True})

    @app.delete(base + "/secrets/{name}")
    def delete_secret(request: Request, app_id: str, name: str):
        fail, _ = owner(request, app_id)
        if fail:
            return fail
        with factory() as s:
            if not app_secrets.delete(s, app_id, name):
                return error(404, "없는 비밀값이다")
            s.commit()
        return _ok({"ok": True})

    @app.post(base + "/names")
    async def put_names(request: Request, app_id: str):
        fail, person = owner(request, app_id)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        try:
            people = parse_people(got.get("people"))
        except ValueError as e:
            return error(400, str(e))
        raw = [
            {"full": p.full, **({"aliases": list(p.aliases)} if p.aliases else {})} for p in people
        ]
        with factory() as s:
            app_secrets.put_names(s, cipher, app_id, raw, by=str(person), at=clock())
            s.commit()
        return _ok({"count": len(raw)})
