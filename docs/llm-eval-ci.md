# 품질 시험을 CI에서 돌리기

마루 콘솔의 "시험" 칸에서 만든 질문 모음을 개발자 CI에서도 돌린다. 프롬프트나 모델 설정을 바꾼 PR이
같은 질문에서 통과율을 떨어뜨리면 CI가 실패한다. 시험 호출은 앱 예산과 무료 토큰을 쓰고, 실행 기록에는
`mode=eval`로 남는다(진단·대시보드 합계에서는 빠진다).

## API

앱 비밀 키(`mk_...`)로 부른다. 주소는 LLM 문과 같은 `MARU_BASE_URL`(`https://<마루 API 주소>/v1`) 아래다.

| 부름 | 본문·응답 |
| --- | --- |
| `POST /v1/maru/evals` | `{"suite": "모음 이름", "split"?: "dev", "targets"?: [{"model": "maru:default"}], "repeats"?: 1}` → 시험 `{id, status, ...}` |
| `GET /v1/maru/evals/{id}` | `{status, summary, gate}`. `status`는 `queued`·`running`·`done`·`failed`·`cancelled` |

- `targets`를 빼면 앱의 기본 별칭 하나로 돈다. 대상은 셋까지, 반복은 1~5번이다.
- 시작하기 전에 예산을 어림해 모자라면 `422 eval_refused`로 시작하지 않는다.
- `split: "holdout"`(보류 세트)은 한 번만 돈다. 두 번째는 `409`다. CI에서는 개발용(`dev`)을 쓴다.
- `summary.targets[i]`: `rate`(통과율), `low`·`high`(95% 구간), `format_errors`, `blocked`, `flaky`, `p50_ms`·`p95_ms`,
  `cost_per_pass_krw` 등. 주입 시험 모음이면 `summary.injection[i]`에 유형별 `{n, followed}`가 있다.
- 앱 정의에 `gate`가 있고 이 시험이 켜기를 기다리는 판의 시험이면 `gate: {suite, split, min_score, rate, passed, version}`.
  `passed`면 그 판이 켜진다. 기준 아래면 판은 기다리고, 주인이 콘솔에서 이유를 적어 켤 수 있다.

## 셸 스크립트

시작하고, 끝날 때까지 기다리고, 대상 1의 통과율이 `MIN_RATE` 아래면 실패한다. `curl`과 `jq`만 쓴다.

```sh
#!/usr/bin/env sh
# 쓰는 법: MARU_BASE_URL=... MARU_KEY=... SUITE="반품 질문" MIN_RATE=0.8 ./eval.sh
set -eu
auth="Authorization: Bearer ${MARU_KEY}"
body=$(jq -n --arg s "$SUITE" '{suite: $s, split: "dev", repeats: 2}')
id=$(curl -fsS -H "$auth" -H 'Content-Type: application/json' -d "$body" "$MARU_BASE_URL/maru/evals" | jq -r .id)
echo "시험 $id 시작"
while :; do
  got=$(curl -fsS -H "$auth" "$MARU_BASE_URL/maru/evals/$id")
  status=$(echo "$got" | jq -r .status)
  case "$status" in queued|running) sleep 10 ;; *) break ;; esac
done
[ "$status" = done ] || { echo "시험이 $status로 끝났다: $(echo "$got" | jq -r .error)"; exit 1; }
rate=$(echo "$got" | jq -r '.summary.targets[0].rate // 0')
echo "$got" | jq '.summary.targets[0] | {rate, low, high, format_errors, blocked, flaky, p95_ms}'
awk -v r="$rate" -v m="${MIN_RATE:-0.8}" 'BEGIN { exit (r + 0 >= m + 0) ? 0 : 1 }' \
  || { echo "통과율 $rate < ${MIN_RATE:-0.8}"; exit 1; }
```

## GitHub Actions

키는 저장소 비밀값으로 둔다. 시험은 프롬프트나 모델 설정을 바꾼 PR에서만 돌린다(돈과 무료 토큰을 쓴다).

```yaml
name: llm-eval
on:
  pull_request:
    paths: ["prompts/**", "maru-app.json"]
jobs:
  eval:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v4
      - name: 품질 시험
        env:
          MARU_BASE_URL: ${{ secrets.MARU_BASE_URL }}
          MARU_KEY: ${{ secrets.MARU_KEY }}
          SUITE: 반품 질문
          MIN_RATE: "0.8"
        run: sh scripts/eval.sh
```

## 정해 둔 것

- CI가 보는 수는 대상 1(첫 대상)의 통과율이다. 켜기 전 시험도 같은 수를 본다.
- 통과는 규칙(포함·금지·정규식·JSON·근거 대조·도구 호출)이 정한다. 심판 모델의 판정은 옆에 따로 남고 통과를 바꾸지 않는다.
- 같은 모음을 여러 번 돌려도 사례는 같고, 반복 사이에 답이 바뀐 사례 수(`changed`)와 통과·실패가 갈린 사례 수(`flaky`)를 함께 본다.
