"""읽기 전용 대시보드 API (docs/superpowers/specs/2026-12-03-home-dashboard-design.md).

    GET /api/apps/{app}/dashboard?version=<판>   정의와 블록 데이터(web/dashboard.build)
    GET /api/apps/{app}/search?q=<낱말>&version=   이 앱 출처 안의 조각 검색(search 블록)

인증은 Authorization: Bearer <내 링크 토큰>이고, 그 앱의 멤버(빠지지 않은 소유자·관리자)만 받는다.
없는 앱도 멤버가 아니면 403이다(앱이 있는지 알리지 않는다). 인증에 실패한 요청은 보낸 주소마다 세어
1분에 rate번을 넘으면 429로 막는다. 맞는 토큰은 주소 한도에 걸리지 않고(프록시 뒤에서 주소가 모두 같아도
멤버가 막히지 않게) 사람마다 같은 한도를 둔다.
CORS는 허락한 프론트 주소(front_origins)에서 /api/로 오는 GET·POST·DELETE만 받는다(쿠키를 쓰지 않으므로
다른 사이트가 사용자 대신 불러도 신원이 실리지 않는다). 토큰은 기록에도 응답에도 남기지 않는다.
한도(Guard)는 /api/ 전체가 함께 쓴다(콘솔 API도 같은 것을 받는다, web/console_api.py).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Collection, Iterable
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.middleware.cors import CORSMiddleware

from noticedelta import app_registry, app_search, people
from noticedelta.agent import SERVER_NAME, source_attribution
from noticedelta.appspec import AppDefinition
from noticedelta.db.models import AppDefinitionRow
from noticedelta.item_tools import item_tools
from noticedelta.web import dashboard
from noticedelta.web.mcp_http import bearer

PREFIX = "/api/"
RATE = 120  # 1분에
WRITE_RATE = 30  # 쓰기는 사람마다 1분에
SEARCH_LIMIT = 10
PUBLIC_APP_RATE = (
    600  # 공개 검색, 앱 하나에 1분에(프록시 뒤라 주소가 하나로 보여도 걸리는 전체 한도)
)
PUBLIC_ADDRESS_RATE = 240  # 공개 검색, 주소 하나가 1분에(거절도 센다. DB를 읽기 전에 본다)
MAX_QUERY = 200
REASONS = {
    413: "본문이 너무 크다",
    415: "쓰기는 JSON 본문(Content-Type: application/json)이나 파일 올리기로 보낸다",
    400: "찾을 낱말을 q에 적는다",
    401: "내 링크 토큰을 Authorization: Bearer <토큰>으로 준다",
    403: "이 앱의 소유자·관리자만 본다",
    404: "없는 판이다",
    429: "1분에 부를 수 있는 수를 넘었다. 잠시 뒤에 다시 부른다",
}


class Limiter:
    """1분 창 한도. 라우트가 스레드 풀에서 돌므로 잠금 안에서 센다. 빈 키는 지운다."""

    def __init__(self, rate: int) -> None:
        self.rate = rate
        self.calls: dict[str, deque[float]] = {}
        self.lock = threading.Lock()
        self.swept = time.monotonic()

    def _sweep(self, now: float) -> None:
        """1분에 한 번, 다시 오지 않은 키를 지운다(토큰 없는 공개 검색은 주소가 끝없이 늘 수 있다)."""
        if now - self.swept < 60:
            return
        self.swept = now
        for key in [k for k, seen in self.calls.items() if not seen or now - seen[-1] > 60]:
            del self.calls[key]

    def _count(self, key: str, now: float) -> int:
        seen = self.calls.get(key)
        if seen is None:
            return 0
        while seen and now - seen[0] > 60:
            seen.popleft()
        if not seen:
            del self.calls[key]
        return len(seen)

    def full(self, key: str) -> bool:
        with self.lock:
            return self._count(key, time.monotonic()) >= self.rate

    def hit(self, key: str) -> bool:
        """한 번 센다. 이미 찼으면 세지 않고 참."""
        with self.lock:
            now = time.monotonic()
            self._sweep(now)
            if self._count(key, now) >= self.rate:
                return True
            self.calls.setdefault(key, deque()).append(now)
            return False


class ApiCors:
    """/api/ 아래에만 CORS를 붙인다. 화면(콘솔 등)에는 붙이지 않는다."""

    def __init__(self, app, origins: Collection[str]) -> None:
        self.app = app
        self.cors = CORSMiddleware(app, allow_origins=list(origins),
                                   allow_methods=["GET", "POST", "DELETE"],
                                   allow_headers=["Authorization", "Content-Type"], max_age=600)  # fmt: skip

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["path"].startswith(PREFIX):
            await self.cors(scope, receive, send)
        else:
            await self.app(scope, receive, send)


def error(status: int, message: str | None = None, *,
          extra: dict[str, str] | None = None) -> JSONResponse:  # fmt: skip
    headers = {"cache-control": "no-store", **(extra or {})}
    if status == 401:
        headers["www-authenticate"] = f'Bearer realm="{SERVER_NAME}"'
    return JSONResponse({"error": message or REASONS[status]}, status_code=status, headers=headers)


_error = error


class Guard:
    """/api/의 신원과 한도. 인증에 실패한 요청은 보낸 주소마다, 맞는 토큰은 사람마다 센다."""

    def __init__(self, factory: Callable[[], Session], *, clock: Callable[[], datetime],
                 rate: int = RATE, write_rate: int = WRITE_RATE) -> None:  # fmt: skip
        self.factory = factory
        self.clock = clock
        self.limits = Limiter(rate)
        self.writes = Limiter(write_rate)

    def address(self, request: Request) -> str:
        return f"from:{request.client.host if request.client else '?'}"

    def check(self, request: Request, app_id: str | None = None, *,
              write: bool = False) -> tuple[int, str | None]:  # fmt: skip
        """(상태, 사람). app_id를 주면 그 앱의 멤버여야 한다(아니면 403, 주소 한도로 센다).
        write면 사람마다 쓰기 한도도 센다(읽기 한도와 따로)."""
        address = self.address(request)
        token = bearer(request.headers)
        if not token and self.limits.full(address):
            return 429, None
        with self.factory() as s:
            person = people.resolve(s, token, at=self.clock()) if token else None
            s.commit()
            if person is None:  # 틀린 토큰만 주소 한도로 센다
                return (429 if self.limits.hit(address) else 401), None
            if app_id is not None and not app_registry.roles_of(s, app_id, person):
                self.limits.hit(address)
                return 403, person
        if self.limits.hit(person) or (write and self.writes.hit(person)):
            return 429, person
        return 200, person


def merge_hits(results: Iterable[dict], terms: list[str], *, limit: int) -> dict:
    """출처마다 받은 검색 결과를 맞은 낱말 수로 다시 줄 세워 자른다. 남은 조각의 출처만 표시한다."""
    hits = [h for got in results for h in got.get("hits", [])]
    credits = {c.get("source", ""): c for got in results for c in got.get("attribution", []) or []}
    words = [t.lower() for t in terms]
    hits.sort(key=lambda h: -sum((h.get("text") or "").lower().count(w) for w in words))
    kept = hits[:limit]
    for h in kept:  # 출처가 준 javascript: 같은 주소는 내지 않는다
        url = h.get("url") or ""
        h["url"] = url if url.lower().startswith(("http://", "https://")) else None
    sources = {h.get("source") for h in kept}
    return {"hits": kept, "attribution": [c for k, c in credits.items() if k in sources]}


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
    if row is None or app_registry.is_agent(row.body):  # 에이전트 앱에는 대시보드가 없다
        return None, enabled
    return AppDefinition.model_validate(row.body), enabled


def _safe_urls(hits: list[dict]) -> list[dict]:
    for h in hits:  # 출처가 준 javascript: 같은 주소는 내지 않는다
        url = h.get("url") or ""
        h["url"] = url if url.lower().startswith(("http://", "https://")) else None
    return hits


def attach(app: FastAPI, factory: Callable[[], Session], *, clock: Callable[[], datetime],
           root: Callable[[], Path | None], origins: Collection[str], rate: int | None = None,
           guard: Guard | None = None,
           embedder_for: app_search.EmbedderFor | None = None) -> None:  # fmt: skip
    """guard를 주면 한도는 그 Guard의 것이다(rate를 함께 주면 무시될 것이므로 받지 않는다)."""
    if guard is not None and rate is not None:
        raise ValueError("guard를 주면 rate는 Guard를 만들 때 준다")
    guard = guard or Guard(factory, clock=clock, rate=RATE if rate is None else rate)
    search = next(t for t in item_tools(factory, attribution=source_attribution)
                  if t.name == "search_chunks").handler  # fmt: skip
    embedder_for = embedder_for or app_search.default_embedder_for()
    per_address: dict[int, Limiter] = {}
    per_app: dict[int, Limiter] = {}
    lock = threading.Lock()

    def limiter(table: dict[int, Limiter], n: int) -> Limiter:
        with lock:
            return table.setdefault(n, Limiter(n))

    def hybrid(definition: AppDefinition, q: str) -> dict:
        model = definition.search.embedding if definition.search else None
        embedder = embedder_for(model, definition.sensitivity == "sensitive") if model else None
        with factory() as s:
            body = app_search.hybrid_chunks(s, [u.id for u in definition.sources], q,
                                            embedder=embedder, limit=SEARCH_LIMIT,
                                            attribution=source_attribution)  # fmt: skip
        body["hits"] = _safe_urls(body["hits"])
        return body

    def who(request: Request, app_id: str) -> tuple[int, str | None]:
        return guard.check(request, app_id)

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

    @app.get(PREFIX + "public/apps/{app_id}/search")
    def get_public_search(request: Request, app_id: str, q: str = ""):
        """토큰 없는 검색(웹사이트용). 앱 관리자가 켠 판의 search.public만 따른다."""
        address = guard.address(request)
        if limiter(per_address, PUBLIC_ADDRESS_RATE).hit(f"*|{address}"):
            return _error(429)  # 아무 앱이나 마구 부르는 주소(거절될 요청도 센다)
        with factory() as s:
            definition = app_registry.current(s, app_id)  # 켠 판만(미리보기 판으로 공개되지 않게)
        public = definition.search.public if definition and definition.search else None
        if public is None or definition.sensitivity == "sensitive":
            return _error(404)
        origin = request.headers.get("origin", "")
        if origin not in public.origins:
            return _error(403, "이 앱이 허용한 사이트에서만 부를 수 있다")
        cors = {
            "vary": "Origin",
            "access-control-allow-origin": origin,
        }  # 사이트가 거절 이유를 읽게
        if not q.split() or len(q) > MAX_QUERY:
            return _error(400, extra=cors)
        mine, everyone = limiter(per_address, public.per_minute), limiter(per_app, PUBLIC_APP_RATE)
        key = f"{app_id}|{address}"
        with lock:  # 둘 다 여유가 있을 때만 둘 다 센다(한 주소의 거절이 앱 한도를 채우지 않게)
            if mine.full(key) or everyone.full(app_id):
                return _error(429, extra=cors)
            mine.hit(key)
            everyone.hit(app_id)
        body = hybrid(definition, q)
        hits = [{k: h.get(k) for k in ("title", "where", "text", "url", "source")}
                for h in body["hits"]]  # fmt: skip
        out = {"hits": hits, "vectors": body["vectors"], "attribution": body.get("attribution", [])}
        return JSONResponse(out, headers={"cache-control": "no-store", **cors})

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
        if definition.search is not None and definition.search.embedding:
            return JSONResponse(hybrid(definition, q), headers={"cache-control": "no-store"})
        # 이 앱이 읽는 출처 안에서만 찾는다
        results = [search(query=q, source=u.id, limit=SEARCH_LIMIT) for u in definition.sources]
        body = merge_hits(results, q.split(), limit=SEARCH_LIMIT)
        return JSONResponse(body, headers={"cache-control": "no-store"})
