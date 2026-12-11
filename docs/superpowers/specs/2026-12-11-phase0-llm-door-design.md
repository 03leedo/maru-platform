# 0단계: LLM 문과 기록 — 세부 설계 (2026-12-11)

| 항목 | 내용 |
|---|---|
| 상태 | **초안. 작성자 승인 전.** 승인 뒤 계획(writing-plans)을 쓰고 만든다. |
| 위 문서 | [공통 바닥 설계 3판](2026-12-11-agent-base-design.md) 7장의 0단계, 8.0. 작성자가 3판과 "LLM 문과 기록 먼저"를 승인했다(2026-12-11). |
| 참고 | [팀 프로젝트 조사](../../research/2026-12-11-ktc4-agent-survey.md) 5장의 코드(충남대 2팀 `llm/usage.py`, 부산대 3팀 `llm_usage.py`, 전남대 4팀 `ops/**`, 강원대 2팀 `childCode/`, 강원대 4팀 `tracing.py`) |

## 1. 끝났다고 보는 것

1. 개발자가 OpenAI SDK의 `base_url`과 키만 바꾸면 채팅 호출(스트리밍, 도구 호출, 구조화 출력 포함)이 마루를 지나 공급자로 가고 답이 그대로 돌아온다.
2. 호출마다 기록 한 줄이 남는다. 기본은 원문 없이 숫자와 분류만이다. 콘솔에서 실행 목록, 실행 하나, 흐름 묶음, 자동 진단, 금액을 본다.
3. 예산(금액·토큰·실행당 호출 수)을 넘을 호출은 보내기 전에 막고, 막은 이유가 기록에 남는다.
4. 등록한 사람 이름은 받침이 같은 가명으로 바꿔 보내고 답에서 되돌린다. 바꾸기에 실패하면 보내지 않는다.
5. 기록을 OpenTelemetry로 개발자가 정한 주소에 내보내고, 이미 OpenTelemetry로 계측한 앱의 기록을 받는다(옆에서 기록 모드).
6. **실제 팀 저장소 둘(리본, 느링고)에 로컬에서 붙여**, 붙이는 데 고친 줄 수와 마루가 대신하게 된 코드 줄 수를 [findings](../../research/findings.md)에 적는다. 그 저장소의 원격은 지워 두었고 푸시는 막혀 있다. 원격은 절대 건드리지 않는다(작성자).

## 2. 범위

**넣는 것**
- `POST /v1/chat/completions`(스트리밍 포함), `GET /v1/models`, `POST /v1/embeddings`(그대로 넘기고 기록만).
  - 임베딩을 넣는 이유: 조사한 팀들은 같은 주소 설정으로 임베딩도 부른다(경북대 5팀 `AI_EMBEDDING_BASE_URL`, 부산대 4팀). base_url을 바꿨는데 임베딩만 404가 나면 붙이자마자 깨진다.
- 앱 키(비밀 키·공개 키), 앱 비밀값 저장소, 업스트림 등록, 모델 별칭과 대체 모델.
- 기록(meta·masked·full), 원 단위 금액, 예산, 재시도 규칙, 이름 가리기.
- 콘솔: 요약, 실행 목록, 실행 하나, 흐름, 진단, 설정(키·업스트림·이름 명단).
- OpenTelemetry 내보내기와 받기.
- 5분 시작 문서와 그 예시를 돌리는 시험. 3.3 검증.

**뺀 것 (다음으로)**
- `POST /v1/messages`(Anthropic 형식), OpenAI Responses API(`/v1/responses`), 음성(STT·TTS). 문서에 "이것은 공급자를 바로 부른다"고 적는다.
- 러너가 기관 안에서 여는 LLM 문(민감 앱용). 0단계에서는 `sensitive` 앱의 요청을 서버 LLM 문이 거절하고 이유를 알린다.
- 품질 시험·근거 대조(1단계). 단, 1단계가 쓸 재료(프롬프트 지문, 단계, 끝난 방식)는 0단계 기록에 다 남긴다.

## 3. 개발자가 보는 모습

