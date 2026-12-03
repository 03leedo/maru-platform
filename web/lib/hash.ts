// 대시보드 주소의 # 뒤를 읽고, 무엇을 할지 정한다. # 뒤는 Vercel 서버로 가지 않는다.

export type Hash = { app: string | null; version: number | null; token: string | null; demo: boolean };

export type Plan =
  | { kind: "demo" }
  | { kind: "token"; app: string }
  | { kind: "fetch"; app: string; url: string; token: string };

export function parseHash(hash: string): Hash {
  const raw = hash.replace(/^#/, "");
  if (raw === "demo") return { app: null, version: null, token: null, demo: true };
  const q = new URLSearchParams(raw);
  const text = (k: string) => q.get(k)?.trim() || null;
  const v = Number(text("v"));
  return {
    app: text("app"),
    version: Number.isInteger(v) && v > 0 ? v : null,
    token: text("token"),
    demo: q.has("demo"),
  };
}

export function plan(h: Hash, api: string, stored: string | null): Plan {
  if (h.demo || !api || !h.app) return { kind: "demo" };
  const token = h.token ?? stored;
  if (!token) return { kind: "token", app: h.app };
  const base = api.replace(/\/+$/, "");
  const version = h.version ? `?version=${h.version}` : "";
  return { kind: "fetch", app: h.app, url: `${base}/api/apps/${encodeURIComponent(h.app)}/dashboard${version}`, token };
}

// 출처가 준 주소는 http(s)만 링크로 쓴다(백엔드도 거르지만 화면에서 한 번 더).
export function safeUrl(url: string | null | undefined): string | null {
  const u = (url ?? "").trim();
  return /^https?:\/\//i.test(u) ? u : null;
}
