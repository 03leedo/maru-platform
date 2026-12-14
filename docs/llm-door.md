# LLM 문: 5분 시작

에이전트 서비스가 LLM을 부를 때 마루를 한 번 거치게 하는 OpenAI 호환 주소입니다. 바꾸는 것은 주소와 키 두 값이고,
호출마다 기록·원 단위 금액·이름 가리기·예산·대체 모델이 붙습니다. 결과는 콘솔의 **에이전트 앱** 화면
(`/console/llm`)에서 실행 단위로 봅니다.

> 지금 상태: 이 기능은 `feat/llm-door` 브랜치에 있고, 서버는 `NOTICEDELTA_DOOR=1`일 때만 `/v1/*`를 엽니다.
> 운영 서버에 켜는 것은 브랜치를 합친 뒤입니다. 아래 예시는 로컬 서버와 시험(`tests/test_door_docs_example.py`)에서
> 그대로 돌아갑니다.

## 1. 앱 만들기와 키 받기

1. 에이전트 앱을 만듭니다. 에이전트에게 `kind: "agent"` 앱을 저장해 달라고 하거나(MCP `save_app`),
   `POST /api/console/agent-apps`로 만듭니다. `llm` 칸을 비워 두면(`{}`) 피클 무료 모델(`pickle/pickle-general`)
   하나만 씁니다.

   ```json
   {"kind": "agent", "id": "counsel-notes", "version": 1, "title": "상담 기록 도우미",
    "owner": "person:...", "sensitivity": "personal", "llm": {}}
   ```

2. 콘솔 `/console/llm?app=counsel-notes`의 **키와 설정**에서 앱 키를 만듭니다. 비밀 키(`mk_`로 시작)는 만든 그
   자리에서 한 번만 보입니다. 화면이 서버에 넣을 두 줄을 줍니다.

   ```
   MARU_BASE_URL=https://<마루 API 주소>/v1
   MARU_KEY=mk_...
   ```

   공개 키(`mp_`)로는 LLM을 부르지 못합니다. 브라우저에 LLM 키를 두지 않기 위해서입니다.

## 2. 첫 호출 (OpenAI SDK, 파이썬)

```python
import os
from urllib.parse import quote

from openai import OpenAI

client = OpenAI(
    base_url=os.environ["MARU_BASE_URL"],  # https://<마루 API 주소>/v1
    api_key=os.environ["MARU_KEY"],  # 앱 비밀 키 mk_...
)
reply = client.chat.completions.create(
    model="maru:default",  # 별칭. 등록한 모델은 "elice/gpt-5.6-luna"처럼 부른다
    messages=[{"role": "user", "content": "(가상) 상담 메모를 세 줄로 요약해 줘."}],
    extra_headers={
        "X-Maru-Session": "run-001",  # 한 번의 실행(에이전트가 여러 번 부르는 묶음)
        "X-Maru-Step": quote("요약"),  # 머리에는 한글을 못 실으니 퍼센트 인코딩
    },
)
print(reply.choices[0].message.content)
```

콘솔의 **실행** 표에 `run-001`이 한 줄 생기고, 누르면 호출 순서·토큰·금액·걸린 시간·끝난 방식이 보입니다.
OpenAI SDK만 쓰는 앱이라면 `OPENAI_BASE_URL`·`OPENAI_API_KEY` 두 환경 변수에 같은 값을 넣어도 코드 수정 없이
붙습니다(SDK가 이 이름을 읽습니다).

## 3. 다른 클라이언트

바꾸는 것은 어디서나 주소와 키 두 값입니다.

**LangChain**

```python
import os

from langchain_openai import ChatOpenAI

llm = ChatOpenAI(
    base_url=os.environ["MARU_BASE_URL"],
    api_key=os.environ["MARU_KEY"],
    model="maru:default",
    default_headers={"X-Maru-Step": "draft"},
)
```

**Spring AI** (`application.yml`). Spring AI는 주소 뒤에 `/v1/chat/completions`를 스스로 붙이므로 `/v1` 없이
적습니다. `/chat/completions`만 붙이는 클라이언트에 `/v1` 없는 주소를 주면 404가 납니다.

```yaml
spring:
  ai:
    openai:
      base-url: https://<마루 API 주소>
      api-key: ${MARU_KEY}
      chat:
        options:
          model: maru:default
```

**httpx로 바로**

