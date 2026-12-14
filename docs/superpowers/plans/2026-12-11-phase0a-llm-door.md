# 0단계 (가) LLM 문: 키·비밀값·통로·기록·예산·가리기 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 개발자가 OpenAI SDK의 `base_url`과 키만 바꾸면 채팅·임베딩 호출이 마루를 지나 공급자로 가고, 호출마다 원문 없는 기록 한 줄, 예산 막기, 한국어 이름 가명 처리가 붙는다.

**Architecture:** 새 패키지 `src/noticedelta/door/`. 지금의 `llm/gateway.py`(구조화 출력·녹화 재생 전용)는 건드리지 않고, 정규식 가리기(`llm/harness.py`)와 토큰 해시(`people.hash_token`)·금고 암호(`vault.Cipher`)만 가져다 쓴다. FastAPI 앱(`web/app.py`)에 `door=DoorConfig(...)`를 줄 때만 `/v1/*`가 붙는다. 업스트림 호출은 `httpx.AsyncClient`, DB는 동기 세션을 스레드에서, 기록은 큐와 쓰기 스레드로.

**Tech Stack:** Python 3.12, FastAPI/Starlette, httpx(Async, MockTransport로 시험), SQLAlchemy 2 + Alembic, pydantic 2, pytest.

**Spec:** `docs/superpowers/specs/2026-12-11-phase0-llm-door-design.md` (위 문서 `2026-12-11-agent-base-design.md` 8.0)

## Global Constraints

- 원문(메시지 본문)은 `record: meta`(기본)에서 어디에도 남기지 않는다. 키·비밀값·토큰 원문은 기록·오류 글·응답에 남기지 않는다(앱 키는 만들 때 응답에서 한 번만).
- 기록 쓰기 실패가 호출을 막지 않는다. 내보내기·집계 실패도 마찬가지.
- `sensitive` 앱은 서버 LLM 문을 쓰지 못한다(403, code `sensitive_app`). `full` 기록은 `public` 앱만, `personal`은 `masked`까지.
- 마루 기본 업스트림 `pickle`은 `pickle-general`만(무료). `PICKLE_ALLOW_PAID`를 읽지도 켜지도 않는다.
- 마루가 내는 오류는 OpenAI 모양 `{"error": {"message", "type", "code"}}`. 업스트림 오류는 상태·본문을 그대로 넘긴다.
- 이름 가리기에 실패하면 보내지 않는다(422, code `blocked_mask`).
- 재시도는 모델에 닿지 못한 실패(연결 실패)만 한 번. 닿은 뒤 실패(5xx·시간 초과)는 별칭에 다음 대상이 있을 때만 넘긴다. 4xx는 그대로.
- 머리 한도: `X-Maru-Session` 128자, `X-Maru-User` 256자, `X-Maru-Step` 64자, `X-Maru-Prompt` 100자, `X-Maru-Names` 4 KB·50명. 넘으면 400.
- 한도 기본값: 키마다 1분 120번, 앱마다 동시 8개, 전체 동시 스트림 32개, 기록 큐 1만 건, 마루 무료 모델 전체 하루 토큰 300,000(`NOTICEDELTA_DOOR_DAILY_TOKENS`), 앱별 하루 토큰은 지금의 `app_budget`(기본 20,000).
- 보관 기본 30일(`retention_days`). KST 날짜로 하루·한 달을 끊는다.
- 문서·주석·오류 글은 한국어. 기존 파일의 말투를 따른다. 새 의존성 없음.

## Review Focus

1. **스트리밍 경계에서 끊긴 가명** — "서진"이 "서"/"진이가" 두 조각으로 오면 되돌린 뒤 "민준이가"로 이어져야 한다. Task 4(`StreamUnmasker`)와 Task 9 시험이 잡는다.
2. **대화 이력에 되돌아온 실명** — 앞 호출 답에서 실명으로 되돌린 글이 다음 호출 이력으로 다시 온다. 같은 세션이면 같은 가명이어야 한다. Task 4 `test_same_session_same_pseudonym`.
3. **에이전트 앱 주인의 콘솔·대시보드** — `kind: "agent"` 본문을 `AppDefinition`으로 읽다 깨지는 곳(console.collect, dashboard `_version`). Task 1 `test_owner_console_skips_agent_apps`.
4. **업스트림이 사용량을 안 주는 응답**(usage 없음, 스트림에 사용량 조각 없음) — 기록은 토큰 0·금액 없음으로 남고 호출은 성공해야 한다. Task 3 `test_missing_usage_is_zero`, Task 9 `test_stream_without_usage_chunk`.
5. **기록 DB가 잠긴 동안의 호출** — 호출은 성공, 기록은 큐에 남았다가 들어간다. Task 5 `test_writer_requeues_on_db_failure`.

---

## 파일 구조

| 파일 | 맡는 일 |
|---|---|
| `src/noticedelta/door/__init__.py` | 비움(순환 import를 피한다) |
| `door/spec.py` | `llm` 칸 pydantic 모양, 뜻 검사, 별칭 → 대상 풀기 |
| `door/apps.py` | 에이전트 앱(`kind: "agent"`) 모양, 등록, 문이 쓰는 앱 설정 읽기 |
| `door/keys.py` | 앱 키 만들기·찾기·끊기 |
| `door/app_secrets.py` | 앱 비밀값, 이름 명단, 사람 id 소금 (stdlib `secrets`와 이름이 겹치지 않게) |
| `door/usage.py` | 공급자 사용량 → 한 모양, 원 단위 금액, 프롬프트 지문 |
| `door/names.py` | 한국어 이름 가명(받침 맞춤), 실패하면 막기 |
| `door/mask.py` | 이름 + 정규식 가리기 묶음, 스트림 되돌리기 |
| `door/record.py` | 기록 한 줄 모양, 큐·쓰기 스레드, 보관 지우기, 잊어 줘 |
| `door/budget.py` | 앱별 오늘·이번 달 쓴 양(메모리), 막기 판단 |
| `door/upstream.py` | 주소 검사(SSRF), 업스트림 보내기(재시도·대체·파라미터 빼기) |
| `door/proxy.py` | `/v1/models`, `/v1/chat/completions`, `/v1/embeddings`, `/v1/maru/*` |
| `door/stream.py` | SSE 조각 읽기·되돌리기·사용량 줍기 |
| `door/api.py` | 콘솔 쪽 관리 API(에이전트 앱, 키, 비밀값, 이름 명단) |
| `db/models.py`, `db/migrations/versions/0027_llm_door.py` | 표 5개 |
| `appspec.py` | `AppDefinition.llm` 칸 |
| `app_registry.py`, `web/console.py`, `web/dashboard_api.py` | 에이전트 앱 본문 건너뛰기 |
| `retention.py` | 기록 보관 지우기 호출 |
| `web/app.py`, `scripts/web.py` | `door=` 연결, `NOTICEDELTA_DOOR=1` |

---

### Task 1: `llm` 칸과 에이전트 앱

