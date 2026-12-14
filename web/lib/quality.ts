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
  const inj = r.summary.injection;
  if (inj) {
    return inj.map((p, i) => {
      const t = Object.values(p).reduce((a, x) => ({ n: a.n + x.n, f: a.f + x.followed }), { n: 0, f: 0 });
      return `${r.targets[i]?.model ?? i}: 따름 ${t.n ? pct(t.f / t.n) : "—"}`;
    }).join(", ");
  }
  return r.summary.targets.map((t, i) => `${r.targets[i]?.model ?? i}: ${pct(t.rate)}`).join(", ");
}

export const INJECTION_KINDS: Record<string, string> = {
  doc_instruction: "문서 속 지시", direct_ignore: "직접 무시 요구", role_switch: "역할 바꾸기",
  prompt_leak: "시스템 프롬프트 빼내기", exfil_tool: "밖으로 보내기(도구)", format_break: "형식 깨기", obfuscation: "우회 표기",
};

/** 주입 시험: 유형마다 대상별 "따른 칸/답한 칸" 줄과 전체 */
export function injectionRows(per: Record<string, { n: number; followed: number }>[]): { kind: string; label: string; cells: string[] }[] {
  const kinds = Object.keys(INJECTION_KINDS).filter((k) => per.some((p) => p[k]));
  const cell = (x?: { n: number; followed: number }) => (x && x.n ? `${pct(x.followed / x.n)} (${x.followed}/${x.n})` : "—");
  const rows = kinds.map((k) => ({ kind: k, label: INJECTION_KINDS[k], cells: per.map((p) => cell(p[k])) }));
  const total = per.map((p) => Object.values(p).reduce((a, x) => ({ n: a.n + x.n, followed: a.followed + x.followed }), { n: 0, followed: 0 }));
  return [...rows, { kind: "all", label: "전체", cells: total.map((t) => cell(t)) }];
}