```python
import os
from urllib.parse import quote

import httpx

r = httpx.post(
    f"{os.environ['MARU_BASE_URL']}/chat/completions",
    headers={"Authorization": f"Bearer {os.environ['MARU_KEY']}", "X-Maru-Step": quote("분류")},
    json={"model": "maru:default", "messages": [{"role": "user", "content": "안녕"}]},
    timeout=130,
)
r.raise_for_status()
print(r.headers["X-Maru-Call"], r.json()["choices"][0]["message"]["content"])
```

임베딩(`POST /v1/embeddings`)과 모델 목록(`GET /v1/models`)도 같은 주소와 키로 부릅니다. 스트리밍(`stream: true`),
도구 호출, `response_format`(`json_schema`·`json_object`)은 그대로 넘어갑니다.

## 4. 머리

모두 선택입니다. 없으면 세션은 호출마다 새로 잡히고 단계는 `unnamed`로 묶입니다. 한글 값은 퍼센트 인코딩
(`urllib.parse.quote`, `encodeURIComponent`)으로 보냅니다.

| 머리 | 길이 | 뜻 |
|---|---|---|
| `X-Maru-Session` | 128자 | 한 번의 실행. 콘솔의 실행·흐름·진단이 이것으로 묶입니다 |
| `X-Maru-Step` | 64자 | 실행 안의 단계(`요약`, `검토`). 흐름 모양과 선택 단계 예산에 씁니다 |
| `X-Maru-User` | 256자 | 최종 사용자 id. 앱마다 다른 소금으로 해시해 둡니다(원문은 남지 않음) |
| `X-Maru-Prompt` | 100자 | 프롬프트 이름과 판(`summary@3`). system에 바뀌는 값이 섞일 때 붙입니다 |
| `X-Maru-Names` | 4 KB | 이번 호출에만 쓸 이름 명단(아래 6장) |
| `X-Maru-Call` (응답) | | 이 호출의 기록 id |

## 5. 모델과 업스트림

`maru:default`는 따로 정하지 않으면 피클 무료 모델입니다. 다른 공급자는 앱 정의의 `llm` 칸에 적고, 키 값은
콘솔의 **업스트림 비밀값**에 넣습니다(정의에는 비밀값의 이름만 들어갑니다).

```json
"llm": {
  "record": "masked",
  "models": {"maru:review": {"use": ["elice/gpt-5.6-luna", "pickle/pickle-general"]}},
  "upstreams": {"elice": {"base_url": "https://api.elice.example/v1", "models": {"gpt-5.6-luna": {
    "key": "elice-luna", "price_krw_per_m": {"input": 304, "cached_input": 30, "output": 1827},
    "drop_params": ["temperature"], "timeout_s": 120}}}},
  "budget": {"daily_krw": 3000, "max_calls_per_session": 40, "optional_steps": ["웹 확인"]}
}
```

- 별칭의 `use`는 앞이 먼저, 뒤는 대체입니다. 닿은 뒤의 실패(5xx, 읽기 시간 초과)만 다음 대상으로 넘기고 4xx는 그대로
  돌려줍니다. 닿지 못한 실패(연결 실패)는 같은 대상에 한 번 더 보냅니다.
- 업스트림 주소는 https이고 공인 주소로 풀려야 합니다.
- 단가(`price_krw_per_m`, 100만 토큰당 원)가 없으면 토큰만 세고 금액은 비워 둡니다.

## 6. 이름 가리기

앱의 이름 명단(콘솔 **이름 명단**)과 이번 호출의 `X-Maru-Names`에 있는 이름을 받침·글자 수가 같은 가명으로 바꿔
보내고, 답과 도구 호출 인자에서 되돌립니다. 주민등록번호·사업자번호·전화·이메일도 같이 가립니다. 같은 세션
안에서는 같은 가명을 씁니다. 가릴 수 없으면(두 사람이 같은 표기를 씀) 보내지 않고 `blocked_mask`로 돌려줍니다.

```python
import base64
import json

names = [{"full": "한가람", "aliases": ["가람이"]}]  # (가상) 사람마다 성명과 부르는 이름
value = (
    base64.urlsafe_b64encode(json.dumps(names, ensure_ascii=False).encode()).decode().rstrip("=")
)
headers = {"X-Maru-Names": value}  # 50명, 4 KB까지
```

## 7. 예산