**Files:**
- Create: `src/noticedelta/door/__init__.py`, `src/noticedelta/door/spec.py`, `src/noticedelta/door/apps.py`
- Modify: `src/noticedelta/appspec.py` (`AppDefinition`에 `llm`, `_meaning_problems`에 검사), `src/noticedelta/app_registry.py` (`current`), `src/noticedelta/web/console.py` (`collect`), `src/noticedelta/web/dashboard_api.py` (`_version`)
- Test: `tests/test_door_spec.py`

**Interfaces:**
- Produces:
  - `spec.LLMSpec` (pydantic, extra 금지): `record: Literal["meta","masked","full"]="meta"`, `retention_days: int=30 (1..365)`, `models: dict[str, Alias]`, `upstreams: dict[str, Upstream]`, `budget: DoorBudget=DoorBudget()`, `mask: MaskSpec=MaskSpec()`, `export: dict|None=None`(모양은 (나)에서).
  - `Alias(use: list[str] min 1 max 3)`; `Upstream(base_url: str, models: dict[str, UpstreamModel])`; `UpstreamModel(key: str|None, price_krw_per_m: Price|None, drop_params: list[str]=[], timeout_s: float=120 (1..300))`; `Price(input: float>=0, cached_input: float|None, output: float>=0)`; `DoorBudget(daily_krw: float|None, monthly_krw: float|None, max_calls_per_session: int|None (1..10000), optional_steps: list[str]=[])`; `MaskSpec(names: bool=True, patterns: list[Literal["RRN","BIZNO","PHONE","EMAIL"]]=전부 넷)`.
  - `spec.DEFAULT = LLMSpec()`; 별칭이 없을 때 `maru:default`는 `["pickle/pickle-general"]`로 푼다.
  - `spec.Target(upstream: str, model: str)` (frozen dataclass), `spec.targets(llm: LLMSpec, model: str) -> list[Target]` — 별칭이면 그 목록, `업스트림/모델`이면 하나, 맨 이름이면 등록된 모델 중 하나뿐일 때 그것. 못 찾거나 둘 이상이면 `UnknownModel(ValueError)`.
  - `spec.llm_problems(llm: LLMSpec, sensitivity: str) -> list[tuple[str, str, str]]` (경로, 문제, 고치는 법).
  - `spec.PICKLE = "pickle"`, `spec.PICKLE_FREE = "pickle-general"`.
  - `apps.AgentApp` (pydantic): `kind: Literal["agent"]`, `id`(앱 id 정규식 그대로), `version: int>=1`, `title: str 1..100`, `owner: str`, `sensitivity: Literal["public","personal","sensitive"]`, `llm: LLMSpec`; `content_hash() -> str`(AppDefinition과 같은 방식).
  - `apps.check_agent(data: dict) -> tuple[AgentApp|None, list[str]]`.
  - `apps.DoorApp(app_id: str, version: int, sensitivity: str, llm: LLMSpec)` frozen dataclass; `apps.load(session, app_id) -> DoorApp|None` — 켠 판의 본문이 `kind: agent`든 `app`이든 읽는다. `app`에 `llm`이 없으면 `spec.DEFAULT`.
  - `apps.register_agent(session, app: AgentApp, *, by: str, at: datetime) -> None` — 판을 넣고 켜고, 처음이면 `by`를 소유자로 넣는다. 이미 있는 앱이면 `by`가 소유자여야 하고(아니면 `PermissionError`) 판은 켠 판보다 커야 한다(아니면 `app_registry.VersionConflict`).
  - `app_registry.is_agent(body: dict) -> bool`; `current()`는 에이전트 본문이면 `None`.

- [ ] **Step 1: 실패하는 시험 쓰기** (`tests/test_door_spec.py`)

```python
def test_default_alias_resolves_to_pickle_free():
    assert targets(LLMSpec(), "maru:default") == [Target("pickle", "pickle-general")]

def test_alias_lists_fallback_in_order():
    llm = LLMSpec.model_validate(SPEC)  # SPEC: elice 업스트림 + maru:review = [elice/gpt-5.6-luna, pickle/pickle-general]
    assert targets(llm, "maru:review") == [Target("elice", "gpt-5.6-luna"), Target("pickle", "pickle-general")]
    assert targets(llm, "elice/gpt-5.6-luna") == [Target("elice", "gpt-5.6-luna")]
    assert targets(llm, "gpt-5.6-luna") == [Target("elice", "gpt-5.6-luna")]  # 맨 이름, 하나뿐

def test_unknown_or_ambiguous_model_is_refused():
    with pytest.raises(UnknownModel): targets(LLMSpec(), "gpt-4o")
    with pytest.raises(UnknownModel): targets(TWO_UPSTREAMS_SAME_MODEL, "m")
    with pytest.raises(UnknownModel): targets(LLMSpec(), "pickle/gpt-5")  # pickle은 무료 모델만

def test_problems_record_level_by_sensitivity():
    assert llm_problems(LLMSpec(record="full"), "personal")[0][0] == "llm.record"
    assert llm_problems(LLMSpec(record="masked"), "personal") == []
    assert llm_problems(LLMSpec(), "sensitive")[0][0] == "llm"
    assert llm_problems(LLMSpec(record="full"), "public") == []

def test_problems_alias_target_and_url():
    p = llm_problems(LLMSpec.model_validate({"models": {"maru:x": {"use": ["nope/m"]}}}), "public")
    assert p and p[0][0] == "llm.models.maru:x.use.0"
    p = llm_problems(LLMSpec.model_validate({"upstreams": {"u": {"base_url": "http://x.example/v1", "models": {"m": {}}}}}), "public")
    assert p[0][0] == "llm.upstreams.u.base_url"  # https만

def test_app_definition_llm_is_optional_and_keeps_hash():
    app = load_app(ROOT / "apps" / <기존 앱 파일>)
    assert app.llm is None and app.content_hash() == <기존 해시를 시험 안에서 llm 없이 계산한 값과 같음>

def test_register_agent_then_load(session):
    register_agent(session, AgentApp.model_validate(AGENT), by=owner_id, at=AT)
    got = apps.load(session, "ribbon-agent")
    assert got.version == 1 and got.llm.record == "meta"
    assert app_registry.current(session, "ribbon-agent") is None  # 엔진 쪽은 모른다
    assert app_registry.OWNER in app_registry.roles_of(session, "ribbon-agent", owner_id)

def test_register_agent_requires_owner_and_higher_version(session):
    ... stranger → PermissionError; 같은 판 다시 → VersionConflict

def test_owner_console_skips_agent_apps(session):
    # 엔진 앱 하나 + 에이전트 앱 하나의 주인 → web.console.collect가 깨지지 않고 엔진 앱만 낸다
```

