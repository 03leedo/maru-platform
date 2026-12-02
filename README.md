# 마루(Maru)와 NoticeDelta

**마루**는 공공 출처의 문서를 모아 두고, 앱과 AI 에이전트가 함께 쓰는 부품을 주는 플랫폼이다. 부품이 맡는 일은 다음과 같다.

- 6시간마다 수집하고 판마다 기록한다.
- HWP·HWPX·PDF를 격리 파서로 읽는다.
- 문단·표 칸 단위로 판을 비교한다.
- 인용 위치가 붙은 조각을 검색한다.
- 밖으로 나가는 일은 사람이 승인한다.
- 개인정보는 금고에 둔다.
- 모든 실행을 기록하고 다시 돌려 본다.

앱은 코드가 아니라 **설정 한 장(앱 정의)**이다. 어떤 출처를 읽고, 무엇을 뽑고, 누구에게 언제 알릴지를 적는다. 켜기 전에는 지난 기록으로 미리 돌려 본다.

앞으로의 방향은 **민감한 자료도 안심하고 맡기는 RAG 부품**이다. 공공 문서는 마루가 모아 모든 앱이 같이 쓴다. 앱 전용 문서는 앱 쪽 러너가 맡고, 민감정보는 기관 밖으로 내보내지 않는다. 자세한 내용은 [사용 목적과 자료 배치](docs/superpowers/specs/2026-12-02-platform-direction-design.md)에 있다. 아직 만들지 않은 방향이다.

**NoticeDelta**는 마루 위의 첫 앱이다. 정부 지원사업 공고가 정정되면 "내 자격·마감·금액이 어떻게 바뀌었는지"만 골라 알린다. 바뀐 문단에 걸린 필드만 다시 추출하고, 판정이 실제로 달라진 사람에게만 근거를 붙여 보낸다.

플랫폼 이름은 `src/noticedelta/web/brand.py` 한 곳에만 있다. 저장소와 패키지 이름(`noticedelta`)은 그대로 둔다.

## 빠른 시작

