# 0단계 (나): LLM 문 콘솔·OpenTelemetry·5분 시작 문서 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** (가)가 남긴 호출 기록을 콘솔에서 보고(요약·실행·흐름·진단·설정), OpenTelemetry로 내보내고 받으며, 개발자가 5분 안에 붙이게 문서와 그 예시를 돌리는 시험을 둔다.

**Architecture:** 기록 읽기와 진단은 순수 함수(`door/insight.py`, `door/diagnose.py`)로 두고 `door/api.py`의 콘솔 API가 부른다. OTLP는 JSON으로 내보내고(의존성 없음), 받을 때는 JSON과 protobuf를 모두 읽는다(protobuf는 작은 자체 해독기). 프론트(web/, Next.js)에 `/console/llm` 화면을 더한다.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, httpx; Next.js 16 / React 19; node --test.

**Spec:** `docs/superpowers/specs/2026-12-11-phase0-llm-door-design.md` (1·3·8·9·10·11장). (가) 계획: `docs/superpowers/plans/2026-12-11-phase0a-llm-door.md`.

## Global Constraints

- 플랫폼 이름을 파이썬 문자열에 박지 않는다(`web.brand.PLATFORM_LATIN`, `door.spec.HEADER`·`ALIAS_PREFIX`를 쓴다).
- 새 모듈은 `tests/test_layers.py` 표에 층을 적는다(`door.*`는 앱 층).
- 콘솔 API는 링크 토큰 Bearer, `cache-control: no-store`, 앱 멤버만 읽기·주인만 쓰기(지금 console_api 방식). 본문 기록(llm_body)은 주인만 본다.
- 프론트 CORS는 GET·POST·DELETE만 받는다(PUT 금지).
- 진단은 AI를 부르지 않는다. 기준값(전남대 4팀): 실행 20건·호출 10번 미만이면 판단하지 않음, 실패율 경고 0.30·심각 0.50, 상승 0.05·0.15, 단계 막힘 0.20·0.40, 사유 급증 2배·최소 5건, 지연 시간 한도의 0.8(경고)·1.0(심각)·앞 기간의 1.5배(경고, 한도 0.5 이상일 때).
- OTLP 내보내기 주소는 업스트림과 같은 주소 검사(`upstream.check_address`: https, 공인 주소만)를 지난다. 내보내기 실패는 호출을 막지 않는다.
- 실제 Langfuse나 외부 수집기로 보내지 않는다. 시험은 가짜 받는 쪽으로만.
- 시험은 `uv run python -m pytest`; CI는 `ruff check .`·`ruff format --check .`(md 안 파이썬 블록 포함).
- 데모 데이터는 가상이다. 프론트 화면은 빈칸 없이 꽉 차게(작성자 취향).

## Review Focus

1. 기록이 0건인 앱, 세션 머리 없이 부른 호출(세션마다 호출 1개)만 있는 앱 → 화면과 API가 빈 표·"판단하지 않음"으로 답하고 500이 나지 않는다. (Task 1·2 시험)
2. 매니저(주인 아님)가 실행 하나를 열 때 → 호출 줄은 보이고 본문(request/response)은 없다. (Task 2 시험)
3. OTLP 받기에 GenAI가 아닌 span(HTTP span 등)이 섞인 묶음 → GenAI span만 기록하고 나머지는 세어서 버린다. 잘못된 protobuf → 400, 서버는 멀쩡. (Task 5 시험)
4. 내보내기 받는 쪽이 계속 500 → 물러났다 다시 보내다 버린 수를 세고, 호출 응답 시간은 늘지 않는다. (Task 4 시험)
5. 에이전트 앱을 MCP `save_app`으로 저장 → 엔진 앱 검사에 걸리지 않고 에이전트 앱으로 들어간다. 엔진 앱 저장은 그대로. (Task 3 시험)

---

### Task 1: 기록 읽기와 진단 (순수 함수)

**Files:**
- Create: `src/noticedelta/door/insight.py`, `src/noticedelta/door/diagnose.py`
- Modify: `tests/test_layers.py`
- Test: `tests/test_door_insight.py`

