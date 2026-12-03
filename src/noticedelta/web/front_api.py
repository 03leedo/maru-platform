"""앱의 앞문 API (docs/superpowers/specs/2026-12-03-front-split-design.md 5장, PR C).

    GET    /api/apps/{app}/front?q=          공개: 앱 머리, 출처 표기, 열린 항목(제목으로 찾기)
    POST   /api/apps/{app}/watch             {"items": [...]}. Bearer가 있으면 그 사람에게 더하고,
                                             없으면 새 링크를 만들어 토큰을 이 응답에서 한 번만 준다
    GET    /api/me/apps/{app}?q=             내가 지켜보는 것, 이 앱의 알림함
    DELETE /api/me/apps/{app}/watch/{item}   그만 지켜보기

공개 쪽(토큰 없는 조회와 첫 지켜보기)은 보낸 주소마다 따로 센다. 첫 지켜보기는 사람을 만들므로 더 낮게 센다.
지원사업 앱은 자기 화면(/grants)이 있으므로 grants: true만 돌려준다.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from noticedelta import people
from noticedelta.web import consent, front
from noticedelta.web import console as calc
from noticedelta.web.console_api import iso, json_body
from noticedelta.web.dashboard_api import PREFIX, WRITE_RATE, Guard, Limiter, bearer, error

NOT_FOUND = "없는 앱이다. 켜 있는 앱만 화면이 있다"
NOT_WATCHABLE = "이 앱은 화면에서 지켜볼 수 없다"


def _ok(body: dict) -> JSONResponse:
    return JSONResponse(body, headers={"cache-control": "no-store"})


def head_json(card: dict) -> dict:
    app = card["app"]
    return {
        "app": {"id": app.id, "title": app.title, "badge": calc.badge(app.id),
                "model": app.subjects.model},
        "sources": [{"id": s["source"], "title": s["title"], "license": s["license"]}
                    for s in card["sources"]],
        "field_labels": card["field_labels"],
        "watchable": card["watchable"],
        "grants": False,
    }  # fmt: skip


def attach(app: FastAPI, factory: Callable[[], Session], *, guard: Guard,
           clock: Callable[[], datetime]) -> None:  # fmt: skip
    public = Limiter(guard.limits.rate)  # 토큰 없는 조회
    newcomers = Limiter(WRITE_RATE)  # 토큰 없이 처음 지켜보기(사람을 만든다)

    def card_of(s: Session, app_id: str) -> dict | JSONResponse:
        card = front.app_card(s, app_id)
        return error(404, NOT_FOUND) if card is None else card

    @app.get(PREFIX + "apps/{app_id}/front")
    def front_page(request: Request, app_id: str, q: str = ""):
        if public.hit(guard.address(request)):
            return error(429)
        if app_id == consent.APP.id:  # 지원사업 앱은 자기 화면이 있다
            return _ok({"grants": True})
        with factory() as s:
            card = card_of(s, app_id)
            if isinstance(card, JSONResponse):
                return card
            listed = front.items(s, card["app"], q=q) if card["watchable"] else []
        return _ok({**head_json(card), "items": listed, "q": q})

    @app.post(PREFIX + "apps/{app_id}/watch")
    async def watch(request: Request, app_id: str):
        if bearer(request.headers):  # 내 링크로: 신원과 쓰기 한도를 본다(틀린 토큰은 401)
            status, person = guard.check(request, write=True)
            if status != 200:
                return error(status)
        else:
            person = None
            if newcomers.hit(guard.address(request)):
                return error(429)
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        picked = got.get("items")
        if not isinstance(picked, list) or not all(isinstance(i, str) for i in picked):
            return error(400, "items에 지켜볼 항목 id를 글 목록으로 준다")
        token = None
        with factory() as s:
            card = card_of(s, app_id)
            if isinstance(card, JSONResponse):
                return card
            if not card["watchable"]:
                return error(400, NOT_WATCHABLE)
            try:  # 고른 항목을 먼저 본다(틀렸으면 사람을 만들지 않는다)
                front.check_items(s, card["app"], picked)
            except ValueError as e:
                return error(400, str(e))
            if person is None:  # 처음 온 사람: 개인정보 없이 링크만 만든다(이 토큰이 열쇠다)
                row, token = people.create(s, at=clock())
                person = row.id
                s.commit()
            try:
                result = front.watch(s, card["app"], person, picked)
                s.commit()
            except IntegrityError:  # 같은 요청을 두 번 보내 다른 요청이 같은 행을 먼저 넣었다
                s.rollback()
                result = {"added": 0, "elsewhere": 0}
        body = {"ok": True, **result}
        return _ok(body | {"token": token} if token else body)

    def mine_of(request: Request, *, write: bool = False) -> tuple[JSONResponse | None, str | None]:
        status, person = guard.check(request, write=write)
        return (error(status) if status != 200 else None), person

    @app.get(PREFIX + "me/apps/{app_id}")
    def my_app(request: Request, app_id: str, q: str = ""):
        fail, person = mine_of(request)
        if fail:
            return fail
        if app_id == consent.APP.id:
            return _ok({"grants": True})
        with factory() as s:
            card = card_of(s, app_id)
            if isinstance(card, JSONResponse):
                return card
            mine = front.watched(s, app_id, person)
            alerts = front.app_alerts(s, app_id, person)
            listed = front.items(s, card["app"], q=q) if card["watchable"] else []
        return _ok({
            **head_json(card), "items": listed, "q": q, "mine": mine,
            "alerts": [{**a, "sent_at": iso(a["sent_at"])} for a in alerts],
        })  # fmt: skip

    @app.delete(PREFIX + "me/apps/{app_id}/watch/{item_id}")
    def unwatch(request: Request, app_id: str, item_id: str):
        fail, person = mine_of(request, write=True)
        if fail:
            return fail
        with factory() as s:
            card = card_of(s, app_id)
            if isinstance(card, JSONResponse):
                return card
            if not card["watchable"]:
                return error(400, NOT_WATCHABLE)
            front.unwatch(s, app_id, person, item_id)
            s.commit()
        return _ok({"ok": True})