[uv](https://docs.astral.sh/uv/)와 Python 3.12가 필요하다.

```bash
uv sync --extra web --extra mcp
make test      # 시험(uv run pytest)
make web       # 데모 웹: 가상 자료가 든 data/demo.db로 http://127.0.0.1:8000
make demo      # 변경 영향 엔진 시나리오를 녹화된 응답으로 재생(키·네트워크 없이)
```

데모 웹에서 볼 곳(모두 가상 자료):

| 주소 | 무엇 |
|---|---|
| `/` | 마루 소개 홈 |
| `/p/demo-console/console` | 앱 소유자의 콘솔: 주의할 일, 내 앱, 앱 상세(정의·판 비교·상태·예산), 출처, 승인함 |
| `/a/watch-board` | 마루가 앱 정의에서 만든 앱 화면: 지켜볼 공고 고르기 |
| `/p/demo-watcher/a/watch-board` | 그 앱을 쓰는 사람의 화면: 알림함, 지켜보는 공고 |
| `/grants` | NoticeDelta: 조건을 넣으면 내 링크가 생긴다 |

실제 API를 쓰려면 `.env.example`을 `.env`로 복사해 키를 넣는다. `.env`는 저장소에 올리지 않는다. 로컬 PostgreSQL과 S3 호환 저장소는 `make up`(Docker)으로 띄운다.

## 에이전트로 쓰기 (MCP)

모든 도구 호출은 도구 게이트웨이를 지난다. 밖으로 나가는 일(앱 켜기, 메일, 출처 등록)은 사람이 승인함에서 확인한 뒤 실행된다.

```bash
# 로컬(stdio). 내 링크 토큰은 .env의 NOTICEDELTA_MCP_LINK에 둔다(명령줄에 쓰지 않는다).
# 토큰이 없으면 사람이 정해지지 않은 세션이라 앱 만들기와 내 정보 도구를 쓸 수 없다.
claude mcp add maru -- uv --directory <저장소> run --extra web --extra mcp python scripts/mcp_server.py --files <문서 폴더> --client claude-code
# 배포한 마루(원격): 앱 소유자·관리자, 또는 운영자가 허락한 사람(NOTICEDELTA_MCP_ALLOW)
claude mcp add --transport http maru https://<마루 주소>/mcp --header "Authorization: Bearer <내 링크 토큰>"
```

도구 28개가 있다.
- 문서 읽기와 비교
- 공고 조회와 조각 검색 `search_chunks`(인용 위치·출처 표기)
- 출처 등록
- 앱 만들기: `app_schema` → `check_app` → `save_app` → `preview_app` → `enable_app`
- 상태와 요청 확인: `list_apps`, `get_app`, `get_action`, `app_status`

자세한 것은 [docs/mcp.md](docs/mcp.md)에 있다.

## 구조

폴더는 아직 한 패키지(`src/noticedelta`)이고, 층 경계는 시험(`tests/test_layers.py`)이 지킨다.

| 층 | 무엇 | 주요 모듈 |
|---|---|---|
| 공통 | 어느 서비스든 쓰는 것 | 수집(`sources/`, `snapshot.py`), 파서(`parsing.py`, `infra/parser`), 작업 큐(`jobs.py`), 알림 발송(`notify.py`), 금고(`vault.py`), 도구 게이트웨이(`tool_gateway.py`), 비행 기록기(`flight.py`), LLM 게이트웨이(`llm/`) |
| 엔진 | 변경 영향 엔진과 판정 | 조각 맞추기(`matching.py`), 추출(`extraction.py`), 영향 계산(`impact.py`), 판정(`eligibility/`), 앱 정의(`appspec.py`, `app_registry.py`), 도구(`item_tools.py`, `doc_tools.py`) |
| 팩 | 지원사업 지식 | `grants.py`, 출처 어댑터(`sources/bizinfo.py`, `sources/kstartup.py`), 표시 이름 |
| 앱 | 화면과 조립 | 파이프라인(`pipeline.py`), 에이전트 조립(`agent.py`, `app_tools.py`), 웹(`web/`: 소개 홈, 콘솔, 앱의 앞문, 원격 MCP) |

## 지금 있는 것 (2026-12-02)

| 무엇 | 상태 |
|---|---|
| 수집 | 기업마당·K-Startup API, 사용자 출처(RSS·게시판·파일 올리기), 6시간마다, 출처 형식 변화 감시 |
| 문서 | HWP·HWPX·PDF 격리 파싱, 문단·표 칸 조각, 판 비교, 조각 검색(낱말 부분 일치) |
| 엔진 | 변경 영향 엔진(바뀐 곳만 다시 추출), 자격 판정, 앱마다 예산 |
| 앱 | 앱 정의 규격과 검사, 판과 켜기(소유자 승인), 미리 돌려 보기, 상태 보고 |
| 사람 | 개인 링크(계정 없음), 금고와 용도별 동의, 지우기 |
| 화면 | 소개 홈, 콘솔, 앱의 앞문(지켜보기 앱), NoticeDelta 구독자 화면 |
| 에이전트 | MCP 로컬·원격, 도구 게이트웨이와 승인함, 사용 기록과 피드백 |
| 아직 | 이메일·웹훅 채널, 앱 API, 자격 판정 앱의 구독 화면, 뜻으로 찾기(임베딩) |

에이전트 관점의 평가와 남은 일은 [docs/ax-review.md](docs/ax-review.md)에 있다.

## 배포

VM 한 대에 Caddy(HTTPS), PostgreSQL, systemd(웹·수집·워커)로 올린다([docs/deploy.md](docs/deploy.md)). 쿠버네티스 구성은 [docs/deploy-k3s.md](docs/deploy-k3s.md)에 있다.

## 문서

- [플랫폼 구조](docs/ARCHITECTURE.md): 큰 틀, 공통 부품, 도메인 팩, 위협 모델, 단계
- [공통 부품 상세](docs/platform-services.md): 이벤트 봉투, 비행 기록기, 개인정보 금고, 도구 게이트웨이
- [앱 정의 규격](docs/app-spec.md), [출처 카탈로그 규격](docs/source-catalog.md)
- [MCP](docs/mcp.md), [AX 평가](docs/ax-review.md), [사용 목적과 자료 배치](docs/superpowers/specs/2026-12-02-platform-direction-design.md)
- [설계 문서(1단계 기준)](docs/DESIGN.md), [서비스 구상 메모](docs/service-notes.md)
- [배포](docs/deploy.md), [k3s 배포](docs/deploy-k3s.md), [라벨링](docs/labeling.md)
- 연구: [수집원 약관](docs/research/terms.md), [정정공고 표본](docs/research/corrections.md), [파서 비교](docs/research/parsers.md), [하네스](docs/research/harness.md)
- 설계와 계획 기록: `docs/superpowers/specs/`, `docs/superpowers/plans/`

## 고지

판정과 알림은 참고용이다. 최종 확인은 공고 원문으로 한다. 공고 데이터는 공식 API로만 받고, 출처와 이용 조건(공공누리 유형)을 표시한다. K-Startup 약관(사전 승낙 없는 복제·제공 금지) 때문에 원문은 짧게 발췌하고 원문 링크를 함께 준다.
