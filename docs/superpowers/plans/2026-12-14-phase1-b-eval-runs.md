# 1단계 (나) 질문 모음과 모델 시험 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 앱마다 질문 모음을 만들고(올리기, 기록에서 담기), 모델·설정 여럿에 같은 사례를 반복해 돌려 결과 표를 본다.

**Architecture:** 시험 호출은 LLM 문의 보내기 길을 HTTP 없이 지나는 `Door.complete()`로 한다(가리기·예산·기록이 같고 `mode="eval"`).
실행은 서버 이벤트 루프의 작업 하나가 줄 선 시험을 차례로 돈다. 채점은 규칙·근거 대조(`door/verify.py`)·선택 심판(pickle-general).

**Tech Stack:** FastAPI, SQLAlchemy + Alembic, httpx(MockTransport로 시험), Next.js 콘솔.

**Spec:** `docs/superpowers/specs/2026-12-14-phase1-quality-design.md` 5장·8장·9장

## Global Constraints

- 심판·생성 LLM은 `pickle/pickle-general`만. 유료 모델은 사용자가 대상으로 고를 때만 부른다.
- 민감 앱(`sensitive`)은 시험을 받지 않는다(LLM 문을 안 쓴다).
- 크기: 모음당 사례 200, 사례 입력 64 KB, 대상 3, 반복 1~5(기본 3).
- 시험 호출은 콘솔 요약·진단·실행 목록에서 빼고(`mode="eval"`), 예산에는 넣는다.
- src에 플랫폼 이름 문자열을 박지 않는다(`door.spec`의 상수).
- 대체 모델로 넘기지 않는다.

## Review Focus

- 시험 도중 예산이 막히면: 그 칸은 `blocked_budget`로 남고 나머지는 계속(멈추지 않음), 요약에 막힌 수.
- 서버가 시험 도중 다시 시작되면: `running`은 `failed`(이유: 서버 재시작)로, `queued`는 다음 요청에서 이어 돈다.
- 보류 세트를 두 번 돌리려 하면 409, 새 보류 사례를 넣으면 다시 열림.
- 기록 수준이 `meta`인 앱의 호출은 모음에 담을 수 없다(본문이 없다) → 400.
- 사례 입력에 이름이 있으면 가려서 보낸다(문 길 그대로) — 시험 결과 출력은 기록 수준에 따라서만 저장.

---

### Task 1: 표와 마이그레이션, 콘솔에서 시험 호출 빼기
- `EvalSuiteRow`, `EvalCaseRow`, `EvalRunRow`, `EvalResultRow`(설계 5.1), 마이그레이션 `0028_eval`.
- `door/api.py`·`door/insight.py`의 호출 읽기에서 `mode != "eval"`.
- 시험: `tests/test_migrations.py`(모델↔마이그레이션), `tests/test_quality_store.py::test_eval_calls_stay_out_of_console_reads`.

### Task 2: `Door.complete()`
- `async def complete(self, app: DoorApp, body: dict, target: Target, *, session: str, step: str) -> Done`
  (`Done(call: record.Call, answer: dict | None)`), 고정 대상·대체 없음·`mode="eval"`·가리기·예산.
- 시험: `tests/test_door_complete.py` — 기록 모드, 가린 본문이 나감, 예산 막힘은 `blocked_budget` 기록, 대체 안 함.

### Task 3: 질문 모음 (`quality/suites.py`)
- `parse_upload(raw: bytes, filename: str) -> list[CaseIn]`(JSON 목록·JSONL·CSV: question, expect_contains, expect_not_contains, split),
  `case_from_call(s, app_id, call_id) -> CaseIn`, 크기 검사.
- 시험: 형식별 읽기, 잘못된 입력 이유, meta 기록 거절.

### Task 4: 채점과 요약 (`quality/score.py`)
- `check(expect: dict, answer: dict | None, outcome: str) -> Checked(passed, checks, verify_rate)`,
  `judge_prompt(...)`/`read_judge(...)`, `summarize(results) -> dict`(Wilson, 흔들림, 바뀜, p50·p95, 금액).
- 시험: 규칙마다, 근거 대조 0.2 문턱, 흔들림·바뀜 계산, 20개 미만 p95=최댓값.

### Task 5: 실행기 (`quality/runner.py`)
- `start(s, app_id, suite_id, split, targets, repeats, judge, by) -> EvalRunRow`(어림 검사·보류 소모), `async drain(door, factory)`,
  `recover(s)`(running→failed).
- 시험: MockTransport로 2대상×2반복, 예산 막힘 계속, 보류 두 번 409, 심판 호출이 pickle로 감.

### Task 6: API
- 콘솔: `GET/POST .../llm/suites`, `POST .../suites/{id}/upload`, `POST .../suites/{id}/from-call`, `DELETE .../cases/{id}`,
  `POST/GET .../evals`, `GET .../evals/{id}`. 앱 키: `POST /v1/maru/evals`, `GET /v1/maru/evals/{id}`.
- 시험: 주인만, 앱 키로 CI 시작·조회.

### Task 7: 콘솔 화면
- 앱 화면 "시험" 칸, 시험 하나 화면(`&eval=`), 실행 화면 호출 줄의 "모음에 담기". 데모 데이터에 시험 하나.
- 확인: tsc, node --test, 브라우저 미리보기.
