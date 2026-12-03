// 이 탭의 링크 토큰. sessionStorage에만 두고(탭을 닫으면 사라진다) 주소에는 싣지 않는다.
export const API = process.env.NEXT_PUBLIC_API_URL ?? "";
const KEY = "maru:token";

export function stored(): string | null {
  try { return sessionStorage.getItem(KEY); } catch { return null; }
}

export function store(token: string | null) {
  try { if (token) sessionStorage.setItem(KEY, token); else sessionStorage.removeItem(KEY); } catch { /* 사생활 보호 창 */ }
}

export function apiUrl(path: string): string {
  return `${API.replace(/\/+$/, "")}${path}`;
}

export async function apiGet(path: string, token: string): Promise<Response> {
  return fetch(apiUrl(path), {
    headers: { Authorization: `Bearer ${token}` }, cache: "no-store", referrerPolicy: "no-referrer",
  });
}