```python
from openai import OpenAI

client = OpenAI(
    base_url="https://maru-api.pusan.dev/v1",
    api_key=os.environ["MARU_KEY"],            # 앱 비밀 키 mk_...
    default_headers={"X-Maru-User": user_id},  # 선택
)
client.chat.completions.create(
    model="maru:default",                       # 별칭, 또는 "elice/gpt-5.6-luna"
    messages=[...],
    extra_headers={"X-Maru-Session": run_id, "X-Maru-Step": "초안"},
)
```

- LangChain `ChatOpenAI(base_url=..., api_key=..., default_headers=...)`, Spring AI `spring.ai.openai.base-url`, httpx 직접 호출도 같은 두 값만 바꾼다. 문서에 넷 다 예시를 둔다.
- 머리는 모두 선택이다. 없으면 세션은 호출마다 새로, 단계는 `unnamed`.
  - `X-Maru-Session`, `X-Maru-User`, `X-Maru-Step`, `X-Maru-Prompt`(`summary@3`), `X-Maru-Names`(이번 호출에만 쓸 이름 목록, base64url JSON. 머리에 한글을 바로 못 싣기 때문).
- `X-Maru-Names`는 이름 50개, 4 KB까지. 넘으면 400.
- 마루가 내는 오류는 OpenAI 모양(`{"error": {"message", "type", "code"}}`)으로 준다. SDK가 그대로 읽고, `code`에 `blocked_budget` 같은 마루 사유를 싣는다. 업스트림의 오류는 상태와 본문을 그대로 넘긴다.
- 응답 머리에 `X-Maru-Call`(기록 id)을 단다. 개발자가 "결과를 안 씀"을 붙일 때 쓴다(`POST /api/llm/calls/{id}/discard`).
- 마루가 안 될 때 공급자로 바로 가는 개발자 쪽 대체 예시를 문서에 둔다.

## 4. 앱과 설정

### 4.1 에이전트 앱 (Claude가 정함)

지금 앱 정의는 수집 출처·엔진·구독자·알림이 꼭 있어야 한다. 리본 같은 앱은 출처가 없다. 그래서 **`llm` 칸이 있으면 `sources`·`engine`·`subjects`·`alerts`를 비워도 되게** 한다("에이전트 앱"). 나중 단계에서 같은 앱에 출처(검색)·기억을 더한다.

- 비어 있는 칸은 기본값(None)이라 기존 앱의 내용 해시는 그대로다(지금 `agent`·`dashboard`·`search`와 같은 방식).
- 엔진을 쓰는 곳(수집, 판정, 대시보드)은 에이전트 앱을 건너뛰어야 한다. 어디를 막아야 하는지는 만드는 사람이 찾고 시험으로 지킨다.
- 만드는 길은 지금과 같다(MCP `save_app`, 콘솔). `save_app`이 `llm` 칸을 받게 넓힌다.
- `llm` 칸을 바꾸는 것은 새 판을 켜는 일이다. 모델 바꾸기의 이력이 판으로 남고, 1단계의 "켜기 전 시험"이 같은 자리에 붙는다.

### 4.2 `llm` 칸

```json
"llm": {
  "record": "meta",
  "retention_days": 30,
  "models": {
    "maru:default": {"use": ["pickle/pickle-general"]},
    "maru:review":  {"use": ["elice/gpt-5.6-luna", "pickle/pickle-general"]}
  },
  "upstreams": {
    "elice": {
      "base_url": "https://api.example-elice/v1",
      "models": {
        "gpt-5.6-luna": {
          "key": "elice-luna",
          "price_krw_per_m": {"input": 304, "cached_input": 30, "output": 1827},
          "drop_params": []
        }
      }
    }
  },
  "budget": {"daily_krw": 3000, "monthly_krw": 50000, "max_calls_per_session": 60, "optional_steps": ["웹 확인"]},
  "mask": {"names": true, "patterns": ["RRN", "BIZNO", "PHONE", "EMAIL"]},
  "export": {"otlp": {"endpoint": "https://...", "headers_key": "langfuse-otlp", "bodies": false}}
}
```

