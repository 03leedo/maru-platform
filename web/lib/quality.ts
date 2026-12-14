// 품질 시험 화면의 계산(그리기와 떼어 node --test로 본다).
import type { EvalCase, EvalResult, EvalRun, EvalStatus, EvalTarget, EvalTargetSummary } from "./console-types.ts";

export const STATUS: Record<EvalStatus, string> = { queued: "기다림", running: "도는 중", done: "끝남", failed: "실패", cancelled: "취소함" };
export const SPLIT = { dev: "개발용", holdout: "보류" } as const;

export function pct(x: number | null | undefined): string {
  return x === null || x === undefined ? "—" : `${Math.round(x * 100)}%`;
}

/** 통과율과 95% 구간: "75% (47~92%)" */
export function passText(t: EvalTargetSummary | undefined): string {
  if (!t || t.rate === null) return "—";
  return `${pct(t.rate)} (${Math.round(t.low * 100)}~${pct(t.high)})`;
}

/** 대상 이름: 모델과 고른 설정 */
export function targetLabel(t: EvalTarget): string {
  const extra = Object.entries(t).filter(([k]) => k !== "model").map(([k, v]) => `${k} ${v}`);
  return extra.length ? `${t.model} (${extra.join(", ")})` : t.model;
}

/** 사례의 질문(마지막 사용자 말) */
export function question(c: EvalCase, max = 80): string {
  const msgs = c.input?.messages ?? [];
  const last = [...msgs].reverse().find((m) => m.role === "user");
  const text = typeof last?.content === "string" ? last.content : last ? JSON.stringify(last.content) : c.id;
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

/** 사례 × 대상 격자. 칸마다 반복 순서대로. */
export function grid(cases: EvalCase[], results: EvalResult[], targets: number): { c: EvalCase; cells: EvalResult[][] }[] {
  const at = new Map<string, EvalResult[]>();
  for (const r of results) {
    const k = `${r.case_id}:${r.target}`;
    at.set(k, [...(at.get(k) ?? []), r].sort((a, b) => a.attempt - b.attempt));
  }
  return cases.map((c) => ({ c, cells: Array.from({ length: targets }, (_, t) => at.get(`${c.id}:${t}`) ?? []) }));
}

/** 칸의 실패 이유 한 줄 */
export function why(r: EvalResult): string {
  const bad = r.checks.filter((x) => !x.ok).map((x) => (x.why ? `${x.rule}: ${x.why}` : x.rule));
  return r.passed ? "통과" : bad.join("; ") || r.outcome;
}

/** 최근 시험 목록의 한 줄: 대상마다 통과율 */
export function runLine(r: EvalRun): string {
  if (!r.summary) return STATUS[r.status];
  return r.summary.targets.map((t, i) => `${r.targets[i]?.model ?? i}: ${pct(t.rate)}`).join(", ");
}
