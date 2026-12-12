// 콘솔 LLM 화면이 함께 쓰는 순수 함수. 브라우저 API를 쓰지 않아 node --test로 시험한다.

// 금액. 단가를 모르면 "—"(0원과 다르다). 1원이 안 되면 소수 둘째 자리까지.
export function won(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  if (n > 0 && n < 1) return `${Math.round(n * 100) / 100}원`;
  return `${Math.round(n).toLocaleString("ko-KR")}원`;
}

export function ms(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  return n < 1000 ? `${n}ms` : `${(n / 1000).toFixed(1)}초`;
}

export function rate(r: number | null | undefined): string {
  if (r === null || r === undefined) return "—";
  return `${Math.round(r * 1000) / 10}%`;
}

const OUTCOMES: Record<string, string> = {
  ok: "성공", client_closed: "사용자가 끊음", refusal: "거절", empty: "빈 답", length: "출력 한도",
  invalid_json: "JSON 못 읽음", timeout: "시간 초과", upstream_error: "공급자 오류", rejected: "요청 거절(4xx)",
  blocked_budget: "예산으로 막음", blocked_mask: "가리기 실패로 막음", blocked_limit: "한도로 막음",
};

export function outcomeLabel(o: string): string {
  return OUTCOMES[o] ?? o;
}

export function severityLabel(s: string): string {
  return s === "critical" ? "심각" : s === "warning" ? "경고" : s;
}

// 흐름 "초안×2→검토(timeout)" → 단계마다 {이름, 실패 사유, 잇단 횟수}.
export function flowSteps(pattern: string): { step: string; outcome: string | null; times: number }[] {
  if (!pattern) return [];
  return pattern.split("→").map((part) => {
    const m = part.match(/^(.*?)(?:\(([^()]*)\))?(?:×(\d+))?$/);
    return { step: m?.[1] ?? part, outcome: m?.[2] ?? null, times: m?.[3] ? Number(m[3]) : 1 };
  });
}

// 키를 만든 그 자리에서 보여 줄 두 줄(OpenAI SDK가 읽는 환경 변수).
export function baseUrlLines(api: string, token: string): string {
  return `OPENAI_BASE_URL=${api.replace(/\/+$/, "")}/v1\nOPENAI_API_KEY=${token}`;
}