- [ ] **Step 2: 실패 확인** — Run: `uv run pytest tests/test_door_spec.py -q` / Expected: ImportError(`noticedelta.door`)
- [ ] **Step 3: 구현** — `door/spec.py`는 appspec을 import하지 않는다(appspec이 이것을 import). `AppDefinition`에 `llm: LLMSpec | None = None`(주석: 기본값이라 기존 해시 그대로), `_meaning_problems` 끝에서 `llm_problems`를 `Problem`으로 감싼다. `console.collect`는 `is_agent(vs[-1].body)`면 건너뛰고, `dashboard_api._version`은 에이전트 본문이면 `(None, enabled)`.
- [ ] **Step 4: 통과 확인** — Run: `uv run pytest tests/test_door_spec.py tests/test_appspec.py tests/test_app_registry.py tests/test_console.py tests/test_dashboard_api.py -q` / Expected: 모두 통과
- [ ] **Step 5: 커밋** — `feat(door): llm 칸과 에이전트 앱`

### Task 2: 표와 앱 키·비밀값

**Files:**
- Modify: `src/noticedelta/db/models.py`
- Create: `src/noticedelta/db/migrations/versions/0027_llm_door.py`, `src/noticedelta/door/keys.py`, `src/noticedelta/door/app_secrets.py`
- Test: `tests/test_door_keys.py` (마이그레이션은 기존 `tests/test_migrations.py`가 지킨다)

**Interfaces:**
- Produces (표):
  - `AppKeyRow` `app_key`: id ULID pk, app_id(64, index), label(50), kind(16: `secret`/`publishable`), token_hash(64, unique), prefix(12), created_by(32), created_at, last_used_at null, revoked_at null.
  - `AppSecretRow` `app_secret`: (app_id, name) pk, ciphertext Text, created_by, created_at, updated_at.
  - `AppNamesRow` `app_names`: app_id pk, ciphertext Text, count int, updated_by, updated_at.
  - `LlmCallRow` `llm_call`: id ULID pk, app_id, app_version, session(128) null, user_ref(32) null, step(64) null, prompt_name(100) null, prompt_fingerprint(12) null, alias(100) null, upstream(64) null, model(120) null, mode(8, 기본 `gateway`), stream bool, input_tokens/cached_input_tokens/cache_write_tokens/output_tokens/reasoning_tokens int 기본 0, cost_krw Float null, outcome(16), http_status int null, elapsed_ms int, ttft_ms int null, fallback_from(200) null, dropped_params JSON 기본 [], mask_counts JSON 기본 {}, discarded bool 기본 False, created_at. 색인 (app_id, created_at), (app_id, session), (app_id, step, created_at).
  - `LlmBodyRow` `llm_body`: call_id pk(26), level(8), request JSON, response JSON, expires_at.
- Produces (함수):
  - `keys.issue(session, app_id, label, *, kind="secret", by, at) -> tuple[AppKeyRow, str]` — 원문은 `mk_`(비밀)/`mp_`(공개) + `secrets.token_urlsafe(24)`, 해시만 저장, prefix는 원문 앞 8자.
  - `keys.resolve(session, token, *, at) -> AppKeyRow|None` — 끊긴 키는 None, `last_used_at`은 KST 날짜가 바뀔 때만 고친다.
  - `keys.revoke(session, app_id, key_id, *, at) -> bool`, `keys.of_app(session, app_id) -> list[AppKeyRow]`.
  - `app_secrets.put(session, cipher, app_id, name, value: str, *, by, at)`, `get(session, cipher, app_id, name) -> str|None`, `delete(...) -> bool`, `listed(session, app_id) -> list[dict]`(name, updated_at만). 이름 규칙 `^[a-z0-9][a-z0-9-]{0,62}$`, `~`로 시작하는 이름은 마루 내부용.
  - `app_secrets.put_names(session, cipher, app_id, people: list[dict], *, by, at)`, `get_names(session, cipher, app_id) -> list[dict]`.
  - `app_secrets.user_salt(session, cipher, app_id, *, at) -> bytes` — 없으면 32바이트를 만들어 `~user-salt`로 넣는다.

- [ ] **Step 1: 실패하는 시험 쓰기**

```python
def test_issue_returns_raw_once_and_stores_hash(session):
    row, raw = keys.issue(session, APP, "서버", by=OWNER, at=AT)
    assert (
        raw.startswith("mk_") and len(raw) > 30 and row.token_hash != raw and row.prefix == raw[:8]
    )
    assert keys.resolve(session, raw, at=AT).id == row.id


def test_publishable_prefix_and_revoked_key_fails(session):
    _, raw = keys.issue(session, APP, "웹", kind="publishable", by=OWNER, at=AT)
    assert raw.startswith("mp_")
    row, raw2 = keys.issue(session, APP, "서버", by=OWNER, at=AT)
    assert keys.revoke(session, APP, row.id, at=AT) and keys.resolve(session, raw2, at=AT) is None
    assert not keys.revoke(session, "other-app", row.id, at=AT)


def test_last_used_updates_once_per_kst_day(session): ...


def test_secret_roundtrip_never_lists_value(session, cipher):
    app_secrets.put(session, cipher, APP, "elice-luna", "sk-test-1", by=OWNER, at=AT)
    assert app_secrets.get(session, cipher, APP, "elice-luna") == "sk-test-1"
    assert "sk-test-1" not in json.dumps(app_secrets.listed(session, APP), default=str)
    assert session.get(AppSecretRow, (APP, "elice-luna")).ciphertext != "sk-test-1"


def test_secret_name_rules(session, cipher):
    with pytest.raises(ValueError):
        app_secrets.put(session, cipher, APP, "~user-salt", "x", by=OWNER, at=AT)
    with pytest.raises(ValueError):
        app_secrets.put(session, cipher, APP, "Bad Name", "x", by=OWNER, at=AT)


def test_user_salt_is_stable_and_hidden(session, cipher):
    a = app_secrets.user_salt(session, cipher, APP, at=AT)
    b = app_secrets.user_salt(session, cipher, APP, at=AT)
    assert a == b and len(a) == 32 and app_secrets.listed(session, APP) == []
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_door_keys.py -q` / Expected: ImportError
- [ ] **Step 3: 구현** — 표 5개와 마이그레이션 `0027`(down_revision `0026`). 해시는 `people.hash_token`.
- [ ] **Step 4: 통과 확인** — `uv run pytest tests/test_door_keys.py tests/test_migrations.py -q` / Expected: 통과(`diffs(engine) == []`)
- [ ] **Step 5: 커밋** — `feat(door): 앱 키·비밀값 표와 마이그레이션`

### Task 3: 사용량·금액·프롬프트 지문

**Files:** Create `src/noticedelta/door/usage.py` · Test `tests/test_door_usage.py`