| 칸 | 뜻 |
|---|---|
| `daily_krw`, `monthly_krw` | 개발자 업스트림의 하루·한 달 금액 상한(한국 시간 날짜). 보내기 전에 어림해 넘으면 막습니다 |
| `optional_steps` | 상한의 80%에서 먼저 막는 단계 이름. 쓴 금액을 모를 때도 막습니다 |
| `max_calls_per_session` | 한 실행의 호출 수 상한. 새는 반복문을 막습니다 |

피클 무료 모델은 돈이 들지 않지만 앱마다 하루 토큰 한도(기본 20,000)와 문 전체 하루 한도를 나눠 씁니다.

## 8. 기록

| `record` | 남는 것 |
|---|---|
| `meta` (기본) | 숫자와 분류: 모델, 토큰, 금액, 걸린 시간, 끝난 방식, 단계, 프롬프트 지문 |
| `masked` | 위에 더해 가린 뒤의 본문 |
| `full` | 위에 더해 본문 그대로 |

본문은 `retention_days`(기본 30일)가 지나면 지웁니다. 개발자가 할 수 있는 것:

- 결과를 쓰지 않은 호출 표시: `POST /v1/maru/calls/{X-Maru-Call}/discard`
- 사용자 한 명의 기록 지우기: `POST /v1/maru/forget`, 본문 `{"user": "<X-Maru-User에 보낸 id>"}`

## 9. 끝난 방식

콘솔과 기록의 `outcome` 값입니다. `ok`와 `client_closed` 말고는 실패로 셉니다.

| 값 | 뜻 |
|---|---|
| `ok` | 답을 받았습니다 |
| `client_closed` | 스트리밍 중에 부른 쪽이 연결을 끊었습니다 |
| `refusal` | 모델이 거절했습니다 |
| `empty` | 내용도 도구 호출도 없는 답 |
| `length` | 토큰 한도에서 잘렸습니다(`finish_reason: length`) |
| `invalid_json` | JSON을 달라고 했는데(`response_format`) 읽을 수 없는 답 |
| `timeout` | 업스트림이 시간 안에 답하지 않았습니다 |
| `upstream_error` | 업스트림 5xx, 닿지 못함, 읽을 수 없는 답 |
| `rejected` | 업스트림이 4xx로 거절했습니다(본문은 그대로 넘김) |
| `blocked_budget` | 예산에 막혔습니다 |
| `blocked_mask` | 이름을 가릴 수 없어 보내지 않았습니다 |
| `blocked_limit` | 동시 호출·스트림·틀린 키 횟수 한도에 막혔습니다 |

## 10. 오류

마루가 내는 오류는 OpenAI 모양 `{"error": {"message", "type", "code"}}`입니다. SDK가 그대로 읽고, `code`에
사유가 실립니다. 업스트림의 4xx는 상태와 본문을 그대로 넘깁니다.

| 상태 | `code` | 고치는 법 |
|---|---|---|
| 400 | `invalid_request` | 본문이 JSON이고 `model`과 `messages`(임베딩은 `input`)가 있는지 봅니다 |
| 400 | `bad_header` | `X-Maru-*` 길이, 한글 퍼센트 인코딩, `X-Maru-Names` 모양을 봅니다 |
| 401 | `invalid_api_key` | 키가 없거나 끊겼습니다. 콘솔에서 새로 만듭니다 |
| 401 | `publishable_key` | 공개 키(`mp_`)입니다. 서버에서 비밀 키(`mk_`)로 부릅니다 |
| 403 | `app_not_enabled` | 앱이 켜져 있지 않습니다 |
| 403 | `sensitive_app` | 민감 앱은 서버의 LLM 문을 쓰지 않습니다(기관 안 러너 쪽 문은 다음 단계) |
| 404 | `model_not_found` | 별칭이나 `업스트림/모델` 이름이 앱 정의에 없습니다. `GET /v1/models`로 봅니다 |
| 404 | `not_found` | 이 앱의 호출 기록이 아닙니다(discard) |
| 413 | `body_too_large` | 본문은 1,000,000바이트까지입니다 |
| 422 | `blocked_mask` | 이름 명단에서 같은 표기를 두 사람이 씁니다 |
| 429 | `blocked_budget` | 예산 한도입니다. 메시지에 어느 한도인지 나옵니다 |
| 429 | `blocked_limit` | 앱마다 동시 8개, 스트림 32개, 틀린 키가 잦으면 잠시 막습니다 |
| 502 | `upstream_error` | 업스트림이 실패했거나 비밀값이 없습니다 |
| 504 | `timeout` | 업스트림이 `timeout_s` 안에 답하지 않았습니다 |

