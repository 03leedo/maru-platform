// 지원사업 화면의 순수 함수: 조건 폼 값, 마감 표시, 달력 주소, 탭 이름.

export const GROUPS = ["eligible", "near", "unknown"] as const;
export type Group = (typeof GROUPS)[number];

const TEXTS = ["founded_on", "ceo_birth_date", "region_sido", "business_type", "revenue_krw", "employees"] as const;
const FLAGS = ["is_pre_founder", "is_women_owned", "is_restart"] as const;

// 폼 값을 백엔드가 받는 조건으로. 비운 칸은 보내지 않는다(백엔드가 '값 없음'으로 본다). 고르기는 백엔드가 한다.
export function formAttributes(form: FormData): Record<string, string | boolean> {
  const out: Record<string, string | boolean> = {};
  for (const k of TEXTS) {
    const v = String(form.get(k) ?? "").trim();
    if (v) out[k] = v;
  }
  for (const k of FLAGS) out[k] = form.get(k) === "on";
  return out;
}

export function dDay(days: number | null): string {
  if (days === null) return "마감일 확인 필요";
  if (days < 0) return "마감 지남";
  return days === 0 ? "오늘 마감" : `D-${days}`;
}

// 달력 구독 주소. 달력 앱은 헤더를 못 보내므로 토큰을 경로에 둔다(설계 7장).
export function calendarUrl(api: string, token: string): string {
  return `${api.replace(/\/+$/, "")}/p/${encodeURIComponent(token)}/calendar.ics`;
}

export function groupOf(g: string | null): Group {
  return (GROUPS as readonly string[]).includes(g ?? "") ? (g as Group) : "eligible";
}

// 북마크할 내 지원사업 주소. 토큰은 # 뒤에만 둔다(서버 기록에 남지 않게).
export function meLink(origin: string, token: string): string {
  return `${origin.replace(/\/+$/, "")}/me#${new URLSearchParams({ token })}`;
}
