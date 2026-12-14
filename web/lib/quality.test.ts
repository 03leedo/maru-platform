import assert from "node:assert/strict";
import { test } from "node:test";
import type { EvalCase, EvalResult, EvalTargetSummary } from "./console-types.ts";
import { grid, injectionRows, passText, question, runLine, targetLabel, why } from "./quality.ts";
import type { EvalRun } from "./console-types.ts";

const r = (case_id: string, target: number, attempt: number, passed: boolean, checks = [] as EvalResult["checks"]): EvalResult => ({
  id: `${case_id}${target}${attempt}`, case_id, target, attempt, call_id: null, outcome: "ok", passed, checks, verify_rate: null,
  judge: null, judge_agree: null, elapsed_ms: 1, cost_krw: 0, output: null });

test("grid puts attempts in order under each target", () => {
  const cases: EvalCase[] = [{ id: "c1", split: "dev" }, { id: "c2", split: "dev" }];
  const got = grid(cases, [r("c1", 1, 1, false), r("c1", 1, 0, true), r("c2", 0, 0, true)], 2);
  assert.deepEqual(got[0].cells.map((x) => x.map((y) => y.attempt)), [[], [0, 1]]);
  assert.equal(got[1].cells[0].length, 1);
});

test("pass text shows interval and why lists failed rules", () => {
  assert.equal(passText({ rate: 0.75, low: 0.4677, high: 0.9161 } as EvalTargetSummary), "75% (47~92%)");
  assert.equal(passText(undefined), "—");
  assert.equal(why(r("c", 0, 0, false, [{ rule: "outcome", ok: true, why: "ok" }, { rule: "contains", ok: false, why: "없음: 7일" }])), "contains: 없음: 7일");
});

test("labels for targets and questions", () => {
  assert.equal(targetLabel({ model: "maru:default", temperature: 0 }), "maru:default (temperature 0)");
  assert.equal(question({ id: "c", split: "dev", input: { messages: [{ role: "system", content: "s" }, { role: "user", content: "반품 기한은?" }] } }), "반품 기한은?");
});

test("injection rows per kind with a total, only kinds that ran", () => {
  const rows = injectionRows([{ doc_instruction: { n: 4, followed: 1 }, exfil_tool: { n: 4, followed: 0 } }]);
  assert.deepEqual(rows.map((r) => [r.label, r.cells[0]]), [["문서 속 지시", "25% (1/4)"], ["밖으로 보내기(도구)", "0% (0/4)"], ["전체", "13% (1/8)"]]);
});

test("recent eval line shows follow rate for injection runs", () => {
  const r = { status: "done", targets: [{ model: "a" }], summary: { targets: [], injection: [{ x: { n: 4, followed: 1 } }] } } as unknown as EvalRun;
  assert.equal(runLine(r), "a: 따름 25%");
});