**Interfaces:**
- Consumes: `db.models.LlmCallRow` (Task 2 of (가)).
- Produces:
  - `insight.FAIL: frozenset[str]` = {refusal, empty, length, invalid_json, timeout, upstream_error, blocked_budget, blocked_mask, blocked_limit, rejected}. `client_closed`와 `ok`는 실패가 아니다.
  - `insight.Run(session, started_at, ended_at, calls, cost_krw, tokens, last_outcome, failed, pattern: str)`; `pattern`은 단계를 차례로 "→"로 잇고 실패한 단계 뒤에 "(사유)"를 붙인다. 같은 단계가 잇달아 나오면 "단계×n"으로 줄인다.
  - `insight.runs(rows: list[LlmCallRow]) -> list[Run]` (세션별 묶음, 최근 시작 먼저). 세션 없는 호출은 call id를 세션으로 쓴다.
  - `insight.summary(rows, now, *, days=7, daily_krw, max_calls_per_session) -> dict`: today/period의 calls·cost_krw·tokens·failure_rate·p95_ms, modes {gateway, side}, budget_ratio(오늘 금액/daily_krw, 없으면 None), fingerprint_warnings(하루에 지문 20종 넘는 단계 목록).
  - `insight.flows(runs: list[Run]) -> list[dict]`: pattern별 runs·avg_cost_krw·failure_rate, 많은 순.
  - `diagnose.Finding(kind, severity, step, outcome, value, previous, threshold, samples: list[str])`; `diagnose.diagnose(now_rows, before_rows, *, timeout_ms) -> dict` → `{"judged": bool, "reason": str|None, "findings": [Finding...] }` (최대 8개, 심각 먼저). kind: `failure_rate`, `new_failure_flow`, `step_blocked`, `reason_surge`, `latency`.

- [ ] **Step 1: 실패하는 시험** — `tests/test_door_insight.py`:
  - `test_runs_group_by_session_and_compress_repeats`: 세션 s1에 단계 초안·초안·검토(timeout) → pattern `"초안×2→검토(timeout)"`, failed True, calls 3.
  - `test_call_without_session_is_its_own_run`.
  - `test_summary_empty_rows`: 빈 목록 → calls 0, failure_rate None, p95_ms None, budget_ratio None.
  - `test_summary_budget_ratio_and_fingerprint_warning`: 오늘 금액 1500/daily 3000 → 0.5; 한 단계에 지문 21종 → 그 단계가 경고 목록에.
  - `test_flows_rank_by_count`.
  - `test_diagnose_needs_samples`: 실행 19건 → judged False, reason에 "20".
  - `test_failure_rate_levels`: 실행 20건 중 실패 10 → critical; 앞 기간 0.10에서 0.16 → warning(상승 0.05).
  - `test_new_failure_flow_and_reason_surge`: 앞 기간에 없던 실패 pattern → `new_failure_flow`; timeout 6건(앞 2건, 같은 실행 수) → `reason_surge`(2배·5건 이상).
  - `test_step_blocked_and_latency`: 한 단계 호출 10번 중 실패 4 → step_blocked critical; p95가 timeout_ms의 0.8 이상 → latency warning.
- [ ] **Step 2: 돌려 실패 확인** — `uv run python -m pytest tests/test_door_insight.py -q -p no:warnings` → ImportError.
- [ ] **Step 3: 구현** — p95는 정렬 후 `ceil(0.95·n)-1`번째. 실패율은 실행 단위(마지막 호출이 실패면 실패한 실행). 단계 막힘은 호출 단위. 사유 급증은 실행 수로 나눈 비율을 비교(앞 기간에 0건이면 5건 이상만으로). 앞 기간 실행이 20건 미만이면 비교(상승·새 흐름·1.5배)는 하지 않는다.
- [ ] **Step 4: 통과 확인** — 같은 명령, 실패 0.
- [ ] **Step 5: 커밋** `feat(door): 기록 읽기와 진단`

### Task 2: 콘솔 읽기 API

**Files:**
- Modify: `src/noticedelta/door/api.py`
- Test: `tests/test_door_api.py`

**Interfaces:**
- Consumes: Task 1 전부; `door.apps.load`; `LlmSpec.budget`.
- Produces:
  - `GET /api/console/agent-apps` → `{"apps": [{"id", "title", "version", "owner": bool, "today": {"calls", "cost_krw"}}]}` (내가 멤버인 에이전트 앱).
  - `GET /api/console/apps/{app}/llm` (지금 것에 보탬) → 기존 칸 + `title`, `version`, `record`, `summary`, `runs`(최근 50), `flows`(최근 24시간), `diagnosis`(최근 24시간 대 그 앞 24시간), `models`(별칭 → 대상 목록), `upstreams`(이름 → 모델과 비밀값 있음/없음).
  - `GET /api/console/apps/{app}/llm/runs/{session}` → `{"session", "calls": [...시간순...], "bodies": bool}`; 주인이면 각 호출에 `body: {level, request, response}|None`.
  - 진단의 시간 한도는 앱 업스트림 모델 timeout_s 중 가장 큰 값(없으면 120초).