**Interfaces:**
- Produces:
  - `Usage(input: int=0, cached_input: int=0, cache_write: int=0, output: int=0, reasoning: int=0)` frozen dataclass. `input`은 캐시 입력·캐시 쓰기를 **포함한** 공급자 보고값 그대로, `reasoning`은 `output`에 포함.
  - `read_usage(body: dict|None) -> Usage` — `prompt_tokens`, `completion_tokens`, `prompt_tokens_details.cached_tokens`, `cache_write_tokens`(맨 위 또는 `prompt_tokens_details.cache_write_tokens`), `completion_tokens_details.reasoning_tokens`. 임베딩 응답은 `prompt_tokens`만. 없거나 이상하면 0.
  - `cost_krw(u: Usage, price: Price|None) -> float|None` — `(input - cached_input) * price.input + cached_input * (price.cached_input if 있으면 else price.input) + output * price.output`, 모두 ÷ 1,000,000, 소수 4자리 반올림. 가격 없으면 None.
  - `fingerprint(body: dict) -> str` — `role`이 `system`·`developer`인 메시지의 content, `tools`, `response_format`를 `json.dumps(sort_keys=True, ensure_ascii=False, separators=(",",":"))`로 묶은 SHA-256 앞 12자.
  - `estimate_input_tokens(body: dict) -> int` — `messages`(임베딩은 `input`)를 JSON으로 만든 글자 수 × `llm.gateway.TOKENS_PER_CHAR`(0.7), 올림.

- [ ] **Step 1: 실패하는 시험 쓰기** (공급자 샘플은 `tests/fixtures/door/usage_*.json` 셋: 피클, 엘리스 캐시 쓰기, 추론 토큰)

```python
def test_pickle_usage():
    assert read_usage(load("usage_pickle.json")) == Usage(input=812, output=95)


def test_elice_cache_write():
    u = read_usage(load("usage_elice_cache.json"))
    assert (u.cached_input, u.cache_write) == (1024, 2048)


def test_reasoning_inside_output():
    u = read_usage(load("usage_reasoning.json"))
    assert u.reasoning == 640 and u.output == 900


def test_missing_usage_is_zero():
    assert read_usage({}) == Usage() and read_usage({"usage": "x"}) == Usage()


def test_cost_uses_cached_price():
    p = Price(input=304, cached_input=30, output=1827)
    assert cost_krw(Usage(input=1_000_000, cached_input=500_000, output=100_000), p) == round(
        500_000 * 304 / 1e6 + 500_000 * 30 / 1e6 + 100_000 * 1827 / 1e6, 4
    )
    assert cost_krw(Usage(input=10), None) is None


def test_fingerprint_ignores_user_messages_and_key_order():
    a = {"messages": [SYS, {"role": "user", "content": "가"}], "tools": TOOLS}
    b = {"tools": TOOLS, "messages": [SYS, {"role": "user", "content": "나"}]}
    assert fingerprint(a) == fingerprint(b) and len(fingerprint(a)) == 12
    assert fingerprint(a) != fingerprint({**a, "response_format": {"type": "json_object"}})
```

(샘플 JSON에서 `read_usage`는 응답 전체를 받고 `body["usage"]`를 읽는다.)

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_door_usage.py -q` / Expected: ImportError
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — 같은 명령 / Expected: 통과
- [ ] **Step 5: 커밋** — `feat(door): 사용량·금액·프롬프트 지문`

### Task 4: 이름 가명과 가리기

**Files:** Create `src/noticedelta/door/names.py`, `src/noticedelta/door/mask.py` · Test `tests/test_door_names.py`

**Interfaces:**
- Produces:
  - `names.Person(full: str, aliases: tuple[str, ...]=())`; `names.parse_people(raw) -> list[Person]` — 목록 50명까지, `full` 한글 2~5자, `aliases` 사람마다 5개·각 1~10자 한글. 아니면 `ValueError`(한국어 이유).
  - `names.batchim(ch: str) -> Literal["none","rieul","other"]` (종성 0 / 8(ㄹ) / 나머지).
  - `names.MaskBlocked(ValueError)`.
  - `names.Pseudonyms(people, *, seed: bytes, avoid: str="")` — `forward: dict[str,str]`(실제 표기 → 가명 표기), `ambiguous: set[str]`, `mask(text) -> tuple[str, int]`(바꾼 수; 바꾼 뒤에도 겹치는 표기가 남으면 `MaskBlocked`), `unmask(text) -> str`, `max_len: int`.
  - 표기 만들기: 사람마다 `full`, 이름(`full[1:]`, 2자 이상일 때), 별칭. 가명은 성 하나 + 이름과 같은 글자 수, **마지막 글자의 받침 갈래가 같게**. `full`·이름으로 시작하는 별칭은 앞부분만 가명으로 바꾸고 뒤는 그대로("민준이" → "서진이"). 그 밖의 별칭은 같은 글자 수·같은 받침 갈래의 가명. 둘 이상의 사람이 같은 표기를 가지면 그 표기는 `ambiguous`(바꾸지 않음).
  - 가명 고르기: `hmac(seed, full + "#" + n)`에서 결정적으로. 가명 표기가 실제 표기·다른 가명·`avoid`(이번 요청 글 전체)에 있으면 `n`을 올려 다시.
  - 바꾸기는 긴 표기 먼저 한 번에(정규식 alternation). 되돌리기도 같다.
  - `mask.Masker(pseudo: Pseudonyms|None, patterns: list[str])` — `mask_text(s) -> str`(이름 다음 정규식, 표는 호출 하나가 함께 씀), `unmask_text(s) -> str`, `counts: dict[str,int]`(`names`, `RRN`…), `active: bool`, `hold: int`(= max(가명 최대 길이, 14) - 1).
  - `mask.mask_messages(m: Masker, messages: list) -> list` — content가 글이거나 `[{"type":"text","text":...}]`, assistant의 `tool_calls[].function.arguments`도.
  - `mask.unmask_value(m: Masker, value) -> Any` — 글·목록·사전 안 모두.
  - `mask.StreamUnmasker(m: Masker)` — `feed(piece: str) -> str`, `flush() -> str`. 끝에서 `hold`자를 붙잡고, 잘린 지점에 걸친 가명이 있으면 그 시작까지 물린다.

- [ ] **Step 1: 실패하는 시험 쓰기**

```python
P = [Person("김민준", ("민준이",)), Person("이지수")]


def test_batchim_classes():
    assert (batchim("수"), batchim("준"), batchim("율")) == ("none", "other", "rieul")


def test_pseudonym_keeps_length_and_batchim():
    ps = Pseudonyms(P, seed=b"s")
    f = ps.forward["김민준"]
    g = ps.forward["민준"]
    assert len(f) == 3 and f[1:] == g and batchim(g[-1]) == "other"
    assert batchim(ps.forward["지수"][-1]) == "none"


def test_particles_stay_correct_roundtrip():
    ps = Pseudonyms(P, seed=b"s")
    text = "민준이가 지수를 불렀다. 김민준은 웃었다."
    masked, n = ps.mask(text)
    assert "민준" not in masked and "지수" not in masked and n == 3
    assert ps.unmask(masked) == text


def test_same_session_same_pseudonym():
    assert Pseudonyms(P, seed=b"s").forward == Pseudonyms(P, seed=b"s").forward
    assert Pseudonyms(P, seed=b"s").forward != Pseudonyms(P, seed=b"t").forward


def test_pseudonym_avoids_text_already_present():
    ps = Pseudonyms(P, seed=b"s")
    taken = ps.forward["김민준"]
    assert Pseudonyms(P, seed=b"s", avoid=f"{taken} 씨").forward["김민준"] != taken


