"""원격 MCP: 웹 앱의 /mcp에 Streamable HTTP로 붙인다 (docs/superpowers/specs/2026-12-02-remote-mcp-design.md).

    create_app(..., mcp=True, mcp_allow={"<사람 id>"})   # scripts/web.py는 NOTICEDELTA_MCP_HTTP=1일 때

접속 자격은 앱 소유자·관리자(빠지지 않은 멤버)와 운영자가 허락한 사람(NOTICEDELTA_MCP_ALLOW)이다.
요청마다 두 번 확인한다.
- 앞단(Guard): 토큰이 없거나 틀리면 401, 자격이 없으면 403, 한도를 넘으면 429. 도구까지 가지 않는다.
- 도구: 헤더는 클라이언트가 준 값이라, 도구를 부를 때 토큰으로 사람을 다시 찾는다.
  그 사람의 게이트웨이 세션(앱 APP, 에이전트 remote)으로 부르므로, 다시 접속해도 오염 표시(A·B·C)가
  남는다. 세션 열쇠에 클라이언트가 고르는 값(헤더)을 넣지 않는다: 넣으면 이름만 바꿔 깨끗한 세션을 얻는다.
토큰은 기록에도 오류 글에도 남기지 않는다.
"""

from __future__ import annotations

import inspect
import json
import time
from collections import defaultdict, deque
from collections.abc import Callable, Collection, Mapping
from contextlib import asynccontextmanager
from datetime import datetime

import anyio
import sqlalchemy as sa
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from sqlalchemy.orm import Session
from starlette.routing import Route

from noticedelta import people
from noticedelta.agent import SERVER_INSTRUCTIONS, SERVER_NAME
from noticedelta.db.models import AppMemberRow
from noticedelta.grants import APP
from noticedelta.mcp_adapter import GATEWAY_NOTE, _shown
from noticedelta.tool_gateway import SessionClosed, ToolGateway
from noticedelta.tooling import Tool
from noticedelta.web import brand

PATH = "/mcp"
RATE = 120  # 사람마다 1분에. 인증에 실패한 요청은 보낸 주소마다 같은 수로 센다
AGENT = "remote"  # 원격 세션의 에이전트 이름(고정)
REMOTE_NOTE = """
- 원격 접속이다. 파일은 file_base64나 text로 준다(서버의 경로는 읽지 않는다). 사람마다 1분에 {rate}번까지 부른다.
- 결과의 attribution에 출처와 이용 조건이 있다. 공고 글을 쓸 때는 발췌를 고치지 말고 출처를 함께 밝힌다."""


def bearer(headers: Mapping[str, str]) -> str | None:
    """Authorization: Bearer <토큰>의 토큰. 없거나 모양이 다르면 None."""
    value = headers.get("authorization") or ""
    kind, _, token = value.partition(" ")
    return token.strip() or None if kind.lower() == "bearer" else None


def eligible(session: Session, person_id: str, allow: Collection[str]) -> bool:
    """앱 소유자·관리자(빠지지 않은 멤버)이거나 운영자가 허락한 사람."""
    if person_id in allow:
        return True
    return (
        session.scalar(
            sa.select(sa.func.count()).where(
                AppMemberRow.person_id == person_id, AppMemberRow.removed_at.is_(None)
            )
        )
        > 0
    )


def caller(factory: Callable[[], Session], headers: Mapping[str, str], *, allow: Collection[str],
           clock: Callable[[], datetime]) -> tuple[int, str | None]:  # fmt: skip
    """(HTTP 상태, 사람 id). 200이면 쓸 수 있다."""
    token = bearer(headers)
    if token is None:
        return 401, None
    with factory() as s:
        person = people.resolve(s, token, at=clock())
        s.commit()  # 마지막 사용 시각
        if person is None:
            return 401, None
        return (200, person) if eligible(s, person, allow) else (403, person)


REASONS = {
    401: "내 링크 토큰을 Authorization: Bearer <토큰>으로 준다",
    403: f"이 연결은 {brand.PLATFORM_NAME}에 앱을 가진 사람(소유자·관리자)과 운영자가 허락한 사람만 쓴다",
    429: "1분에 부를 수 있는 수를 넘었다. 잠시 뒤에 다시 부른다",
}


