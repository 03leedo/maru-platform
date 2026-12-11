"""LLM 문 관리 API (설계 4.3, 10장 설정). 콘솔이 부른다. 인증은 내 링크 토큰(Bearer)이다.

POST   /api/console/agent-apps                       에이전트 앱 판 넣기(처음이면 부른 사람이 주인)
GET    /api/console/apps/{app}/llm                   멤버. 키(원문 없음)·비밀값 이름·이름 명단 수
POST   /api/console/apps/{app}/llm/keys              주인만. {label, kind} → 원문 token은 이 응답에서 한 번만
POST   /api/console/apps/{app}/llm/keys/{id}/revoke  주인만
POST   /api/console/apps/{app}/llm/secrets/{name}    주인만. {value}. 값은 어떤 응답에도 없다
DELETE /api/console/apps/{app}/llm/secrets/{name}    주인만
POST   /api/console/apps/{app}/llm/names             주인만. {people: [...]} → {count}

PUT 대신 POST다: 프론트 CORS(dashboard_api.ApiCors)가 GET·POST·DELETE만 받는다. 꼴은 web/runner_api.py를 따른다: 본문을 읽기 전에 신원과 한도(guard.check), 주인 확인.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from noticedelta import app_registry
from noticedelta.door import app_secrets, keys
from noticedelta.door.apps import check_agent, register_agent
from noticedelta.door.names import parse_people
from noticedelta.door.proxy import Door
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


def attach(app: FastAPI, factory: Callable[[], Session], cipher: Cipher, guard: Guard, door: Door, *,
           clock: Callable[[], datetime]) -> None:  # fmt: skip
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
                register_agent(s, agent, by=str(person), at=clock())
            except PermissionError:
                return error(403, "다른 사람의 앱이다")
            except app_registry.VersionConflict as e:
                return error(409, str(e))
            s.commit()
        return _ok({"app_id": agent.id, "version": agent.version})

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
            return _ok({"owner": mine, "keys": [key_json(k) for k in keys.of_app(s, app_id)], "secrets": secrets,
                        "names": names, "dropped": door.writer.dropped})  # fmt: skip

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