- **record:** `meta | masked | full`. 기본 `meta`. `personal` 앱은 `masked`까지, `full`은 `public` 앱만. `sensitive` 앱은 서버 LLM 문을 못 쓴다.
- **models:** 별칭 → 대상 목록(앞이 먼저, 뒤는 대체). 대상은 `업스트림/모델`. 별칭이 아닌 `업스트림/모델`을 바로 불러도 된다.
- **upstreams:** `pickle`은 마루가 기본으로 갖는다(무료 `pickle-general`만, 마루의 키). 나머지는 개발자가 등록한다. 엘리스 서버리스처럼 모델마다 주소·키가 다를 수 있어 모델 단위로 키 이름을 단다. `key`는 앱 비밀값의 **이름**이고, 값은 정의에 들어가지 않는다.
- **price_krw_per_m:** 개발자 업스트림의 단가. 없으면 금액은 비우고 토큰만 센다. 단가가 바뀌면 판이 바뀌므로 기록에 단가 판(앱 판 번호)을 남긴다.
- **drop_params:** 그 모델이 받지 않는 파라미터를 빼고 보낸다(예: GPT-5.6 계열의 `temperature=0` 거절). 조용히 바꾸는 것이라 개발자가 적었을 때만 하고, 뺀 것을 기록에 남긴다.
- **budget:** 아래 7장.
- **mask:** 아래 6장.
- **export:** 아래 9장. `headers_key`는 비밀값 이름(Langfuse 인증 머리 등).

### 4.3 키와 비밀값

- **앱 키:** 러너 토큰과 같은 방식이다(`runners.issue`: 만들 때 한 번만 보여 주고 해시만 저장). 표 `app_key`(id, app_id, label, kind=`secret|publishable`, token_hash, prefix 앞 8자, created_by, created_at, last_used_at(하루 단위), revoked_at). 비밀 키는 `mk_`, 공개 키는 `mp_`로 시작한다. 공개 키는 `/v1/*`에 받지 않는다(브라우저에서 LLM을 부르게 하지 않는다). 공개 키의 쓰임(공개 검색)은 2단계에서 붙인다.
- **앱 비밀값:** 표 `app_secret`(app_id, name, ciphertext, created_by, created_at, updated_at). 금고의 `Cipher`로 암호화한다. 값은 어떤 API로도 돌려주지 않는다(있다/없다, 바꾼 날만). 앱 주인만 넣고 지운다.
- **이름 명단:** 표 `app_names`(app_id, ciphertext). 앱에 나오는 사람 이름(실명, 부르는 이름)을 통째로 바꿔 넣는다. 금고로 암호화한다.

## 5. 요청이 지나가는 길 (관문 모드)

```
키 확인 → 앱의 켠 판 llm 칸 → 민감도 → 한도(키별 분당·앱별 동시) → 별칭 풀기
→ 예산 미리 보기 → 가리기 → 업스트림으로(재시도·대체) → 사용량 읽기 → 되돌리기
→ 기록을 큐에 → 답
```

- **한도:** 키마다 1분 120번(바꿀 수 있음), 앱마다 동시 8개, 마루 전체 동시 스트림 32개. VM 한 대(CPU 1, 2 GB)를 지키는 값이고 넘으면 429와 이유를 준다.
- **업스트림으로:** httpx, 리다이렉트 안 따라감, 읽기 시간 한도 기본 120초(모델별로 300초까지).
- **재시도:** 모델에 닿지 못한 실패(연결 거절, DNS)만 한 번 더 보낸다(강원대 2팀 규칙). 닿은 뒤의 실패(5xx, 시간 초과)는 별칭에 대체 대상이 있을 때만 다음 대상으로 넘기고 `fallback_from`을 남긴다. 4xx는 넘기지 않고 그대로 돌려준다.
- **스트리밍:** 사용량을 받으려고 `stream_options.include_usage`를 켜서 보낸다. 개발자가 안 켰으면 마지막 사용량 조각은 빼고 돌려준다. 첫 조각까지의 시간(`ttft_ms`)을 잰다. 클라이언트가 끊으면 업스트림도 끊고 `client_closed`로 남긴다.
- **사용량 읽기:** 공급자마다 이름이 다르다. 입력, 캐시 입력(`prompt_tokens_details.cached_tokens`), 캐시 쓰기(`cache_write_tokens`, 엘리스는 캐시 미스면 이것의 25%를 입력에 더해 보고한다는 충남대 2팀의 실측), 출력, 추론(`completion_tokens_details.reasoning_tokens`, 출력에 포함)을 한 모양으로 맞춘다. 공급자 샘플 응답을 시험 자료로 둔다.
- **업스트림 주소 검사(SSRF):** 개발자가 적은 주소로 마루 서버가 요청을 보내므로, `https`만, 사설·루프백·링크로컬 주소로 풀리는 이름은 거절, 요청마다 다시 풀어 확인한다. OpenTelemetry 내보내기 주소도 같다.

