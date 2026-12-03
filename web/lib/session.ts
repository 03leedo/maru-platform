// 이 탭의 링크 토큰. sessionStorage에만 두고(탭을 닫으면 사라진다) 주소에는 싣지 않는다.
export const API = process.env.NEXT_PUBLIC_API_URL ?? "";
const KEY = "maru:token";

// 저장소가 막힌 창(사생활 보호 등)에서는 이 페이지의 메모리에만 둔다. 새로 고치면 사라지므로,
// 그때는 주소의 #token=을 지우지 않는다(takeToken).
let memory: string | null = null;

export function stored(): string | null {
  try { return sessionStorage.getItem(KEY) ?? memory; } catch { return memory; }
}

// 탭 저장소에 남았으면 참.
export function store(token: string | null): boolean {
  memory = token;
  try {
    if (token) sessionStorage.setItem(KEY, token); else sessionStorage.removeItem(KEY);
    return true;
  } catch {
    return false;
  }
}

export function apiUrl(path: string): string {
  return `${API.replace(/\/+$/, "")}${path}`;
}

export async function apiGet(path: string, token: string): Promise<Response> {
  return fetch(apiUrl(path), {
    headers: { Authorization: `Bearer ${token}` }, cache: "no-store", referrerPolicy: "no-referrer",
  });
}

export type Sent = { ok: true; body: Record<string, unknown> } | { ok: false; status: number; note: string };

// 쓰기: JSON 본문(또는 파일)과 Bearer. 실패하면 백엔드가 준 이유를 그대로 돌려준다.
// token이 null이면 Bearer 없이 보낸다(처음 온 사람이 링크를 만들 때).
export async function apiSend(path: string, token: string | null, body: Record<string, unknown> | FormData = {},
  method: "POST" | "DELETE" = "POST"): Promise<Sent> {
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  if (method === "POST" && !(body instanceof FormData)) headers["Content-Type"] = "application/json";
  let r: Response;
  try {
    r = await fetch(apiUrl(path), {
      method, headers, body: method === "DELETE" ? undefined : body instanceof FormData ? body : JSON.stringify(body),
      cache: "no-store", referrerPolicy: "no-referrer",
    });
  } catch {
    return { ok: false, status: 0, note: "백엔드에 닿지 않습니다. 잠시 뒤에 다시 해 보세요." };
  }
  const got = (await r.json().catch(() => ({}))) as Record<string, unknown>;
  if (r.ok) return { ok: true, body: got };
  const why = typeof got.error === "string" ? got.error : `하지 못했습니다(${r.status}).`;
  return { ok: false, status: r.status, note: r.status === 429 ? "잠시 동안 너무 많이 보냈습니다. 1분 뒤에 다시 해 보세요." : why };
}
