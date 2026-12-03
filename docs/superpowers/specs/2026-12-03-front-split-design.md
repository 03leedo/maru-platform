# 프론트 전부 떼어 내기: 콘솔, 앱의 앞문, 지원사업 화면 (2026-12-03)

| 항목 | 내용 |
|---|---|
| 상태 | 설계 초안. 사용자가 "전부 옮기기"를 골랐다(2026-12-03). |
| 앞선 일 | 소개 홈과 대시보드는 이미 `web/`로 뗐다([home-dashboard 설계](2026-12-03-home-dashboard-design.md), PR #95·#96). |
| 관계 | [방향 문서](2026-12-02-platform-direction-design.md) 3장(앱 API)과 12장 순서 1번(앱 API)을 이 일로 함께 만든다. 러너 v0는 이 API 위에 선다. |

## 1. 왜

- 사용자가 프론트를 모두 떼고 싶어 한다. 화면은 Vercel, VM은 API·수집·MCP만 맡는다.
- **토큰이 주소 경로에 있다.** 지금 화면은 `/p/<토큰>/...`라서 토큰이 서버 접근 기록, 프록시 기록, 브라우저 방문 기록, 다른 사이트로 갈 때의 Referer에 남는다. 대시보드에서 쓴 방식(# 뒤 → 이 탭의 sessionStorage → `Authorization: Bearer`)으로 바꾸면 이 길이 모두 닫힌다.
- 같은 JSON API가 [방향 문서](2026-12-02-platform-direction-design.md)의 "앱 API"가 된다. ② 화면만 직접 만드는 사람도 같은 길을 쓴다.

## 2. 목표와 하지 않을 것

**목표**
- 지금 백엔드가 그리는 화면을 모두 `web/`(Next.js 정적 내보내기)로 옮긴다. 생김새(안 5b)와 문구는 그대로 둔다.
- 화면이 쓰는 읽기·쓰기를 모두 `/api/` 아래 JSON으로 낸다. 토큰은 `Authorization: Bearer`로만 받는다.
- 옛 `/p/<토큰>/...` 주소(즐겨찾기)는 프론트의 같은 화면으로 보낸다.
- 다 옮긴 뒤 백엔드의 Jinja 화면을 지운다(두 벌을 같이 고치지 않게).

**하지 않을 것**
- 화면 기능을 새로 늘리지 않는다. 옮기기만 한다(늘리는 일은 옮긴 뒤 따로).
- 로그인·계정 체계를 새로 만들지 않는다. 링크 토큰이 그대로 신원이다.
- 백엔드에 남는 것: `/metrics`, `/mcp`, `/api/`, `/p/<토큰>/calendar.ics`(달력 앱은 주소로만 구독하므로 경로 토큰을 그대로 둔다), 옛 주소 넘기기.

**실패로 칠 것** (돌아가도 이러면 실패)
- 토큰이 응답 본문, 서버 기록, 프론트 서버(Vercel) 요청 어디에든 남는다.
- 다른 출처의 페이지가 사용자 브라우저를 시켜 쓰기를 할 수 있다(CSRF).
- 옮긴 뒤 한 화면이라도 지금보다 할 수 있는 일이 줄었다.

## 3. 검토한 방안

| 방안 | 좋은 점 | 대가 | 고름 |
|---|---|---|---|
| **전부 JSON API + React** | 화면이 한 곳. 토큰이 경로에서 빠진다. API가 앱 API가 된다 | PR 4개쯤. 화면 약 20개를 다시 짠다 | **고름(사용자)** |
| 읽는 화면만 옮기기 | 빠르다 | 쓰기는 백엔드 화면에 남아 두 곳을 오간다. 토큰이 계속 경로에 있다 | 안 고름 |
| 백엔드 화면을 iframe으로 싣기 | 거의 안 고친다 | 떼어 낸 것이 아니다. 토큰 문제가 그대로다 | 안 고름 |

## 4. 인증과 쓰기 보호

- **받는 법**: 모든 `/api/me/...`, `/api/console/...`는 `Authorization: Bearer <링크 토큰>`만 받는다. 쿠키는 쓰지 않는다.
- **CSRF**: 쿠키가 없으니 다른 사이트가 사용자 대신 요청해도 신원이 실리지 않는다. 쓰기는 JSON 본문(`Content-Type: application/json`)이나 파일 올리기(`multipart/form-data` + Bearer)만 받는다. CORS는 프론트 출처에만 GET·POST·DELETE를 연다(지금 `ApiCors`를 넓힌다).
- **한도**: 대시보드 API의 한도(인증 실패는 주소마다, 성공은 사람마다)를 모든 `/api/`에 같이 쓴다. 쓰기는 사람마다 더 낮게 둔다(1분 30번).
- **프론트에서 토큰 다루기**: 대시보드와 같다. `#token=`으로 받으면 곧바로 지우고 sessionStorage에 둔다. 화면 사이를 오갈 때 주소에 토큰을 싣지 않는다. 다른 탭에서 열 때는 내 링크(`<프론트>/me#token=..`)를 다시 쓴다.
- **응답**: 모두 `Cache-Control: no-store`. 토큰은 응답에 다시 싣지 않는다.
- **새 링크 모양**: 처음 만들 때와 콘솔이 주는 링크는 `<프론트>/me#token=<토큰>`이다. 지금 화면에 보이는 "내 링크" 문구도 이 모양으로 바꾼다.
- **옛 주소**: 백엔드 `GET /p/<토큰>/<나머지>`는 `302 <프론트>/<나머지>#token=<토큰>`로 넘긴다. 첫 요청 한 번은 경로에 토큰이 남는다(이미 그렇게 저장된 즐겨찾기라 피할 수 없다). 넘기는 응답에는 `Referrer-Policy: no-referrer`를 붙인다.

## 5. 화면과 API 지도

화면은 프론트 주소, API는 백엔드 주소다. 🔒는 Bearer가 필요한 것이다.

**지원사업(구독자)**

| 지금 | 새 화면 | API |
|---|---|---|
| `/grants` 조건 입력 | `/grants` | `POST /api/profiles`(새 사람, 토큰을 한 번만 돌려준다) |
| `/p/<t>` 내 사업 | `/me` | 🔒 `GET /api/me/programs?group=` |
| `/p/<t>/edit` 조건 고치기 | `/me/edit` | 🔒 `GET/POST /api/me/profile` |
| `/p/<t>/delete` 지우기 | `/me/delete` | 🔒 `DELETE /api/me` |
| `/p/<t>/alerts`, `/alerts/<id>` | `/me/alerts`, `/me/alerts/<id>` | 🔒 `GET /api/me/alerts`, `GET /api/me/alerts/<id>` |
| `/programs/<id>` 사업 하나(공개) | `/programs?id=<id>` | `GET /api/programs/<id>` |
| `/privacy` | `/privacy` | 문구는 프론트에. 문의처만 `GET /api/site` |

**앱의 앞문**

| 지금 | 새 화면 | API |
|---|---|---|
| `/a/<앱>` 공개 앞문 | `/a?app=<앱>` | `GET /api/apps/<앱>/front` |
| `POST /a/<앱>/watch` | (같은 화면) | `POST /api/apps/<앱>/watch`(토큰이 없으면 새 사람을 만들어 한 번 돌려준다) |
| `/p/<t>/a/<앱>` 내가 지켜보는 것 | `/me/a?app=<앱>` | 🔒 `GET /api/me/apps/<앱>`, 🔒 `DELETE /api/me/apps/<앱>/watch/<항목>` |

**콘솔(앱 주인)**

| 지금 | 새 화면 | API |
|---|---|---|
| `/console`(링크 붙여 넣기) | `/console`의 토큰 칸 | 없음(프론트에서 토큰만 꺼낸다) |
| `/p/<t>/console` 홈 | `/console` | 🔒 `GET /api/console` |
| `/p/<t>/approvals`, 결정 | `/console/approvals` | 🔒 `GET /api/console/approvals`, 🔒 `POST /api/console/approvals/<id>` |
| 세션 닫기 | (승인함 안) | 🔒 `POST /api/console/sessions/<id>/close` |
| `/p/<t>/apps`, `/apps/<앱>` | `/console/apps`, `/console/app?app=<앱>` | 🔒 `GET /api/console/apps`, 🔒 `GET /api/console/apps/<앱>?a=&b=` |
| `/p/<t>/sources`, 올리기, 거두기 | `/console/sources` | 🔒 `GET /api/console/sources`, 🔒 `POST .../sources/<id>/drop`(파일), 🔒 `POST .../drops/<id>/withdraw` |
| `/p/<t>/manage`, 초대 만들기 | `/console/manage` | 🔒 `GET /api/console/manage`, 🔒 `POST .../manage/invite` |
| `/invite/<code>`, 받기 | `/invite?code=<code>` | `GET /api/invites/<code>`, 🔒 `POST /api/invites/<code>` |
| `/p/<t>/managers`, 거두기 | `/console/managers` | 🔒 `GET /api/console/managers`, 🔒 `POST .../managers/<앱>/<사람>/revoke` |

- 정적 내보내기에는 동적 경로가 없으므로 `?app=` 같은 쿼리로 받는다(쿼리에는 토큰을 넣지 않는다).
- 응답 모양은 지금 템플릿에 넘기는 값을 그대로 JSON으로 바꾼다(`console.py`의 계산 함수는 그대로 쓴다). 날짜는 ISO 문자열, 금액은 숫자.

## 6. 만드는 순서 (PR마다 검토·머지)

| PR | 무엇 | 끝났다는 것 |
|---|---|---|
| A | API 바탕(`/api/` 인증·한도·CORS 넓히기, 오류 모양) + **콘솔 읽기**(홈, 앱 목록·상세, 출처, 관리, 관리자 보기) | 콘솔의 모든 읽는 화면이 프론트에서 실제 API로 뜬다 |
| B | **콘솔 쓰기**(승인·세션 닫기, 파일 올리기·거두기, 초대 만들기·받기, 관리자 거두기) | 지금 콘솔로 하던 일을 프론트에서 다 한다 |
| C | **앱의 앞문**(공개 앞문, 지켜보기, 내 지켜보기) | 데모 앱 둘의 앞문이 프론트에서 돈다 |
| D | **지원사업**(조건 입력, 내 사업, 고치기, 알림·근거, 지우기, 사업 하나) + 옛 주소 넘기기 + Jinja 화면 지우기 | 백엔드에는 2장의 "남는 것"만 남는다 |

- 각 PR에서 백엔드 API는 TDD(인증, 멤버 범위, 남의 것 못 봄, 토큰 안 실림, 한도)로, 프론트는 `node --test`(순수 함수)와 빌드, 그리고 로컬 데모 백엔드에 붙여 브라우저로 확인한다.
- D 전까지는 Jinja 화면을 그대로 둔다. `NOTICEDELTA_FRONT_URL`이 있을 때만 옛 주소를 넘긴다. 그래서 중간에 멈춰도 지금처럼 돈다.
- 데모: `scripts/web.py --demo`가 프론트 주소를 받으면 데모 콘솔 링크를 `<프론트>/console#token=demo-console`로 찍는다.

## 7. 빌더에게 맡기는 것

- 화면 조각을 나누는 방법(컴포넌트 구조), 표와 카드의 세부 배치. 지금 Jinja 화면과 같아 보이면 된다.
- API 응답 필드 이름(5장의 경로와 4장의 규칙만 지킨다).
- 오류 문구. 대시보드처럼 무엇이 틀렸고 어떻게 하면 되는지 적는다.

## 8. 열린 것

| 질문 | 초안 | 정할 때 |
|---|---|---|
| 프론트 주소가 없을 때(로컬 데모만) 어떻게 보나 | `npm run dev`와 데모 백엔드를 같이 띄운다(지금 `maru-api-demo` + `maru-web`) | D |
| 달력 구독 주소의 토큰 | 경로에 둔다(달력 앱이 헤더를 못 보낸다). 대신 달력 전용 토큰으로 나누는 일은 나중에 | D 뒤 |