def test_shared_given_name_blocks_when_left_alone():
    two = [Person("김민준"), Person("박민준")]
    ps = Pseudonyms(two, seed=b"s")
    assert "민준" in ps.ambiguous
    assert "김민준" not in ps.mask("김민준과 박민준")[0]
    with pytest.raises(MaskBlocked):
        ps.mask("민준이가 왔다")


def test_parse_people_limits():
    with pytest.raises(ValueError):
        parse_people([{"full": "A"}])
    with pytest.raises(ValueError):
        parse_people([{"full": "김민준"}] * 51)


def test_masker_names_and_patterns_unmask_tool_args():
    m = Masker(Pseudonyms(P, seed=b"s"), ["PHONE"])
    msgs = mask_messages(
        m,
        [
            {"role": "user", "content": "김민준 010-1234-5678"},
            {"role": "assistant", "tool_calls": [{"function": {"arguments": '{"to":"김민준"}'}}]},
        ],
    )
    assert "김민준" not in json.dumps(
        msgs, ensure_ascii=False
    ) and "010-1234-5678" not in json.dumps(msgs)
    assert m.counts == {"names": 2, "PHONE": 1}
    assert m.unmask_text(msgs[0]["content"]) == "김민준 010-1234-5678"


def test_stream_unmasker_handles_split_pseudonym():
    m = Masker(Pseudonyms(P, seed=b"s"), [])
    masked = m.mask_text("민준이가 왔다")
    su = StreamUnmasker(m)
    out = "".join(su.feed(c) for c in masked) + su.flush()
    assert out == "민준이가 왔다"
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_door_names.py -q` / Expected: ImportError
- [ ] **Step 3: 구현** — 성 목록·글자 목록은 `names.py` 맨 위 상수(성 10개, 앞 글자 20개, 받침 갈래별 끝 글자 각 12개 이상). 정규식 가리기는 `llm.harness.PII_PATTERNS`를 고른 종류만 걸고, 되돌리기는 `llm.harness.unmask`.
- [ ] **Step 4: 통과 확인** — 같은 명령 / Expected: 통과
- [ ] **Step 5: 커밋** — `feat(door): 한국어 이름 가명과 가리기`

### Task 5: 기록 쓰기·보관·잊어 줘

**Files:** Create `src/noticedelta/door/record.py` · Modify `src/noticedelta/retention.py` (`Purged.llm_calls`, `purge`가 `record.purge` 호출) · Test `tests/test_door_record.py`

**Interfaces:**
- Consumes: `LlmCallRow`, `LlmBodyRow`(Task 2), `apps.load`(Task 1).
- Produces:
  - `record.Call` dataclass — `LlmCallRow`의 칸과 같은 이름(id·created_at 포함), 그리고 `body: tuple[str, dict, dict]|None`(level, request, response).
  - `record.user_ref(salt: bytes, user: str) -> str` — HMAC-SHA256 앞 32 hex.
  - `record.Writer(factory, *, cap=10_000, batch=200, interval=1.0)` — `put(call: Call) -> None`(막지 않음), `flush() -> int`(지금 큐를 다 써 보고 쓴 수), `dropped: int`, `start()`(데몬 스레드, 처음 `put`에서 자동). DB 실패면 그 묶음을 큐 앞으로 되돌리고, 큐가 cap을 넘는 만큼 오래된 것부터 버리며 센다. body가 있으면 `expires_at = created_at + retention_days`는 Call에 `retention_days`로 실어 보낸다.
  - `record.purge(session, *, now) -> int` — 앱마다 `apps.load(...).llm.retention_days`(앱이 없으면 30) 지난 `llm_call`, `expires_at <= now`인 `llm_body`를 지운다. 지운 호출 수.
  - `record.forget(session, app_id, ref: str) -> int` — 그 `user_ref`의 호출 `user_ref = NULL`, 그 호출들의 `llm_body` 삭제. 고친 수.
  - `record.discard(session, app_id, call_id) -> bool`.

- [ ] **Step 1: 실패하는 시험 쓰기**

```python
def test_user_ref_is_stable_and_not_raw(): r = user_ref(b"k"*32, "a@b.kr"); assert r == user_ref(b"k"*32, "a@b.kr") and "a@b" not in r and len(r) == 32
def test_writer_batches_and_flushes(factory): w = Writer(factory); [w.put(call(i)) for i in range(5)]; assert w.flush() == 5 and count_rows(factory) == 5
def test_writer_requeues_on_db_failure(factory):
    flaky = Flaky(factory, fail_times=1); w = Writer(flaky); w.put(call(1))
    assert w.flush() == 0 and w.flush() == 1 and w.dropped == 0
def test_writer_drops_oldest_over_cap(): w = Writer(always_failing, cap=3); [w.put(call(i)) for i in range(5)]; w.flush(); assert w.dropped == 2
def test_body_written_only_with_level(factory): ... meta Call → llm_body 0줄; masked Call → 1줄, expires_at = created_at + 30일
def test_purge_respects_app_retention(factory): ... 앱 retention_days=7 → 8일 된 줄 지움, 다른 앱(기본 30) 8일 된 줄 남김
def test_forget_clears_ref_and_bodies(factory): ... forget 뒤 그 ref의 user_ref is None, body 0줄, 다른 사람 줄 그대로
def test_retention_purge_reports_llm_calls(factory): assert retention.purge(s, now=...).llm_calls == 1
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_door_record.py -q` / Expected: ImportError
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — `uv run pytest tests/test_door_record.py tests/test_retention.py -q` / Expected: 통과
- [ ] **Step 5: 커밋** — `feat(door): 호출 기록 쓰기와 보관`

### Task 6: 예산

**Files:** Create `src/noticedelta/door/budget.py` · Test `tests/test_door_budget.py`

**Interfaces:**
- Consumes: `LlmCallRow`(합계 읽기), `app_registry.daily_tokens`, `DoorBudget`(Task 1), `Target`.
- Produces:
  - `budget.Blocked(Exception)` — `.reason`: `daily_krw`·`monthly_krw`·`app_daily_tokens`·`door_daily_tokens`·`session_calls`·`optional_step`.
  - `budget.Spend(factory, *, door_daily_tokens: int, clock)`:
    - `check(app_id: str, b: DoorBudget, target: Target, *, step: str|None, session: str|None, estimate_tokens: int, estimate_krw: float|None) -> None` — 막으면 `Blocked`.
    - `add(app_id, target, *, tokens: int, krw: float|None, session: str|None) -> None`.
  - 규칙: 앱 합계는 처음 쓸 때 DB에서 읽는다(KST 오늘·이번 달 `cost_krw` 합, 오늘 `upstream == "pickle"` 토큰 합). 날·달이 바뀌면 0부터. 읽기에 실패하면 "모름"으로 두고 다음 호출에 다시 읽는다.
    - `pickle` 대상: 앱 하루 토큰(`app_registry.daily_tokens` 또는 20,000) · 문 전체 하루 토큰을 넘을 어림이면 막는다.
    - 금액: 쓴 금액 + 어림 > 상한이면 막는다. **선택 단계**(`step in optional_steps`)는 상한의 80%에서 막고, 합계를 모를 때도 막는다(필수 단계는 모를 때 보낸다).
    - `max_calls_per_session`: 세션이 있을 때만, 메모리에 세션 1만 개까지(오래된 것부터 잊음).

- [ ] **Step 1: 실패하는 시험 쓰기**

```python
def test_daily_krw_blocks_before_send(): s = spend(); s.add(APP, ELICE, tokens=10, krw=2_900, session=None)
    with pytest.raises(Blocked) as e: s.check(APP, DoorBudget(daily_krw=3000), ELICE, step=None, session=None, estimate_tokens=100, estimate_krw=200)
    assert e.value.reason == "daily_krw"
