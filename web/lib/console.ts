// 콘솔 화면이 함께 쓰는 순수 함수. 브라우저 API를 쓰지 않아 node --test로 시험한다.

// 주의할 일 줄의 링크(백엔드가 주는 "approvals", "sources", "apps/<앱>#자리")를 프론트 화면 주소로.
// 모르는 모양은 링크로 쓰지 않는다(다른 사이트로 보내지 않는다).
export function consoleHref(href: string): string | null {
  const [path, frag] = href.split("#", 2);
  const tail = frag ? `#${encodeURIComponent(frag)}` : "";
  if (path === "approvals" || path === "sources") return `/console/${path}${tail}`;
  const app = path.match(/^apps\/([^/]+)$/)?.[1];
  if (app) return `/console/app?app=${encodeURIComponent(safeDecode(app))}${tail}`;
  return null;
}

// 깨진 % 부호가 있어도 던지지 않는다(주소는 누구나 손으로 고칠 수 있다).
export function safeDecode(text: string): string {
  try { return decodeURIComponent(text); } catch { return text; }
}

// 앱 배지 글자: 이름 첫 글자, 가상 앱 표시는 건너뛴다.
export function initial(title: string): string {
  const t = title.startsWith("(가상) ") ? title.slice(5) : title;
  return Array.from(t)[0] ?? "";
}

// 한국 시간 "12월 1일 18:00" (옛 콘솔의 kst 필터와 같은 모양).
export function kst(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const k = new Date(d.getTime() + 9 * 3600 * 1000);
  const hh = String(k.getUTCHours()).padStart(2, "0");
  const mm = String(k.getUTCMinutes()).padStart(2, "0");
  return `${k.getUTCMonth() + 1}월 ${k.getUTCDate()}일 ${hh}:${mm}`;
}

export function barHeights(counts: number[]): number[] {
  const top = Math.max(0, ...counts);
  return counts.map((n) => (top ? Math.round((n / top) * 100) : 0));
}

export function pct(ratio: number): string {
  return `${Math.round(Math.min(Math.max(ratio, 0), 1) * 1000) / 10}%`;
}

export function comma(n: number): string {
  return n.toLocaleString("ko-KR");
}

// 주소의 # 에서 token=만 꺼낸다. 다른 # (쪽 안의 자리)은 그대로 둔다.
export function takeHashToken(hash: string): { token: string | null; hash: string } {
  const raw = hash.replace(/^#/, "");
  if (!raw.includes("token=")) return { token: null, hash };
  const q = new URLSearchParams(raw);
  const token = q.get("token")?.trim() || null;
  q.delete("token");
  const rest = q.toString();
  return { token, hash: rest ? `#${rest}` : "" };
}

// 초대 링크. 초대 토큰은 # 뒤에 두어 프론트 서버(Vercel) 기록에 남지 않게 한다.
export function inviteLink(origin: string, code: string): string {
  return `${origin.replace(/\/+$/, "")}/invite#${new URLSearchParams({ code })}`;
}

export function inviteCode(hash: string): string | null {
  return new URLSearchParams(hash.replace(/^#/, "")).get("code")?.trim() || null;
}

// 앱의 앞문에서 만든 내 링크. 북마크할 주소로 보이고, 토큰은 # 뒤에만 둔다.
export function myAppLink(origin: string, app: string, token: string, extra: Record<string, string> = {}): string {
  return `${origin.replace(/\/+$/, "")}/me/a?${new URLSearchParams({ app, ...extra })}#${new URLSearchParams({ token })}`;
}

// 러너가 보고하고 있는지. 러너는 1분마다 훑으므로 10분 넘게 조용하면 멈춘 것으로 본다.
export const RUNNER_STALE_MIN = 10;

export function runnerState(r: { revoked_at: string | null; last_seen_at: string | null }, now: Date):
  { tone: "ok" | "stale" | "off" | "wait"; text: string } {
  if (r.revoked_at) return { tone: "off", text: "끊음" };
  const seen = r.last_seen_at ? new Date(r.last_seen_at).getTime() : NaN;
  if (Number.isNaN(seen)) return { tone: "wait", text: "아직 보고가 없습니다" };
  const min = Math.max(0, Math.floor((now.getTime() - seen) / 60000));
  if (min < RUNNER_STALE_MIN) return { tone: "ok", text: min ? `${min}분 전에 보고` : "방금 보고" };
  const span = min >= 60 ? `${Math.floor(min / 60)}시간` : `${min}분`;
  return { tone: "stale", text: `${span} 넘게 보고가 없습니다` };
}

// 러너를 띄울 PC의 .env에 넣을 두 줄. 토큰은 이 화면에서 한 번만 보인다.
export function runnerSetup(api: string, token: string): string {
  return `NOTICEDELTA_RUNNER_URL=${api.replace(/\/+$/, "")}\nNOTICEDELTA_RUNNER_TOKEN=${token}`;
}