## 6. 이름 가리기

- **대상:** 앱 이름 명단 + 이번 호출의 `X-Maru-Names`. 지금의 정규식 가리기(주민·사업자·전화·이메일)는 그대로 같이 건다.
- **가명:** 받침 있는 가명 묶음과 없는 가명 묶음을 두고, 실명과 받침·글자 수가 같은 가명을 고른다. 성을 뗀 이름과 부르는 이름("민이")에는 같은 꼴을 붙인다("민이가" → "가람이가" → "민이가"). 강원대 2팀 `childCode/substitute.py`의 규칙을 따른다.
- **세션 안에서는 같은 가명:** 대화 이력이 매 호출 다시 오므로, 가명은 (앱, 세션, 실명)으로 정해지게 만든다. 세션이 없으면 호출마다 정한다.
- **실패하면 보내지 않는다:** 같은 표기를 두 사람이 쓰면 그 호출은 전체 이름만 바꾸고, 그래도 겹치면 422(`blocked_mask`)로 돌려주고 보내지 않는다. 조용히 실명을 보내지 않는다.
- **되돌리기:** 답의 본문과 도구 호출 인자 둘 다. 스트리밍에서는 가명이 조각 사이에 끊길 수 있어, 가장 긴 가명 길이만큼 뒤를 붙잡아 두었다가 내보낸다.
- 기록에는 바꾼 개수만 남는다(`mask_counts`). `masked` 기록의 본문은 가린 뒤의 것이다.

## 7. 예산

- **금액:** 개발자 업스트림은 `budget.daily_krw`·`monthly_krw`(KST 날짜). 보내기 전에 입력 토큰을 어림해(지금 `estimate_tokens`) 단가를 곱한 값으로 미리 보고, 넘으면 막는다.
- **마루 무료 모델:** 돈이 안 들지만 마루 키의 하루 토큰 한도를 나눠 쓴다. 앱별 하루 토큰 한도(지금 `app_budget`, 기본 20,000) 위에 LLM 문 전체 하루 한도(`NOTICEDELTA_DOOR_DAILY_TOKENS`)를 두고, 그 위에 지금의 하루 전체 한도가 있다(`Budget.parent` 사슬).
- **실행당 호출 수:** `max_calls_per_session`. 새는 반복문을 막는다.
- **선택 단계:** 예산을 넘었거나 쓴 금액을 모르면(합계를 못 읽음) `optional_steps`에 적은 단계(`X-Maru-Step`)부터 막는다. 필수 단계는 금액 상한에서만 막는다.
- **쓴 양 세기:** 서버는 프로세스 하나다(uvicorn 기본). 앱별 오늘·이번 달 합계를 메모리에 두고 호출마다 더하며, 시작할 때 기록 표에서 다시 읽는다. 프로세스를 여럿 띄우게 되면 이 부분을 바꿔야 한다고 코드에 적는다.
- 막힌 호출은 429와 이유(`blocked_budget`, 어느 한도인지)를 돌려주고 기록에 남긴다.

## 8. 기록

### 8.1 표

- **`llm_call`** (호출 1건 = 1행): id(ULID), app_id, app_version, session, user_ref, step, prompt_name, prompt_fingerprint, alias, upstream, model, mode(`gateway|side`), stream, input_tokens, cached_input_tokens, cache_write_tokens, output_tokens, reasoning_tokens, cost_krw, outcome, http_status, elapsed_ms, ttft_ms, fallback_from, dropped_params, mask_counts, discarded, created_at. 색인: (app, created_at), (app, session), (app, step, created_at).
- **`llm_body`** (`masked`·`full`일 때만): call_id, level, request, response, expires_at.
- **끝난 방식(outcome):** `ok`, `refusal`, `empty`, `length`(출력 한도), `invalid_json`(구조화 출력을 청했는데 못 읽음), `timeout`, `upstream_error`, `client_closed`, `blocked_budget`, `blocked_mask`, `blocked_limit`, `rejected`(4xx).
- **user_ref:** 개발자가 준 사람 id를 그대로 두지 않는다(이메일일 수 있다). 앱별 비밀 소금으로 HMAC한 값을 둔다. 개발자가 "잊어 줘"로 그 id를 다시 보내면 같은 값을 만들어 그 사람의 user_ref를 비우고 본문 기록을 지운다(`POST /api/llm/forget {user}`).