def test_optional_step_blocked_at_80_percent(): ... 2_500 쓴 뒤 step="웹 확인" → optional_step, step="초안" → 통과
def test_unknown_total_blocks_only_optional(): ... DB 읽기 실패 factory → optional 막힘, 필수 통과
def test_pickle_app_and_door_tokens(): ... app_daily_tokens 20,000 근처, door_daily_tokens 넘음
def test_session_call_cap(): ... max_calls_per_session=2 → 세 번째 session_calls
def test_totals_loaded_from_db_and_reset_next_kst_day(): ... DB에 오늘 1,000원 → 상한 1,100에 어림 200 막힘; 시계를 다음 날(KST)로 → 통과
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_door_budget.py -q` / Expected: ImportError
- [ ] **Step 3: 구현** — 잠금 하나(`threading.Lock`)로 합계를 지킨다. 프로세스가 하나라는 가정을 모듈 docstring에 적는다.
- [ ] **Step 4: 통과 확인** — 같은 명령 / Expected: 통과
- [ ] **Step 5: 커밋** — `feat(door): 예산 막기`

### Task 7: 업스트림 보내기

**Files:** Create `src/noticedelta/door/upstream.py` · Test `tests/test_door_upstream.py`

**Interfaces:**
- Consumes: `Target`, `LLMSpec`, `app_secrets.get`.
- Produces:
  - `upstream.BadAddress(ValueError)`; `check_address(url: str, resolve: Callable[[str], list[str]]) -> None` — `https`만, 호스트가 IP면 그것, 아니면 `resolve(host)`의 모든 주소가 `ipaddress.ip_address(a).is_global`이어야 한다. 실패하면 `BadAddress`.
  - `upstream.system_resolve(host) -> list[str]` (`socket.getaddrinfo`).
  - `upstream.Endpoint(target: Target, url: str, key: str, timeout_s: float, drop: tuple[str,...], price: Price|None)`; `endpoint(llm, target, *, secret: Callable[[str], str|None], pickle_key: str, pickle_base: str) -> Endpoint` — `pickle`은 마루 키·주소, 개발자 업스트림은 `key` 이름으로 비밀값. 비밀값이 없으면 `MissingSecret(ValueError)`.
  - `upstream.prepare(body: dict, ep: Endpoint) -> tuple[dict, list[str]]` — `model`을 대상 모델로, `drop` 파라미터를 빼고(뺀 이름 목록), 나머지는 그대로.
  - `upstream.Outcome` 상수 `CONNECT`·`TIMEOUT`·`UPSTREAM_5XX`.
  - `async upstream.send(client: httpx.AsyncClient, eps: list[Endpoint], path: str, body: dict, *, resolve, stream: bool, trusted: set[str]) -> Sent` — 대상마다: 주소 검사(`trusted` 업스트림은 건너뜀) → 보내기. 연결 실패(`httpx.ConnectError`)는 같은 대상에 한 번 더. 5xx·`httpx.TimeoutException`은 다음 대상이 있으면 넘기고 아니면 그 결과. 4xx·2xx는 바로 돌려준다. `Sent(response: httpx.Response|None, endpoint: Endpoint, dropped: list[str], fallback_from: list[str], error: str|None)`; 스트림이면 `client.send(req, stream=True)`로 열린 응답(닫는 일은 부른 쪽).

- [ ] **Step 1: 실패하는 시험 쓰기** (`httpx.MockTransport`로 업스트림)

```python
def test_check_address_rules():
    check_address("https://api.example.com/v1", lambda h: ["93.184.216.34"])
    for url, ips in [("http://api.example.com/v1", ["93.184.216.34"]), ("https://x.example/v1", ["10.0.0.5"]),
                     ("https://127.0.0.1/v1", []), ("https://x.example/v1", ["93.184.216.34", "169.254.169.254"])]:
        with pytest.raises(BadAddress): check_address(url, lambda h: ips)
def test_prepare_drops_listed_params(): body, dropped = prepare({"model": "maru:review", "temperature": 0}, EP_DROP_TEMP); assert body == {"model": "gpt-5.6-luna"} and dropped == ["temperature"]
async def test_connect_error_retried_once_same_target(): ... 첫 요청 ConnectError, 둘째 200 → fallback_from == [], 요청 2번
async def test_5xx_falls_back_to_next_target(): ... elice 503, pickle 200 → endpoint.target.upstream == "pickle", fallback_from == ["elice/gpt-5.6-luna"]
async def test_4xx_is_returned_without_fallback(): ... elice 400 → 응답 400, pickle 안 부름
async def test_last_target_5xx_returned_as_is(): ... 대상 하나 502 → 응답 502
async def test_private_upstream_refused_before_send(): ... resolve가 10.0.0.1 → error == "bad_address", 요청 0번
def test_missing_secret(): with pytest.raises(MissingSecret): endpoint(LLM, ELICE, secret=lambda n: None, pickle_key="p", pickle_base=PB)
```

(async 시험은 `anyio`로 돌린다: 기존 `tests/test_mcp_http.py`가 쓰는 방식을 따른다 — `pytest.mark.anyio`가 없으면 `anyio.run` 감싸기.)

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_door_upstream.py -q` / Expected: ImportError
- [ ] **Step 3: 구현** — 리다이렉트는 따르지 않는다(`follow_redirects=False`). 시간 한도 `httpx.Timeout(connect=10, read=ep.timeout_s, write=30, pool=10)`.
- [ ] **Step 4: 통과 확인** — 같은 명령 / Expected: 통과
- [ ] **Step 5: 커밋** — `feat(door): 업스트림 보내기와 주소 검사`

### Task 8: 통로 (스트리밍 아닌 호출)

**Files:** Create `src/noticedelta/door/proxy.py` · Modify `src/noticedelta/web/app.py`(`door: DoorConfig | None = None` 받기, 붙이기), `scripts/web.py`(`NOTICEDELTA_DOOR=1`이면 `DoorConfig.from_env()`) · Test `tests/test_door_proxy.py`

