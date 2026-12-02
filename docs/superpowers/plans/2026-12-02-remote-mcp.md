# 원격 MCP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 배포한 마루의 `/mcp`에 앱 소유자·관리자(와 운영자가 허락한 사람)가 링크 토큰으로 붙어, 로컬 MCP와 같은 도구를 같은 게이트웨이 규칙으로 쓴다. 공고 글에는 출처와 이용 조건이 붙는다.

**Architecture:**
- 웹 앱(FastAPI)에 SDK의 Streamable HTTP 끝점을 경로 하나로 붙인다. 앞에 ASGI 검사(토큰, 자격, 한도)를 둔다.
- 도구는 `ctx.headers`의 토큰으로 사람을 다시 확인하고, 그 사람의 게이트웨이 세션(`remote:<클라이언트>`)으로 부른다.
- 출처 표기는 `item_tools`에 주입하는 `attribution` 함수로 단다. 출처 지식은 조립하는 `agent.py`가 준다(층 경계).

**Tech Stack:** FastAPI/Starlette, MCP Python SDK(`MCPServer.streamable_http_app`, `Context`), SQLAlchemy, pytest(httpx ASGI 전송).

**Spec:** `docs/superpowers/specs/2026-12-02-remote-mcp-design.md`

## Global Constraints

- 시험은 `uv run --extra web --extra mcp python -m pytest`로 돌린다.
- 토큰은 기록·오류 글·로그에 남기지 않는다.
- 공통·엔진 층에는 도메인 낱말을 쓰지 않고 위층을 읽지 않는다(`tests/test_layers.py`). `web/mcp_http.py`는 앱 층이다.
- `NOTICEDELTA_MCP_HTTP`가 꺼져 있으면 `/mcp`는 없다(404).
- `data/dev.db`를 열지 않는다.

## Review Focus

1. 토큰이 비거나 틀리거나 `Bearer ` 없이 온 요청은 도구까지 가지 않고 401이다. `test_mcp_http_rejects_missing_and_wrong_tokens`
2. 관리자에서 빠진 사람은 403이다(목록 도구와 같은 `removed_at` 규칙). `test_mcp_http_removed_member_is_forbidden`
3. 앞단을 지난 뒤에도 도구가 토큰을 다시 확인한다. 헤더를 바꿔 끼운 다른 세션으로 불리지 않는다. `test_remote_tool_resolves_the_caller_each_call`
4. 한도를 넘으면 429이고, 다른 사람의 한도는 따로 센다. `test_mcp_http_rate_limit_is_per_person`
5. 공고 글을 돌려주는 세 도구에 출처 표기가 있다. `test_item_tools_attach_attribution`

---

### Task 1: 출처 표기

**Files:** Modify `src/noticedelta/item_tools.py`, `src/noticedelta/agent.py`; Test `tests/test_tools.py`, `tests/test_person_tools.py`

**Interfaces:**
- `item_tools(..., attribution: Callable[[str], dict] | None = None)`
- `search_chunks` 결과에 `attribution: list[dict]`(걸린 출처마다 하나), hit마다 `source`
- `get_item`과 `get_change` 결과에 `attribution: list[dict]`
- `agent.source_attribution(source_id) -> {"source", "title", "license", "how"}`(CATALOG의 `terms.license`, 없으면 "출처의 이용 조건을 따른다")

- [ ] 시험: `test_item_tools_attach_attribution`(세 도구, fixture의 bizinfo), `test_source_attribution_reads_the_catalog`(bizinfo license가 "공공누리"로 시작한다).
- [ ] 실패를 확인하고, 구현하고, 통과시키고, 커밋한다.

### Task 2: `/mcp` 원격 끝점

**Files:** Create `src/noticedelta/web/mcp_http.py`; Modify `src/noticedelta/web/app.py`(`create_app(mcp: bool = False, mcp_allow: Collection[str] = ())`), `scripts/web.py`, `tests/test_layers.py`(층 표에 `web.mcp_http`가 웹에 들어가는지 확인); Test `tests/test_mcp_http.py`

**Interfaces:**
- `mcp_http.bearer(headers) -> str | None`
- `mcp_http.eligible(session, person_id, allow) -> bool`
- `mcp_http.Guard(app, factory, *, allow, rate=120, clock)`: ASGI 검사
- `mcp_http.build_remote_server(gate, factory, *, allow, clock) -> MCPServer`
- `mcp_http.attach(fastapi_app, gate, factory, *, allow, clock) -> None`: 경로를 더하고 수명 주기를 묶는다

- [ ] 시험(httpx `ASGITransport`로 initialize → `notifications/initialized` → `tools/list`·`tools/call`, `json_response=True`):
  - Review Focus의 넷
  - `test_owner_connects_and_lists_tools`
  - `test_allow_list_lets_a_person_without_apps_in`
  - `test_remote_session_is_named_and_reused`
  - `test_mcp_is_off_by_default`
- [ ] 실패를 확인하고, 구현하고, 통과시키고, 전체 시험을 돌리고, 커밋한다.

### Task 3: 문서와 손 확인

**Files:** Modify `docs/mcp.md`, `docs/deploy.md`, `.env.example`, `docs/ax-review.md`

- [ ] 데모 서버를 `NOTICEDELTA_MCP_HTTP=1`로 띄우고, MCP 클라이언트(`streamablehttp_client`)로 데모 링크를 써서 붙는다. `list_apps`, `search_chunks`, `get_action`을 불러 본다.
- [ ] 문서를 쓴다.
  - 원격 접속(명령 `claude mcp add --transport http maru https://<주소>/mcp --header "Authorization: Bearer <토큰>"`), 자격, 한도
  - 환경 변수 둘(`.env.example`은 윗줄 설명)
  - 평가 문서에 고친 것을 표시한다
- [ ] ruff와 전체 시험을 돌리고 커밋한다.