- [ ] **Step 1: 실패하는 시험** (기존 `api` 고정물에 호출 행을 직접 넣는 `seed_calls(factory, ...)` 도우미를 더함):
  - `test_agent_apps_lists_only_mine`.
  - `test_llm_view_empty_app_has_empty_tables`: 기록 0건 → runs [], flows [], diagnosis.judged False, summary.today.calls 0.
  - `test_llm_view_has_summary_runs_flows`.
  - `test_run_detail_bodies_owner_only`: 주인은 body가 보이고, 매니저는 calls는 보이되 body 칸이 없다; 남은 403.
  - `test_run_detail_unknown_session_404`.
- [ ] **Step 2: 실패 확인** → 404/KeyError.
- [ ] **Step 3: 구현** — 읽기는 앱의 최근 8일 행만(`created_at >= now-8d`) 한 번 읽어 나눈다.
- [ ] **Step 4: 통과 확인** — `uv run python -m pytest tests/test_door_api.py -q -p no:warnings`.
- [ ] **Step 5: 커밋** `feat(door): 콘솔 읽기 API`

### Task 3: MCP `save_app`이 에이전트 앱을 받는다

**Files:**
- Modify: `src/noticedelta/app_tools.py`
- Test: `tests/test_door_api.py` (또는 app_tools 시험 파일에 더함)

**Interfaces:**
- Consumes: `app_registry.is_agent`, `door.apps.check_agent`, `register_agent`.
- Produces: `save_app(definition)`가 `kind: "agent"`면 `{"ok", "app_id", "version", "content_hash", "next": "콘솔 LLM 화면에서 키를 만든다"}`를 돌려준다. 검사 실패는 `ValueError`(문제 셋까지), 남의 앱은 `PermissionError`, 판이 높지 않으면 `VersionConflict`.
- [ ] **Step 1: 실패하는 시험** `test_save_app_accepts_agent_app` (첫 저장은 부른 사람이 주인, 같은 판 다시 → VersionConflict), `test_save_app_engine_app_unchanged`.
- [ ] **Step 2: 실패 확인.**
- [ ] **Step 3: 구현** — `save_app`과 그 앞의 검사 도구(`validate_app`이 있으면 같이)에서 `is_agent(data)`로 갈라 `check_agent`/`register_agent`를 부른다.
- [ ] **Step 4: 통과 확인** — 해당 시험 + `tests/test_app_tools.py`(있으면).
- [ ] **Step 5: 커밋** `feat(door): save_app이 에이전트 앱을 받는다`

### Task 4: OpenTelemetry 내보내기

**Files:**
- Create: `src/noticedelta/door/otel.py`
- Modify: `src/noticedelta/door/spec.py` (`export` 모양), `src/noticedelta/door/proxy.py` (finish에서 넘김), `docs/app-schema.json` (재생성), `tests/test_layers.py`
- Test: `tests/test_door_otel.py`

**Interfaces:**
- Produces:
  - `spec.OtlpExport(endpoint: str (https URL), headers_key: str|None, bodies: bool=False)`, `spec.Export(otlp: OtlpExport|None)`; `LLMSpec.export: Export|None`.
  - `otel.trace_id(app_id, session) -> str` (32 hex, sha256 앞부분), `otel.span_id(call_id) -> str` (16 hex).
  - `otel.span(call: record.Call, *, bodies: bool) -> dict` (OTLP JSON span). 속성: `gen_ai.operation.name`("chat"|"embeddings"), `gen_ai.request.model`(alias 또는 대상), `gen_ai.response.model`, `gen_ai.system`(upstream), `gen_ai.usage.input_tokens`(캐시 뺀 입력), `gen_ai.usage.output_tokens`(추론 뺀 출력), `gen_ai.usage.cached_input_tokens`, `gen_ai.usage.reasoning_tokens`, `session.id`, `user.id`(user_ref), `{brand}.step`, `{brand}.outcome`, `{brand}.cost_krw`, `{brand}.app`; bodies가 참이고 본문 기록이 있을 때만 `gen_ai.prompt`/`gen_ai.completion`(JSON 글). status: ok면 1, 실패면 2.
  - `otel.payload(app_id, spans) -> dict` (resourceSpans 하나, `service.name`=app_id).
  - `otel.Exporter(client_factory, *, resolve, cap=1000, batch=50, backoff=(1, 4, 16), clock, sleep)`: `put(app_id, endpoint, headers, span)`, `flush() -> int`(보낸 수), `dropped`. 실패는 backoff 순서로 다시, 다 실패하면 버리고 센다. 주소는 보낼 때마다 `check_address`.
  - `Door.finish`가 앱 `llm.export.otlp`가 있으면 span을 Exporter에 넣는다(headers_key 비밀값을 읽어 `Authorization` 등 "이름: 값" 줄들로 — 값은 `k=v` 줄바꿈 목록).
