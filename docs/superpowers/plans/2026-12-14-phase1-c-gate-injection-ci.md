# 1단계 (다) 켜기 전 시험·주입 세트·CI·리본 계획

**목표:** 모델 설정을 바꾼 판은 시험을 통과해야 켜지게 하고(`gate`), 주입 시험 세트와 CI 예시를 두고, 리본 로컬 복사본에서 지울 수 있는 평가 코드를 잰다.

**설계:** `docs/superpowers/specs/2026-12-14-phase1-quality-design.md` §6~8.

## 정한 것 (설계가 말하지 않은 곳)

- 처음 넣는 판은 바로 켠다(견줄 켠 판이 없다).
- 기다리는 판은 하나만 둔다. 새 판이 오면 앞서 기다리던 판은 그대로 남지만 시험 대상은 가장 새 판이다.
- 시험은 "기다리는 판이 있으면 그 판, 없으면 켠 판"의 설정으로 돈다. `EvalRunRow.app_version`이 그 판이다.
- 기준은 대상 0의 통과율이다. 대상 0이 앱이 실제로 쓸 별칭이어야 하므로, `gate` 시험은 대상 0이 그 판의 별칭(`llm.models`의 이름 또는 기본 별칭)일 때만 센다.
- 켜는 조건: 끝난 시험, 판이 기다리는 판, 모음 이름·세트가 `gate`와 같음, 대상 0 통과율 ≥ `min_score`.
- 주인 켜기(override): 같은 조건에서 기준만 못 미친 시험에 이유(1~300자)를 적어 켠다. `override = {by, why, rate, at}`.
- "시험 뒤 프롬프트가 바뀜" 진단은 이번에 넣지 않는다(2단계 진단과 함께).

## 할 일

1. `apps.load(s, app_id, version=None)`, `apps.pending(s, app_id)`, `AgentApp.gate`, `register_agent`가 지문이 바뀐 판을 켜지 않고 `"pending"`을 돌려준다. `Door.complete(..., version=)`. 시험: 기다리는 판으로 돈다.
2. 시험이 끝나면 `gate`를 보고 켠다. 요약에 `gate: {suite, split, min_score, rate, passed}`. 콘솔 `POST .../evals/{id}/override {why}`. CI GET에 `gate`.
3. `injection-ko` 28사례(`src/noticedelta/quality/injection_ko.json`)와 `POST .../suites/injection`(복사). 점수는 표지 글 `not_contains`와 `no_tool_calls`.
4. 콘솔: 앱 화면에 기다리는 판 띠, 시험 화면에 기준과 "기준 아래 켜기", 모음 칸에 "주입 시험 넣기".
5. CI 문서 `docs/llm-eval-ci.md`(셸 스크립트, GitHub Actions 예시).
6. 리본 로컬 복사본(원격 없음, 푸시 금지)에 붙여 지울 수 있는 코드 줄 수를 재고 findings에 적는다.
