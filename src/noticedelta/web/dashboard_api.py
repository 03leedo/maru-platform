"""읽기 전용 대시보드 API (docs/superpowers/specs/2026-12-03-home-dashboard-design.md).

    GET /api/apps/{app}/dashboard?version=<판>   정의와 블록 데이터(web/dashboard.build)
    GET /api/apps/{app}/search?q=<낱말>&version=   이 앱 출처 안의 조각 검색(search 블록)

인증은 Authorization: Bearer <내 링크 토큰>이고, 그 앱의 멤버(빠지지 않은 소유자·관리자)만 받는다.
없는 앱도 멤버가 아니면 403이다(앱이 있는지 알리지 않는다). 인증에 실패한 요청은 보낸 주소마다 세어
1분에 rate번을 넘으면 429로 막는다. 성공한 요청도 사람마다 같은 한도를 둔다.
CORS는 허락한 프론트 주소(front_origins)에서 /api/로 오는 GET만 받는다. 토큰은 기록에도 응답에도 남기지 않는다.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable, Collection
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.middleware.cors import CORSMiddleware

from noticedelta import app_registry, people
from noticedelta.agent import SERVER_NAME, source_attribution
from noticedelta.appspec import AppDefinition
from noticedelta.db.models import AppDefinitionRow
from noticedelta.item_tools import item_tools
from noticedelta.web import dashboard
from noticedelta.web.mcp_http import bearer

PREFIX = "/api/"
RATE = 120  # 1분에
SEARCH_LIMIT = 10
REASONS = {
    400: "찾을 낱말을 q에 적는다",
    401: "내 링크 토큰을 Authorization: Bearer <토큰>으로 준다",
    403: "이 앱의 소유자·관리자만 본다",
    404: "없는 판이다",
    429: "1분에 부를 수 있는 수를 넘었다. 잠시 뒤에 다시 부른다",
}


class Limiter:
    def __init__(self, rate: int) -> None:
        self.rate = rate
        self.calls: dict[str, deque[float]] = defaultdict(deque)

    def full(self, key: str) -> bool:
        now, seen = time.monotonic(), self.calls[key]
        while seen and now - seen[0] > 60:
            seen.popleft()
        return len(seen) >= self.rate

    def hit(self, key: str) -> bool:
        """한 번 센다. 이미 찼으면 세지 않고 참."""
        if self.full(key):
            return True
        self.calls[key].append(time.monotonic())
        return False


class ApiCors:
    """/api/ 아래에만 CORS를 붙인다. 화면(콘솔 등)에는 붙이지 않는다."""

    def __init__(self, app, origins: Collection[str]) -> None:
        self.app = app
        self.cors = CORSMiddleware(app, allow_origins=list(origins), allow_methods=["GET"],
                                   allow_headers=["Authorization"], max_age=600)  # fmt: skip

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["path"].startswith(PREFIX):
            await self.cors(scope, receive, send)
        else:
            await self.app(scope, receive, send)


def _error(status: int) -> JSONResponse:
    headers = {"cache-control": "no-store"}
    if status == 401:
        headers["www-authenticate"] = f'Bearer realm="{SERVER_NAME}"'
    return JSONResponse({"error": REASONS[status]}, status_code=status, headers=headers)


def _version(
    session: Session, app_id: str, version: int | None
) -> tuple[AppDefinition | None, int | None]:
    """(그 판, 켠 판 번호). version이 없으면 켠 판, 켠 판도 없으면 가장 새 판."""
    current = app_registry.current(session, app_id)
    enabled = current.version if current else None
    if version is None:
        if current is not None:
            return current, enabled
        row = (
            session.query(AppDefinitionRow)
            .filter_by(app_id=app_id)
            .order_by(AppDefinitionRow.version.desc())
            .first()
        )
    else:
        row = session.get(AppDefinitionRow, (app_id, version))
    return (AppDefinition.model_validate(row.body) if row else None), enabled


def attach(app: FastAPI, factory: Callable[[], Session], *, clock: Callable[[], datetime],
           root: Callable[[], Path | None], origins: Collection[str], rate: int = RATE) -> None:  # fmt: skip
    limits = Limiter(rate)
    search = next(t for t in item_tools(factory, attribution=source_attribution)
                  if t.name == "search_chunks").handler  # fmt: skip

    def who(request: Request, app_id: str) -> tuple[int, str | None]:
        address = f"from:{request.client.host if request.client else '?'}"
        if limits.full(address):
            return 429, None
        token = bearer(request.headers)
        with factory() as s:
            person = people.resolve(s, token, at=clock()) if token else None
            s.commit()
            if person is None:
                limits.hit(address)
                return 401, None
            if not app_registry.roles_of(s, app_id, person):
                limits.hit(address)
                return 403, person
        return (429, person) if limits.hit(person) else (200, person)

    @app.get(PREFIX + "apps/{app_id}/dashboard")
    def get_dashboard(request: Request, app_id: str, version: int | None = None):
        status, _ = who(request, app_id)
        if status != 200:
            return _error(status)
        with factory() as s:
            definition, enabled = _version(s, app_id, version)
            if definition is None:
                return _error(404)
            body = dashboard.build(s, definition, now=clock(), root=root())
        body |= {"enabled_version": enabled, "preview": definition.version != enabled}
        return JSONResponse(body, headers={"cache-control": "no-store"})

    @app.get(PREFIX + "apps/{app_id}/search")
    def get_search(request: Request, app_id: str, q: str = "", version: int | None = None):
        status, _ = who(request, app_id)
        if status != 200:
            return _error(status)
        if not q.split():
            return _error(400)
        with factory() as s:
            definition, _ = _version(s, app_id, version)
        if definition is None:
            return _error(404)
        hits: list[dict] = []
        credits: dict[str, dict] = {}
        for use in definition.sources:  # 이 앱이 읽는 출처 안에서만 찾는다
            got = search(query=q, source=use.id, limit=SEARCH_LIMIT)
            hits.extend(got.get("hits", []))
            for c in got.get("attribution", []) or []:
                credits[c.get("source", "")] = c
        for h in hits:  # 출처가 준 javascript: 같은 주소는 내지 않는다
            url = h.get("url") or ""
            h["url"] = url if url.lower().startswith(("http://", "https://")) else None
        return JSONResponse({"hits": hits[:SEARCH_LIMIT], "attribution": list(credits.values())},
                            headers={"cache-control": "no-store"})  # fmt: skip