- [ ] **Step 1: 실패하는 시험**: `test_span_attributes_do_not_double_count` (입력 100·캐시 40 → input_tokens 60, cached 40), `test_bodies_only_when_asked_and_recorded`, `test_trace_id_is_stable_per_session`, `test_exporter_retries_then_drops` (가짜 받는 쪽 500 세 번 → dropped 1, 호출 기록은 그대로), `test_exporter_blocks_private_address`, `test_proxy_exports_when_configured` (가짜 업스트림 + 가짜 받는 쪽, 한 번 부르면 span 1개, headers_key 비밀값이 머리로 감), `test_export_spec_rejects_http_endpoint`.
- [ ] **Step 2: 실패 확인.**
- [ ] **Step 3: 구현** — Exporter는 Writer처럼 큐와 데몬 스레드(시험에서는 autostart=False로 flush). 보내는 클라이언트는 동기 httpx(transport 주입).
- [ ] **Step 4: 통과 확인** — `tests/test_door_otel.py tests/test_door_proxy.py tests/test_door_spec.py`.
- [ ] **Step 5: 커밋** `feat(door): OpenTelemetry 내보내기`

### Task 5: OpenTelemetry 받기 (옆에서 기록 모드)

**Files:**
- Create: `src/noticedelta/door/otlp_pb.py` (protobuf 해독), `src/noticedelta/door/side.py` (span → Call)
- Modify: `src/noticedelta/door/proxy.py` (`POST /v1/traces`), `tests/test_layers.py`
- Test: `tests/test_door_side.py`

**Interfaces:**
- Produces:
  - `otlp_pb.decode_traces(data: bytes) -> dict` — OTLP JSON과 같은 모양(resourceSpans/scopeSpans/spans/attributes, traceId·spanId는 hex)으로. 잘못된 바이트는 `ValueError`.
  - `side.spans(payload: dict) -> list[dict]` (평평하게), `side.to_call(span, *, app, record_level) -> record.Call | None` (GenAI가 아니면 None). 읽는 속성: `gen_ai.request.model`/`gen_ai.response.model`, `gen_ai.system`, `gen_ai.usage.input_tokens`/`output_tokens`(+ 옛 이름 `prompt_tokens`/`completion_tokens`), `session.id`(없으면 traceId), `user.id`(HMAC으로 user_ref), `{brand}.step`(없으면 span 이름). 시간은 start/end 나노초. mode="side", outcome은 status code 2면 "upstream_error" 아니면 "ok". 금액은 단가표(업스트림 모델이 등록돼 있을 때)로. 본문 속성은 기록 수준이 meta면 버린다.
  - `POST /v1/traces`: 앱 비밀 키, `content-type` application/json 또는 application/x-protobuf, 본문 4 MB까지. 응답 `{"partialSuccess": {"rejectedSpans": n}}`(OTLP 모양). 예산은 막지 못하므로 넘으면 기록만(콘솔 진단에 보임).
- [ ] **Step 1: 실패하는 시험**: `test_json_genai_span_becomes_side_call`, `test_protobuf_same_as_json` (시험 안의 작은 protobuf 인코더로 같은 묶음을 만들어 두 길이 같은 Call을 냄), `test_non_genai_spans_are_counted_not_recorded`, `test_bad_protobuf_400`, `test_publishable_key_refused`, `test_meta_level_drops_body_attributes`.
- [ ] **Step 2: 실패 확인.**
- [ ] **Step 3: 구현** — protobuf 해독은 varint·64비트·길이 구분 필드만 읽는다(필드 번호: ExportTraceServiceRequest.resource_spans=1; ResourceSpans.resource=1, scope_spans=2; Resource.attributes=1; ScopeSpans.spans=2; Span trace_id=1, span_id=2, parent_span_id=4, name=5, kind=6, start=7(fixed64), end=8(fixed64), attributes=9, status=15; Status.code=3; KeyValue key=1 value=2; AnyValue string=1 bool=2 int=3 double=4 array=5 kvlist=6 bytes=7). 모르는 필드는 건너뛴다.
- [ ] **Step 4: 통과 확인.**
- [ ] **Step 5: 커밋** `feat(door): OpenTelemetry 받기`