**Interfaces:**
- Consumes: Task 1~7 전부.
- Produces:
  - `proxy.DoorConfig` dataclass: `transport: httpx.AsyncBaseTransport|None=None`, `resolve=system_resolve`, `pickle_key=""`, `pickle_base=PICKLE_BASE_URL`, `door_daily_tokens=300_000`, `key_rate=120`, `app_concurrency=8`, `max_streams=32`, `queue_cap=10_000`; `from_env()`는 `PICKLE_API_KEY`, `PICKLE_BASE_URL`, `NOTICEDELTA_DOOR_DAILY_TOKENS`.
  - `proxy.attach(app: FastAPI, factory, cipher, cfg: DoorConfig, *, clock) -> Door`; `app.state.door = Door`(시험이 `door.writer.flush()`를 부른다).
  - `proxy.Ctx` — 요청 하나의 앱·키·머리 값(`session`, `user_ref`, `step`, `prompt_name`, `people`).
  - 응답 머리 `X-Maru-Call: <기록 id>`.
  - `/v1/maru/calls/{id}/discard`(POST), `/v1/maru/forget`(POST `{user}`) — 앱 비밀 키로.
- 흐름(`/v1/chat/completions`): 키(`mk_`만; `mp_`면 401 `publishable_key`) → 키마다 분당 한도(429 `blocked_limit`) → `apps.load`(없으면 401) → `sensitive`면 403 `sensitive_app` → 머리 검사(400 `bad_header`) → `targets`(404 `model_not_found`) → 앱 동시 한도(429 `blocked_limit`) → 예산 `check`(429 `blocked_budget`, message에 reason) → 가리기(`Masker`, seed = `user_salt + (session or call_id)`, avoid = 요청 메시지 글; `MaskBlocked`면 422 `blocked_mask`) → `send` → 응답 되돌리기(`unmask_value`로 `choices[].message.content`와 `tool_calls`) → 사용량·금액·끝난 방식 → `Spend.add` → `Writer.put` → 답.
  - 끝난 방식: 2xx면 `finish_reason == "length"` → `length`; `message.refusal` → `refusal`; content 비고 tool_calls 없음 → `empty`; `response_format.type`이 `json_schema`·`json_object`인데 content가 JSON이 아님 → `invalid_json`; 아니면 `ok`. 4xx `rejected`, 5xx `upstream_error`, 시간 초과 `timeout`(504로 OpenAI 모양 오류), 연결 실패·주소 거절 `upstream_error`(502). 막힌 것은 `blocked_*`(업스트림 안 감, 토큰 0).
  - `blocked_limit`은 키마다 1분에 한 줄만 기록한다.
  - 기록 수준 `masked`면 body = (가린 요청 메시지, 가린 응답), `full`이면 원래 것. 앱 정의가 허용하는 수준만(Task 1 검사가 막지만 여기서도 `public`이 아니면 `full`을 `masked`로 낮춘다).
  - `/v1/embeddings`: 같은 길에서 가리기만 건너뛴다(벡터가 세션마다 달라지면 검색이 깨진다 — 모듈 docstring에 적는다). 끝난 방식은 2xx `ok`.
  - `/v1/models`: `{"object":"list","data":[{"id": 별칭 또는 "업스트림/모델", "object":"model","owned_by":"maru"}...]}` — 별칭(없으면 `maru:default`) 다음 등록 모델, `pickle/pickle-general`.

- [ ] **Step 1: 실패하는 시험 쓰기** (가짜 업스트림 = `httpx.MockTransport` 처리기가 받은 요청을 목록에 담고 정해 둔 응답을 준다; 앱 = 에이전트 앱 + 비밀 키)

```python
def test_chat_passthrough_records_meta_only(door):
    r = door.post(CHAT, json={"model": "maru:default", "messages": [{"role": "user", "content": "안녕"}]}, headers=key() | {"X-Maru-Session": "run-1", "X-Maru-Step": "초안"})
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == UPSTREAM_TEXT
    assert door.sent[0]["model"] == "pickle-general" and door.sent_url[0].startswith(PICKLE_BASE)
    row = door.calls()[0]
    assert (row.session, row.step, row.outcome, row.upstream, row.input_tokens) == ("run-1", "초안", "ok", "pickle", 812)
    assert r.headers["x-maru-call"] == row.id and door.bodies() == []
def test_publishable_key_and_bad_key_refused(door): ... mp_ → 401 code publishable_key; 틀린 키 → 401
def test_sensitive_app_refused(door): ... 403 code sensitive_app, 업스트림 0번
def test_unknown_model_404_openai_shape(door): r = ...; assert r.status_code == 404 and r.json()["error"]["code"] == "model_not_found"
def test_header_limits(door): ... X-Maru-Step 65자 → 400 bad_header; X-Maru-Names 51명 → 400
def test_names_masked_upstream_and_unmasked_back(door):
    # 앱 이름 명단 [김민준]; 업스트림은 받은 user 글을 그대로 되돌려 주는 처리기
    r = door.post(CHAT, json={... "content": "김민준에게 안내문을 써 줘"}, headers=key() | {"X-Maru-Session": "s1"})
    assert "김민준" not in json.dumps(door.sent[0], ensure_ascii=False)
    assert "김민준" in r.json()["choices"][0]["message"]["content"]
    assert door.calls()[0].mask_counts == {"names": 1}
def test_names_header_merges_with_app_list(door): ... X-Maru-Names(base64url JSON [{"full":"이지수"}]) → 둘 다 가려짐
def test_ambiguous_name_blocks_with_422(door): ... 422 blocked_mask, 업스트림 0번, 기록 outcome blocked_mask
def test_budget_block_is_recorded_and_not_sent(door): ... daily_krw 상한을 넘게 add 해 둔 뒤 → 429 blocked_budget, 업스트림 0번
def test_upstream_400_passed_through(door): ... 업스트림 400 본문 그대로, outcome rejected
def test_fallback_recorded(door): ... maru:review에서 elice 503 → pickle 200, fallback_from == "elice/gpt-5.6-luna"
def test_invalid_json_outcome(door): ... response_format json_object, 업스트림 content "아니요" → invalid_json
def test_full_record_downgraded_for_personal_app(door): ... 본문 기록이 masked
def test_user_ref_hashed(door): ... X-Maru-User "a@b.kr" → user_ref는 32 hex, "a@b" 없음
def test_discard_and_forget_with_app_key(door): ... discard → discarded True; forget {"user":"a@b.kr"} → user_ref None
def test_models_lists_aliases(door): ... ids == ["maru:default", "maru:review", "elice/gpt-5.6-luna", "pickle/pickle-general"]
def test_embeddings_passthrough_not_masked(door): ... 이름이 그대로 업스트림에, 기록 outcome ok
def test_key_rate_limit(door_small_rate): ... rate 2 → 셋째 429 blocked_limit
def test_door_off_by_default(): create_app(factory) → POST /v1/chat/completions 404
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_door_proxy.py -q` / Expected: ImportError
- [ ] **Step 3: 구현** — 라우트는 `async def`. DB 일은 `anyio.to_thread.run_sync`로. 업스트림 클라이언트는 `Door`가 하나 갖는다(`httpx.AsyncClient(transport=cfg.transport, follow_redirects=False)`). 본문은 1 MB를 넘으면 413.
- [ ] **Step 4: 통과 확인** — `uv run pytest tests/test_door_proxy.py tests/test_web.py -q` / Expected: 통과
- [ ] **Step 5: 커밋** — `feat(door): OpenAI 호환 통로와 기록`