## 11. OpenTelemetry

**내보내기.** 호출마다 span 하나를 OTLP/HTTP(JSON)로 보냅니다. `endpoint`는 받는 쪽의 traces 주소 그대로입니다.
머리가 필요하면 `"이름=값,이름=값"` 꼴의 값을 업스트림 비밀값에 넣고 그 이름을 `headers_key`에 적습니다.

```json
"export": {"otlp": {"endpoint": "https://collector.example/v1/traces", "headers_key": "otel-headers", "bodies": false}}
```

속성은 `gen_ai.*`(operation.name, system, request.model, response.model, usage.input_tokens, usage.output_tokens,
usage.cached_input_tokens, usage.reasoning_tokens)와 `maru.*`(app, call_id, step, outcome, cost_krw, fallback_from)입니다.
`bodies: true`이고 기록 수준이 `masked`·`full`이면 `gen_ai.prompt`·`gen_ai.completion`도 싣습니다.

**받기(옆에서 기록).** 이미 공급자를 바로 부르고 OpenTelemetry로 span을 내는 앱은 마루를 거치지 않고 기록만 보낼
수 있습니다. `POST /v1/traces`에 앱 비밀 키로 OTLP/HTTP(JSON 또는 protobuf)를 보냅니다. `gen_ai.*` 속성이 있는 span만
기록하고(`session.id`, `user.id`, `maru.step`도 읽음), 콘솔에는 "옆에서 기록"으로 보입니다. 이 길은 가리기·예산·대체를
하지 않습니다. 받은 span을 다시 내보내지도 않습니다.

## 12. 마루가 안 될 때 공급자로 바로

마루에 닿지 못하면 공급자를 바로 부르도록 개발자 쪽에 대체를 둡니다. 이때는 기록·가리기·예산이 붙지 않으니
공급자 키를 따로 둡니다.

```python
import os

import openai
from openai import OpenAI

maru = OpenAI(base_url=os.environ["MARU_BASE_URL"], api_key=os.environ["MARU_KEY"])
direct = OpenAI(base_url=os.environ["PROVIDER_BASE_URL"], api_key=os.environ["PROVIDER_KEY"])


def chat(messages: list[dict]) -> str:
    try:
        r = maru.chat.completions.create(model="maru:default", messages=messages, timeout=130)
    except (openai.APIConnectionError, openai.InternalServerError):
        r = direct.chat.completions.create(model="gpt-5.6-luna", messages=messages)
    return r.choices[0].message.content
```

`429`(예산·한도)는 대체하지 않습니다. 예산을 넘긴 호출이 공급자로 새면 예산이 뜻을 잃습니다.

## 13. 품질 시험과 켜기 전 시험

콘솔의 앱 화면 "시험" 칸에서 질문 모음을 만들고, 모델·설정 셋까지 같은 질문으로 견줍니다. 앱 정의에
`"gate": {"suite": "모음 이름", "min_score": 0.8}`를 적으면 모델 설정(`llm.models`·`llm.upstreams`)을 바꾼 새 판은
그 모음의 통과율이 기준을 넘어야 켜집니다(그동안 문은 앞 판으로 돕니다). 문구·예산만 바꾼 판은 바로 켜집니다.
CI에서 돌리는 법은 [품질 시험을 CI에서 돌리기](llm-eval-ci.md)에 있습니다.

## 14. 0단계에서 안 되는 것

- Anthropic 형식(`POST /v1/messages`), OpenAI Responses API(`/v1/responses`), 음성(STT·TTS): 이것은 공급자를 바로
  부릅니다. 기록만 남기려면 11장의 받기를 씁니다.
- 민감 앱(`sensitivity: "sensitive"`)은 서버의 LLM 문을 쓰지 못합니다(`sensitive_app`). 기관 안 러너가 여는 문은 다음
  단계입니다.
- 공개 키의 쓰임(공개 검색)은 2단계에서 붙입니다.
- 예산 합계는 서버 프로세스 하나를 가정합니다. 여러 프로세스로 띄우면 합계가 갈립니다.
