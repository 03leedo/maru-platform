import { test } from "node:test";
import assert from "node:assert/strict";
import { baseUrlLines, flowSteps, ms, outcomeLabel, rate, severityLabel, won } from "./llm.ts";

test("won shows unknown cost as a dash, not zero", () => {
  assert.equal(won(null), "—");
  assert.equal(won(0), "0원");
  assert.equal(won(1234.4), "1,234원");
  assert.equal(won(0.42), "0.42원"); // 피클 몇 토큰은 1원이 안 된다
});

test("ms switches to seconds at one second", () => {
  assert.equal(ms(null), "—");
  assert.equal(ms(999), "999ms");
  assert.equal(ms(1000), "1.0초");
  assert.equal(ms(125_400), "125.4초");
});

test("rate is a percent with one decimal or a dash", () => {
  assert.equal(rate(null), "—");
  assert.equal(rate(0), "0%");
  assert.equal(rate(0.1234), "12.3%");
});

test("outcome and severity labels are Korean and fall back to the code", () => {
  assert.equal(outcomeLabel("ok"), "성공");
  assert.equal(outcomeLabel("timeout"), "시간 초과");
  assert.equal(outcomeLabel("blocked_budget"), "예산으로 막음");
  assert.equal(outcomeLabel("new_thing"), "new_thing");
  assert.equal(severityLabel("critical"), "심각");
  assert.equal(severityLabel("warning"), "경고");
});

test("flowSteps splits a pattern into steps with repeats and failures", () => {
  assert.deepEqual(flowSteps("초안×2→검토(timeout)"), [
    { step: "초안", outcome: null, times: 2 },
    { step: "검토", outcome: "timeout", times: 1 },
  ]);
  assert.deepEqual(flowSteps("검색(rejected)×3"), [{ step: "검색", outcome: "rejected", times: 3 }]);
  assert.deepEqual(flowSteps(""), []);
});

test("baseUrlLines gives the two settings a developer changes", () => {
  assert.equal(baseUrlLines("https://api.example/", "mk_abc"), "OPENAI_BASE_URL=https://api.example/v1\nOPENAI_API_KEY=mk_abc");
});