class Guard:
    """ASGI 앞단: 토큰, 자격, 한도를 본 뒤에만 MCP로 넘긴다."""

    def __init__(self, app, factory: Callable[[], Session], *, allow: Collection[str],
                 clock: Callable[[], datetime], rate: int = RATE) -> None:  # fmt: skip
        self.app, self.factory, self.allow, self.clock, self.rate = app, factory, allow, clock, rate
        self.calls: dict[str, deque[float]] = defaultdict(deque)

    def _over(self, key: str) -> bool:
        now, seen = time.monotonic(), self.calls[key]
        while seen and now - seen[0] > 60:
            seen.popleft()
        if len(seen) >= self.rate:
            return True
        seen.append(now)
        return False

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        address = f"from:{(scope.get('client') or ('?',))[0]}"
        if len(self.calls[address]) >= self.rate and self._over(address):  # 틀린 토큰을 마구 보내면
            await _refuse(send, 429)
            return
        # DB를 이벤트 루프 밖(스레드)에서 본다: SQLite 쓰기 잠금을 기다리는 동안 웹 전체가 멈추지 않게
        status, person = await anyio.to_thread.run_sync(
            lambda: caller(self.factory, headers, allow=self.allow, clock=self.clock)
        )
        if status in (401, 403):
            self._over(address)  # 실패는 보낸 주소마다 센다
        elif self._over(person):
            status = 429
        if status != 200:
            await _refuse(send, status)
            return
        await self.app(scope, receive, send)


async def _refuse(send, status: int) -> None:
    body = json.dumps({"error": REASONS[status]}, ensure_ascii=False).encode()
    headers = [(b"content-type", b"application/json; charset=utf-8")]
    if status == 401:
        headers.append((b"www-authenticate", f'Bearer realm="{SERVER_NAME}"'.encode()))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def remote_call(gate: ToolGateway, factory: Callable[[], Session], tool: Tool, *,
                allow: Collection[str], clock: Callable[[], datetime]) -> Callable[..., dict]:  # fmt: skip
    """도구 하나: 부를 때마다 토큰으로 사람을 다시 찾고, 그 사람의 원격 세션으로 게이트웨이를 지난다."""

    def call(ctx: Context, **arguments) -> dict:
        headers = {k.lower(): v for k, v in (ctx.headers or {}).items()}
        status, person = caller(factory, headers, allow=allow, clock=clock)
        if status != 200:
            return {"blocked": {"step": "auth", "reason": REASONS[status]}}
        with factory() as db:
            sid = gate.open_session(db, app_id=APP.id, agent=AGENT, person_id=person,
                                    now=clock()).id  # fmt: skip
            db.commit()
        with factory() as db:
            try:
                return gate.call(db, sid, tool.name, arguments, now=clock())
            except SessionClosed as e:  # 사람이 세션을 닫았다: 다시 부르면 새 세션이 열린다
                return {"blocked": {"step": "session", "reason": str(e)}}

    sig, ann = _shown(tool)
    ctx_param = inspect.Parameter("ctx", inspect.Parameter.KEYWORD_ONLY, annotation=Context)
    params = [p.replace(kind=inspect.Parameter.KEYWORD_ONLY) for p in sig.parameters.values()]
    call.__name__ = tool.name
    call.__doc__ = tool.handler.__doc__ or tool.description
    call.__signature__ = sig.replace(parameters=[*params, ctx_param])
    call.__annotations__ = {**ann, "ctx": Context}
    return call


def build_remote_server(gate: ToolGateway, factory: Callable[[], Session], *,
                        allow: Collection[str], clock: Callable[[], datetime],
                        rate: int = RATE) -> MCPServer:  # fmt: skip
    server = MCPServer(
        SERVER_NAME, instructions=SERVER_INSTRUCTIONS + GATEWAY_NOTE + REMOTE_NOTE.format(rate=rate)
    )
    for tool in gate.tools.values():
        server.add_tool(
            remote_call(gate, factory, tool, allow=allow, clock=clock),
            name=tool.name,
            description=tool.description,
            annotations=ToolAnnotations(read_only_hint=tool.effect == "none"),
            meta={"capabilities": sorted(tool.capabilities), "effect": tool.effect},
        )
    return server


def attach(app, gate: ToolGateway, factory: Callable[[], Session], *, allow: Collection[str],
           clock: Callable[[], datetime], rate: int = RATE) -> None:  # fmt: skip
    """웹 앱(FastAPI)에 /mcp를 더하고, MCP 세션 관리자를 웹 앱의 수명 주기에 묶는다.

    DNS 리바인딩 보호는 끈다: 모든 요청이 토큰 인증을 지나므로 리바인딩으로 얻을 것이 없고,
    켜 두면 Caddy 뒤의 도메인 Host가 막힌다(docs/superpowers/specs/2026-12-02-remote-mcp-design.md).
    """
    server = build_remote_server(gate, factory, allow=allow, clock=clock, rate=rate)
    inner = server.streamable_http_app(
        streamable_http_path=PATH,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    endpoint = next(r.endpoint for r in inner.routes if getattr(r, "path", None) == PATH)
    app.router.routes.append(Route(PATH, endpoint=Guard(endpoint, factory, allow=allow,
                                                        clock=clock, rate=rate)))  # fmt: skip
    outer = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(a):
        async with inner.router.lifespan_context(inner), outer(a) as state:
            yield state

    app.router.lifespan_context = lifespan
