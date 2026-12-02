# 원격 MCP 설계 (2026-12-02)

## 왜

AX 평가([docs/ax-review.md](../../ax-review.md))의 "막힌 것 2"를 푼다. 지금 MCP는 stdio로만 돌고 DB를 직접 연다. 그래서 마루를 서버에 배포하면 에이전트(사용자와 함께 앱을 만드는 Claude)가 붙을 길이 없다. 사용자가 고른 다음 일이다(2026-12-02).

## 정한 것

- **접속 범위는 앱 소유자와 관리자다** (사용자, 2026-12-02).
  - 마루에 앱을 가진 사람(앱 멤버이고 `removed_at`이 비어 있음)만 붙는다.
  - 출처 약관 때문에 범위를 좁혔다. K-Startup 약관 14조 ②는 사전 승낙 없는 복제·제공을 금지한다.
- **처음 들어오는 길은 운영자가 연다** (제 판단). 앱이 아직 없는 사람은 첫 앱을 원격으로 만들 수 없다. 그래서 서버 설정 `NOTICEDELTA_MCP_ALLOW`(사람 id를 쉼표로 이음)에 적힌 사람도 붙게 한다.

## 목표 · 하지 않는 것

**목표**
- 에이전트가 `https://<마루 주소>/mcp`에 내 링크 토큰으로 붙어, 로컬 MCP와 같은 도구를 같은 게이트웨이 규칙으로 쓴다.
- 결과에 공고 글이 담기면 출처와 이용 조건을 함께 준다.

**하지 않는 것**
- OAuth 같은 새 계정 체계(링크 토큰을 그대로 쓴다)
- 공개 접속(익명)
- 서버 쪽 파일 경로 읽기(`--files`). 원격에서는 `file_base64`나 `text`로만 받는다.
- 앱 정의별로 도구를 골라 보이기(로컬과 같다)

## 접근

| 안 | 장점 | 단점 |
|---|---|---|
| **웹 앱 안 `/mcp`에 Streamable HTTP로 붙이기 (고름)** | 새 서비스와 포트가 없다. Caddy와 k3s 설정을 그대로 쓴다. 웹과 같은 게이트웨이와 DB를 쓴다. | 웹 프로세스가 MCP 연결도 맡는다. |
| 따로 띄우는 MCP 서비스 | 웹과 나뉜다. | 서비스, 포트, systemd, Caddy 경로가 하나씩 는다. |
| SSE 전송 | 오래된 클라이언트도 붙는다. | 규격에서 물러나는 중이다. |

## 만들 것

- **`web/mcp_http.py`**(앱 층): MCP 서버를 만든다.
  - 이름과 안내문은 `agent.SERVER_NAME`과 `SERVER_INSTRUCTIONS`에 원격 안내 한 줄을 더해 쓴다.
  - 도구마다 `ctx: Context`를 받아 다음 순서로 처리한다.
    1. `ctx.headers`의 `Authorization: Bearer <토큰>`을 `people.resolve`로 사람으로 바꾼다.
    2. 접속 자격(앱 멤버 또는 `NOTICEDELTA_MCP_ALLOW`)을 본다.
    3. `gate.open_session(app=APP.id, agent="remote", person=…)`으로 세션을 잇는다.
    4. `gate.call`을 부른다.
  - 에이전트 이름은 `remote`로 고정한다. 리뷰 반영: 클라이언트가 고르는 헤더를 세션 열쇠에 넣으면 이름만 바꿔 오염 표시가 빈 세션을 얻는다.
  - 다시 접속해도 같은 세션이 이어지므로 오염 표시(A·B·C)가 남는다.
- **`create_app(mcp=True)`**: 웹 앱에 `/mcp`를 붙이고, 세션 관리자의 수명 주기를 FastAPI `lifespan`에 묶는다. `scripts/web.py`는 `NOTICEDELTA_MCP_HTTP=1`일 때 켠다(기본은 꺼짐).
- **HTTP 앞단의 검사**(ASGI 미들웨어): 도구까지 가기 전에 막는다.
  - 토큰이 없거나 틀리면 401(`WWW-Authenticate: Bearer`), 자격이 없으면 403이다.
  - 사람마다 1분에 120번을 넘기면 429다.
  - 토큰은 기록에 남기지 않는다.
  - DNS 리바인딩 보호는 끈다. 모든 요청이 토큰 인증을 거치므로 리바인딩으로 얻을 것이 없고, 켜 두면 Caddy 뒤의 도메인 Host가 막힌다.
- **출처 표기**: 공고 글을 돌려주는 도구(`search_chunks`, `get_item`, `get_change`)의 결과에 `attribution`을 단다.
  - 내용은 출처 이름과 이용 조건(출처 한 장의 `terms.license`), 그리고 "원문은 url에서 확인. 발췌를 고치지 말고 출처를 함께 밝힌다"는 문장이다.
  - 로컬 MCP에도 같이 붙는다.
- **문서**: `docs/mcp.md`에 원격 접속 절을 쓴다(Claude Code에 붙이는 명령, 자격, 한도). `docs/deploy.md`와 `.env.example`에는 `NOTICEDELTA_MCP_HTTP`와 `NOTICEDELTA_MCP_ALLOW`를 더한다.

## 제 판단으로 정한 것 (틀리면 드는 값)

- 첫 앱을 위해 운영자가 허락 목록을 둔다. 사람 id를 알아내는 손이 한 번 든다.
- DNS 리바인딩 보호를 끈다. 토큰이 새면 보호가 있어도 같으므로 잃는 것이 없다.
- 한도는 메모리 안에서 센다(프로세스 하나). 여러 대로 늘리면 DB나 Redis로 옮겨야 한다.
- 원격의 클라이언트 이름은 `remote:` 앞붙이로 로컬 세션과 나눈다.

## 시험

- `/mcp` 접속
  - 토큰이 없으면 401, 틀린 토큰도 401이다.
  - 앱이 없는 사람은 403이고, 허락 목록에 있으면 붙는다.
  - 앱 소유자는 initialize → tools/list → tools/call(`list_apps`)이 된다.
  - 관리자에서 빠진 사람은 403이다.
- 게이트웨이 세션은 `remote:<클라이언트>`로 이어지고, 다시 부르면 같은 세션이다.
- 한도를 넘으면 429다.
- `search_chunks`·`get_item`·`get_change` 결과에 `attribution`이 있다.
- `NOTICEDELTA_MCP_HTTP`가 꺼져 있으면 `/mcp`는 404다.
