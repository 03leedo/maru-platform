# 프론트 분리와 대시보드 v0 계획

> 실행: superpowers:executing-plans(이 세션에서 직접). 설계: [2026-12-03-home-dashboard-design.md](../specs/2026-12-03-home-dashboard-design.md)

**목표**: 앱 정의에 대시보드 칸을 넣고, 읽기 전용 대시보드 API를 만들고, `web/`에 Next.js 프론트(소개 홈, 대시보드)를 만들어 Vercel에 올릴 수 있게 한다.

## 전체 제약

- 시험 명령: `uv run --extra web --extra mcp python -m pytest -q -p no:cacheprovider`
- 공통·엔진 층에 도메인 낱말을 쓰지 않는다(`tests/test_layers.py`). 대시보드 계산은 웹 층(`web/dashboard.py`)에 둔다.
- 코드의 문자열 상수에 플랫폼 이름을 직접 쓰지 않는다(`brand`).
- 토큰은 기록·오류 글·도구 결과에 남기지 않는다.

## 설계와 다르게 정한 것 (Ruling)

- **마감 블록의 필드 타입**: 앱 필드 타입에 `date`가 없고 `datetime`이 있다. 그래서 마감 블록은 `datetime` 필드를 받는다. 틀리면 드는 비용: 없다(규격 문서만 고친다).
- **`save_app` 결과의 대시보드 주소**: 토큰 없이 `<프론트>/dashboard#app=..&v=..`만 준다. 도구 결과에 토큰을 넣으면 대화 기록에 남기 때문이다.
  - 토큰이 붙은 주소는 콘솔의 "대시보드 열기"에만 둔다.
  - 프론트는 토큰이 없으면 내 링크를 한 번 붙여 넣게 한다.
  - 틀리면 드는 비용: 에이전트가 건넨 주소에서 한 번 더 붙여 넣는 수고.

## 작업

### 1. 대시보드 규격 (`appspec.py`)
- 블록 7종을 `type`으로 가르는 엄격 모델로 만든다(`DashboardSpec`, `AppDefinition.dashboard: DashboardSpec | None = None`).
- `_meaning_problems`에 검사를 더한다:
  - 필드가 있는지
  - deadlines는 datetime인지
  - watchers는 watchlist 앱에서만 쓰는지
  - 블록은 1~12개인지
- 시험(`tests/test_dashboard_spec.py`):
  - 모르는 칸 거절
  - 없는 필드
  - 날짜 아닌 필드
  - watchers 제한
  - `dashboard`가 없으면 `content_hash`가 그대로
  - 스키마에 블록 종류가 보이는지

### 2. 블록 데이터 (`web/dashboard.py`)
- `build(session, app, *, now, root) -> dict`
  - 블록마다 `{type, title, width, data}`를 만든다.
  - 범위는 이 앱의 출처 안 항목과 이 앱의 값뿐이다.
- 시험(`tests/test_dashboard.py`):
  - 다른 앱이나 출처가 섞이지 않는다.
  - 기간 경계가 맞다.
  - changes의 이전 값 → 새 값
  - deadlines 순서
  - metric 네 가지
  - 사람 단위 값은 숫자뿐이다.

### 3. API (`web/dashboard_api.py`, `create_app`에 연결)
- 두 길:
  - `GET /api/apps/{app}/dashboard?version=`
  - `GET /api/apps/{app}/search?q=&version=`
- 인증은 Bearer 링크 토큰, 권한은 앱 멤버만이다.
  - 401·403·404를 가른다.
  - 실패한 인증은 주소마다 세어 429로 막는다.
- CORS는 `front_origins`에 적힌 곳만, GET만, `Authorization` 헤더만 받는다.
- 시험(`tests/test_dashboard_api.py`)

### 4. 연결과 데모
- `create_app(front_url=, front_origins=)`, `scripts/web.py`가 환경 변수를 읽는다(`NOTICEDELTA_FRONT_URL`, `NOTICEDELTA_FRONT_ORIGINS`).
- front_url이 있으면:
  - 백엔드 `/`는 302로 프론트에 보낸다.
  - 콘솔 앱 상세에 "대시보드 열기"(토큰 포함)를 둔다.
  - `save_app` 결과에 `dashboard_url`(토큰 없음)을 넣는다.
- 데모 `watch-board`에 대시보드가 든 판을 넣는다. `scripts/export_dashboard_demo.py`로 `web/public/demo/dashboard.json`을 만든다. 시험으로 모양을 비교한다.
- 문서: app-spec.md(대시보드 장), deploy.md(Vercel 순서, 환경 변수), mcp.md, .env.example

### 5. 프론트 (`web/`, Next.js 정적 내보내기)
- `/`: 소개 홈을 옮기고 새 단락을 더한다.
- `/dashboard`:
  - 주소의 # 뒤에서 앱과 토큰을 읽고, 토큰은 주소에서 지운 뒤 sessionStorage에 둔다.
  - API를 부르고, 안 되면 데모 자료로 그린다.
  - 블록 7종, 미리 보기 띠, 빈 상태
- CI에 `npm ci && npm run build` 일을 더한다.
- 브라우저로 데모 자료, 로컬 API, 휴대폰 폭을 확인한다.

### 6. 마무리
- PR 두 개: 백엔드(1~4), 프론트(5)
- PR마다 리뷰(`code-review high --comment`) → 고침 → 요약 댓글 → CI → 머지 → 노션 기록