### 8.2 쓰기

- 기록은 호출을 막지 않는다. 큐에 넣고 따로 도는 쓰기 작업이 묶어서 넣는다. DB가 잠깐 안 되면 큐 뒤로 되돌리고, 상한(1만 건)을 넘는 만큼만 버리며 버린 수를 센다(부산대 3팀 방식).
- 보관: `retention_days`(기본 30) 지난 행과 본문은 지금의 보관 작업(retention.py)이 지운다.

### 8.3 프롬프트 지문

- `X-Maru-Prompt`가 있으면 그 이름·판을 쓴다.
- 없으면 system 메시지, 도구 정의, 응답 형식(`response_format`)을 정규화해 SHA-256 앞 12자를 남긴다.
- 같은 단계에서 하루 지문 종류가 20개를 넘으면(동적 값이 system에 섞인 것) 콘솔에 "이 단계는 `X-Maru-Prompt`를 쓰세요"를 띄운다.

## 9. OpenTelemetry

- **내보내기:** 앱의 `export.otlp`로 OTLP/HTTP. 호출 하나 = span 하나, 세션 하나 = trace 하나(trace id는 세션에서 만든다). GenAI 의미 규약(`gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`·`output_tokens`)과 `session.id`, `user.id`(=user_ref), `maru.step`, `maru.outcome`, `maru.cost_krw`. 본문은 `bodies: true`이고 기록 수준이 `masked`·`full`일 때만. 캐시·추론 토큰은 겹치지 않게 따로 싣는다(강원대 4팀이 겪은 두 번 세기). Langfuse가 이 속성을 어떻게 읽는지는 만드는 사람이 Langfuse 문서로 확인하고, 시험은 로컬에 띄운 받는 쪽으로 한다(실제 Langfuse로 보내지 않는다).
- 실패하면 물러났다 다시 보내고, 계속 실패하면 버리고 센다. 내보내기 실패가 호출을 막지 않는다.
- **받기(옆에서 기록 모드):** `POST /v1/traces`(OTLP/HTTP, protobuf와 JSON). 앱 비밀 키로 인증. GenAI span을 `llm_call`(mode=`side`)로 바꾼다. 본문 속성은 기록 수준을 넘으면 버린다. 금액은 같은 단가표로. 예산은 막지 못하므로 넘으면 콘솔에 경고만.

## 10. 콘솔

떼어 낸 프론트(web/, Vercel)의 앱 화면에 "LLM" 탭을 더한다. 화면은 빈칸 없이 꽉 차게(작성자 취향).

- **요약:** 오늘·7일 호출 수, 금액, 실패율, p95 시간, 예산 쓴 비율, 지금 모드(관문·옆에서), 관문 모드에서만 되는 기능.
- **실행 목록:** 세션마다 시작 시각, 단계 수, 금액, 마지막 끝난 방식, 흐름 패턴.
- **실행 하나:** 호출을 시간 순서로(단계, 모델, 토큰, 금액, 시간, 끝난 방식, 대체). 본문 기록이 있으면 펼쳐 본다.
- **흐름:** 같은 "단계 → 끝난 방식 → 다음 단계" 순서끼리 묶어 건수, 평균 금액, 실패 비율(전남대 4팀).
- **진단:** 이번 기간(기본 24시간)을 앞 같은 길이와 비교한 규칙 결과. 실패율(경고 0.30·심각 0.50, 상승 0.05·0.15), 새 실패 흐름, 단계 막힘(0.20·0.40), 사유 급증(2배, 최소 5건), 지연(시간 한도의 0.8, 1.5배). 실행 20건·호출 10번 미만이면 판단하지 않는다. AI를 부르지 않는다. 기준값은 전남대 4팀의 초기값이고 기록이 쌓이면 다시 맞춘다.
- **설정:** 키(만들 때 한 번만 보임, 끊기), 업스트림 비밀값(넣기·바꾸기·지우기, 값은 안 보임), 이름 명단(개수만 보임), 단가표.
- API는 지금 console_api의 방식(앱 멤버만 읽기, 주인만 쓰기, 한도)을 따른다.