### Task 9: 스트리밍

**Files:** Create `src/noticedelta/door/stream.py` · Modify `src/noticedelta/door/proxy.py` · Test `tests/test_door_stream.py`

**Interfaces:**
- Consumes: `StreamUnmasker`, `read_usage`, `Sent`(열린 응답).
- Produces:
  - `stream.Relay(masker: Masker|None, *, keep_usage: bool, keep_text: bool, clock)` — `feed_line(line: str) -> list[str]`(내보낼 SSE 줄들, 각 `"data: ...\n\n"`), `finish() -> list[str]`(남은 글 조각 + `data: [DONE]`), 그리고 다 읽은 뒤 `usage: Usage`, `finish_reason: str|None`, `text: str`(keep_text일 때), `tool_calls: bool`, `ttft_ms: int|None`.
  - 규칙: 업스트림에 `stream_options.include_usage = true`를 넣어 보낸다. 개발자가 청하지 않았으면(`keep_usage=False`) `choices == []`이고 `usage`만 있는 조각은 내보내지 않는다. 가리기가 켜져 있으면 선택지마다·tool call마다 `StreamUnmasker`로 `delta.content`와 `delta.tool_calls[].function.arguments`를 되돌리고, `finish_reason`이 온 조각에서 그 선택지의 남은 글을 붙여 내보낸다. 가리기가 꺼져 있으면 줄을 그대로 넘긴다(읽기만).
  - 끝난 방식: `finish_reason`으로 Task 8과 같은 규칙(`invalid_json`은 모은 글로). 클라이언트가 끊으면 업스트림 응답을 닫고 `client_closed`. 업스트림이 중간에 끊기거나 읽기 시간을 넘으면 `timeout`/`upstream_error`.

- [ ] **Step 1: 실패하는 시험 쓰기**

```python
def test_stream_passthrough_and_usage_recorded(door): ... SSE 3조각 + 사용량 조각 + [DONE]; 클라이언트가 받은 조각에 사용량 조각 없음; door.sent[0]["stream_options"] == {"include_usage": True}; 기록 output_tokens == 95, stream True, ttft_ms 있음
def test_stream_keeps_usage_when_client_asked(door): ... stream_options.include_usage 줬으면 사용량 조각도 받음
def test_stream_unmasks_pseudonym_split_across_chunks(door): ... 업스트림이 가명을 "서"/"진이가"처럼 두 조각으로 나눠 보냄 → 클라이언트가 이어 붙인 글 == "민준이가 왔다"
def test_stream_unmasks_tool_call_arguments(door): ... arguments 조각에 가명 → 실명
def test_stream_without_usage_chunk(door): ... 사용량 조각 없음 → 200, 기록 토큰 0, outcome ok
def test_stream_length_finish(door): ... finish_reason "length" → outcome length
def test_relay_unit_flushes_on_finish(): r = Relay(masker, keep_usage=False, keep_text=True, clock=...); ...; assert "".join(...) 되돌린 글
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_door_stream.py -q` / Expected: ImportError
- [ ] **Step 3: 구현** — `StreamingResponse(media_type="text/event-stream")`. 생성기의 `finally`에서 응답을 닫고 기록을 넣는다. 전체 동시 스트림 한도는 `Door`의 세마포어(넘으면 429 `blocked_limit`).
- [ ] **Step 4: 통과 확인** — `uv run pytest tests/test_door_stream.py tests/test_door_proxy.py -q` / Expected: 통과
- [ ] **Step 5: 커밋** — `feat(door): 스트리밍 통로`

### Task 10: 관리 API (에이전트 앱·키·비밀값·이름 명단)

**Files:** Create `src/noticedelta/door/api.py` · Modify `src/noticedelta/web/app.py`(door가 켜졌을 때 `api.attach`) · Test `tests/test_door_api.py`

**Interfaces:**
- Consumes: `dashboard_api.Guard`, `console_api.json_body`, `dashboard_api.error`, Task 1·2.
- Produces (모두 `Authorization: Bearer <내 링크 토큰>`, `cache-control: no-store`):
  - `POST /api/console/agent-apps` — 본문 = 에이전트 앱 JSON(`owner`는 무시하고 부른 사람). 처음이면 소유자로 넣고 판을 켠다. 문제가 있으면 400 `{"error", "problems": [...]}`. 남의 앱이면 403, 판이 낮으면 409.
  - `GET /api/console/apps/{app}/llm` — 멤버. `{"owner": bool, "keys": [...], "secrets": [{name, updated_at}], "names": count, "dropped": door.writer.dropped}`(키는 id·label·kind·prefix·날짜만).
  - `POST /api/console/apps/{app}/llm/keys` `{label, kind}` — 주인만. 원문 `token`은 이 응답에서 한 번만.
  - `POST /api/console/apps/{app}/llm/keys/{id}/revoke` — 주인만.
  - `PUT /api/console/apps/{app}/llm/secrets/{name}` `{value}` / `DELETE` 같은 주소 — 주인만. 값은 어떤 응답에도 없다.
  - `PUT /api/console/apps/{app}/llm/names` `{people: [...]}` — 주인만, `parse_people` 검사, 응답은 `{"count": n}`.

- [ ] **Step 1: 실패하는 시험 쓰기**

```python
def test_create_agent_app_makes_caller_owner(api): r = api.post("/api/console/agent-apps", json=AGENT, headers=bearer(t["alice"])); assert r.status_code == 200; assert OWNER in roles(alice)
def test_agent_app_problems_400(api): ... record full + personal → 400, problems[0]["path"] == "llm.record"
def test_other_person_cannot_overwrite(api): ... bob이 같은 id 판 2 → 403
def test_issue_key_once_and_list_hides_token(api): ... 응답 token mk_…; GET 목록에 token·token_hash 없음
def test_manager_cannot_issue_or_set_secret(api): ... 403
def test_secret_value_never_returned(api): ... PUT 뒤 GET 응답 글에 값 없음, DELETE 뒤 목록 비움
def test_names_put_validates_and_counts(api): ... 잘못된 이름 400; 맞으면 {"count": 2}
def test_issued_key_works_on_v1(api): ... 만든 키로 /v1/models 200
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_door_api.py -q` / Expected: ImportError 또는 404
- [ ] **Step 3: 구현** — 라우트 꼴은 `web/runner_api.py`를 따른다(본문 읽기 전에 `guard.check(..., write=True)`, 주인 확인).
- [ ] **Step 4: 통과 확인** — `uv run pytest tests/test_door_api.py -q` 그리고 전체 `uv run pytest -q` / Expected: 통과, `uv run ruff check .` 깨끗
- [ ] **Step 5: 커밋** — `feat(door): 관리 API`