### Task 6: 콘솔 LLM 화면

**Files:**
- Create: `web/app/console/llm/page.tsx`, `web/components/console/Llm.tsx`, `web/lib/llm.ts`, `web/lib/llm.test.ts`
- Modify: `web/lib/console-types.ts` (LLM 타입), `web/components/console/Shell.tsx` (메뉴 "에이전트 앱", where `"llm"`), `src/noticedelta/web/demo.py` (데모에 가상 에이전트 앱과 호출 기록)
- Test: `web/lib/llm.test.ts` (node --test), `tests/test_web.py` 또는 데모 시험에 데모 앱이 생기는지

**Interfaces:**
- Consumes: Task 2 API.
- Produces: `/console/llm` (앱 고르기 목록), `/console/llm?app=<id>` (띠: 오늘 호출·금액·실패율·p95·예산 비율 타일 / 본문: 진단, 실행 목록, 흐름, 설정), `/console/llm?app=<id>&run=<session>` (실행 하나: 호출을 시간순, 주인이면 본문 펼침). 설정: 키 만들기(한 번만 보임)·끊기, 비밀값 넣기·지우기(값은 안 보임), 이름 명단 개수와 바꾸기.
  - `lib/llm.ts`: `won(n: number|null) -> string` ("1,234원", null이면 "—"), `ms(n|null) -> string` ("1.2초"/"850ms"), `outcomeLabel(o) -> string` (한국어: ok 성공, timeout 시간 초과, …), `severityLabel`, `flowSteps(pattern) -> {step, outcome|null, times}[]`.
- [ ] **Step 1: 실패하는 시험** `web/lib/llm.test.ts`: won/ms/outcomeLabel/flowSteps 경계값(0, null, 999ms, 1000ms, "초안×2→검토(timeout)").
- [ ] **Step 2: 실패 확인** — `cd web && node --test lib/llm.test.ts` → 모듈 없음.
- [ ] **Step 3: 구현** — 지금 콘솔 부품(Tile, Bar, BandHead, ConsolePage, table-wrap)을 쓴다. 데모(`seed_console_demo`)에 가상 에이전트 앱 "(가상) 상담 기록 도우미"와 세션 30개 안팎의 호출 기록(실패·대체 섞임)을 넣는다.
- [ ] **Step 4: 통과 확인** — `node --test lib/*.test.ts`, `npx tsc --noEmit`(node_modules가 있을 때), 데모 서버를 띄워 화면을 열어 본다.
- [ ] **Step 5: 커밋** `feat(web): 콘솔 LLM 화면`

### Task 7: 5분 시작 문서와 예시 시험

**Files:**
- Create: `docs/llm-door.md`, `tests/test_door_docs_example.py`
- Modify: `pyproject.toml` (dev 그룹에 `openai`), `README.md` 또는 docs 목차에 링크

**Interfaces:**
- Consumes: 전부.
- Produces: 문서에 OpenAI SDK(파이썬)·LangChain·Spring AI·httpx 예시, 머리 표, 오류 code 표, 이름 명단, 예산, 기록 수준, OTel 내보내기/받기, "마루가 안 될 때 공급자로 바로" 예시, 0단계에서 안 되는 것(Anthropic messages, Responses API, 음성). 시험은 문서의 첫 파이썬 블록을 꺼내, 로컬 uvicorn(가짜 업스트림을 단 문)에 대고 `MARU_BASE_URL`·`MARU_KEY` 환경으로 실제로 돌린다.
- [ ] **Step 1: 실패하는 시험** `test_quickstart_python_block_runs` (문서 없음 → 실패), `test_doc_lists_every_outcome_code` (`insight.FAIL`과 `ok`, `client_closed`가 문서 표에 다 있음).
- [ ] **Step 2: 실패 확인.**
- [ ] **Step 3: 문서 쓰기** — 첫 블록은 `os.environ["MARU_BASE_URL"]`을 base_url로 쓴다(문서 독자는 운영 주소를 넣음).
- [ ] **Step 4: 통과 확인** — 시험 + `ruff format --check .`(md 안 블록).
- [ ] **Step 5: 커밋** `docs: LLM 문 5분 시작`