## 11. 시험과 검증

- **시험(자동):** 가짜 업스트림(OpenAI 호환 ASGI)으로 일반·스트리밍·도구 호출·구조화 출력. 사용량 모양 셋 이상(피클, 엘리스 캐시 쓰기, 추론 토큰). 받침 가명과 조사("민이가", "서준이는", 성 뗀 이름), 두 사람 같은 표기, 스트리밍 경계에서 끊긴 가명, 되돌리기가 도구 인자까지. 실패하면 안 보냄. 예산 세 종류와 선택 단계. 재시도·대체 규칙. SSRF 주소. 공개 키 거절. 민감 앱 거절. 기록 큐가 DB 장애에서 되돌리기. 보관 지우기와 "잊어 줘".
- **예시 시험:** 문서의 OpenAI SDK 예시를 시험 안에서 로컬 서버에 실제로 돌린다.
- **3.3 검증(로컬만):** 스크래치 폴더의 리본(Python, LangGraph, httpx로 OpenAI 호환 주소)과 느링고(Spring Boot, Spring AI)를 쓴다. 원격은 지워 두었고 `pre-push`가 막는다. 그 팀의 LLM 주소 설정을 로컬 마루로, 모델을 `maru:default`(`pickle-general`)로 바꿔 그 팀의 LLM 경로를 돌린다(앱 전체를 띄우기 어려우면 그 팀의 LLM 모듈 시험이나 짧은 스크립트로). 잴 것: 고친 줄 수(git diff), 마루가 대신하게 된 코드(파일과 줄 수를 목록으로), 피클 무료 모델에서 안 되는 기능(도구 호출 등)이 있으면 그것도. 결과는 findings에.
- 운영 서버(maru-api)에 올리는 것은 이 설계 범위가 아니다. 다 된 뒤 따로 정한다.

## 12. 다른 방식과 고른 것

| 물음 | 생각한 방식 | 고른 것 | 누가 |
|---|---|---|---|
| 지금 관문을 넓힐지 | `llm/gateway.py`를 채팅까지 넓힘 / 새 통로 | 새 통로(`door`). 지금 관문은 구조화 출력·녹화 재생 전용이라 메시지·도구·스트림을 넘기려면 거의 다시 짠다. 예산(`Budget`)과 정규식 가리기는 가져다 쓴다 | Claude |
| LLM 설정을 어디에 | 앱 정의 / 따로 설정 표 | 앱 정의의 `llm` 칸(판으로 남고 1단계 시험이 붙는다). 비밀값만 따로 | Claude |
| 출처 없는 앱 | 출처를 억지로 요구 / 에이전트 앱 허용 | 에이전트 앱 허용 | Claude |
| 사람 id 기록 | 그대로 / 해시 | 앱별 소금 HMAC | Claude |
| 쓴 양 세기 | 매번 DB 합계 / 메모리 합계 | 메모리 합계(프로세스 하나), 시작 때 DB에서 | Claude |
| 이름 명단 받기 | 앱 명단만 / 호출 머리만 / 둘 다 | 둘 다 | Claude |

## 13. 만드는 사람에게 남긴 것

- 표 모양의 세부, 마이그레이션 번호, 모듈 나누기(`src/noticedelta/door/` 아래를 권한다: keys, secrets, upstreams, proxy, usage, prices, record, names, diagnose, otel).
- 엔진을 쓰는 곳에서 에이전트 앱을 건너뛰게 할 자리 찾기.
- 가명 묶음(받침 있음·없음, 글자 수별) 만들기.
- OpenTelemetry protobuf 받기에 쓸 라이브러리.
- 콘솔 화면 배치.
- 계획은 크기가 커서 둘로 나눠도 된다: (가) 키·비밀값·통로·기록·예산·가리기, (나) 콘솔·OpenTelemetry·문서·3.3 검증.
