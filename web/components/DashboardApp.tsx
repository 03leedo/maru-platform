"use client";

// /dashboard: 주소의 # 뒤에서 앱·판·토큰을 읽어 백엔드 API로 그린다.
// 토큰은 읽자마자 주소에서 지우고 이 탭의 sessionStorage에만 둔다. API가 없거나 닿지 않으면 데모 자료를 그린다.
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { parseHash, plan, type Hash } from "../lib/hash.ts";
import type { Dashboard, Hit } from "../lib/types.ts";
import { BlockView, type SearchFn } from "./Blocks.tsx";

const API = process.env.NEXT_PUBLIC_API_URL ?? "";
const KEY = "maru:token";
const REASONS: Record<number, string> = {
  401: "링크 토큰이 맞지 않습니다. 콘솔의 '대시보드 열기'로 다시 들어오거나 토큰을 붙여 넣으세요.",
  403: "이 앱의 소유자·관리자만 대시보드를 봅니다.",
  404: "없는 판입니다. 콘솔에서 판 번호를 확인하세요.",
  429: "잠시 동안 너무 많이 불렀습니다. 1분 뒤에 다시 열어 보세요.",
};

type State =
  | { kind: "loading" }
  | { kind: "token"; app: string; note: string }
  | { kind: "error"; note: string }
  | { kind: "ready"; data: Dashboard; demo: boolean; note: string; search: SearchFn | null };

function stored(): string | null {
  try { return sessionStorage.getItem(KEY); } catch { return null; }
}

function store(token: string | null) {
  try { if (token) sessionStorage.setItem(KEY, token); else sessionStorage.removeItem(KEY); } catch { /* 사생활 보호 창 */ }
}

/** 토큰을 주소에서 지운다(앱과 판은 남긴다). 뒤로 가기 기록에도 남지 않게 replaceState. */
function stripToken(h: Hash) {
  const q = new URLSearchParams();
  if (h.app) q.set("app", h.app);
  if (h.version) q.set("v", String(h.version));
  history.replaceState(null, "", `${location.pathname}${q.size ? `#${q}` : ""}`);
}

async function demo(note: string): Promise<State> {
  const r = await fetch("/demo/dashboard.json", { cache: "no-store" });
  return { kind: "ready", data: (await r.json()) as Dashboard, demo: true, note, search: null };
}

export function DashboardApp() {
  const [state, setState] = useState<State>({ kind: "loading" });

  const load = useCallback(async () => {
    const h = parseHash(location.hash);
    if (h.token) { store(h.token); stripToken(h); }
    const p = plan(h, API, stored());
    if (p.kind === "demo") {
      setState(await demo(API ? "" : "백엔드 주소가 아직 없어 데모 자료를 보입니다."));
      return;
    }
    if (p.kind === "token") { setState({ kind: "token", app: p.app, note: "" }); return; }
    const headers = { Authorization: `Bearer ${p.token}` };
    let r: Response;
    try {
      r = await fetch(p.url, { headers, cache: "no-store", referrerPolicy: "no-referrer" });
    } catch {
      setState(await demo("백엔드에 닿지 않아 데모 자료를 보입니다."));
      return;
    }
    if (r.status === 401) { store(null); setState({ kind: "token", app: p.app, note: REASONS[401] }); return; }
    if (!r.ok) { setState({ kind: "error", note: REASONS[r.status] ?? `불러오지 못했습니다(${r.status}).` }); return; }
    const data = (await r.json()) as Dashboard;
    const base = API.replace(/\/+$/, "");
    const search: SearchFn = async (q) => {
      const qs = new URLSearchParams({ q, version: String(data.app.version) });
      const s = await fetch(`${base}/api/apps/${encodeURIComponent(p.app)}/search?${qs}`,
        { headers, cache: "no-store", referrerPolicy: "no-referrer" });
      if (!s.ok) throw new Error(String(s.status));
      return ((await s.json()) as { hits: Hit[] }).hits;
    };
    setState({ kind: "ready", data, demo: false, note: "", search });
  }, []);

  useEffect(() => {
    void load();
    const again = () => void load();
    window.addEventListener("hashchange", again);
    return () => window.removeEventListener("hashchange", again);
  }, [load]);

  const submitToken = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const value = String(new FormData(e.currentTarget).get("token") ?? "").trim();
    // 내 링크(/p/<토큰>/...)를 통째로 붙여도 토큰만 꺼낸다
    const token = value.match(/\/p\/([^/?#\s]+)/)?.[1] ?? value;
    if (!token) return;
    store(token);
    void load();
  };

  return (
    <div className="dash">
      <header className="dash-top">
        <a className="wordmark" href="/"><span className="glyph" aria-hidden="true" />마루</a>
        <nav aria-label="대시보드 바깥"><a href="/">소개</a><a href="/dashboard#demo">데모 대시보드</a></nav>
      </header>
      {state.kind === "ready" ? <Ready state={state} /> : (
        <>
          <div className="band"><div className="band-head"><div><h1>대시보드</h1>
            <p>앱 소유자가 고른 블록으로 앱의 상태를 봅니다.</p></div></div></div>
          <main className="sheet">
            {state.kind === "loading" && <p className="muted">불러오는 중입니다.</p>}
            {state.kind === "error" && <p className="flag error">{state.note}</p>}
            {state.kind === "token" && (
              <section className="panel token-card">
                <div className="ph"><h2>내 링크 토큰이 필요합니다</h2></div>
                <div className="pb">
                  {state.note && <p className="flag error">{state.note}</p>}
                  <p className="muted">앱 <code>{state.app}</code>의 대시보드입니다. 내 링크(/p/로 시작)나 토큰을 붙여 넣으면
                    이 탭에서만 기억합니다.</p>
                  <form onSubmit={submitToken}>
                    <label className="sr" htmlFor="token">내 링크 또는 토큰</label>
                    <input id="token" name="token" type="password" autoComplete="off" required placeholder="내 링크 또는 토큰" />
                    <button type="submit">대시보드 열기</button>
                  </form>
                </div>
              </section>
            )}
          </main>
        </>
      )}
    </div>
  );
}

function Ready({ state }: { state: Extract<State, { kind: "ready" }> }) {
  const { data, demo: isDemo, note, search } = state;
  const at = new Date(data.generated_at).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" });
  return (
    <>
      <div className="band">
        <div className="band-head">
          <div>
            <h1>{data.dashboard?.title ?? data.app.title}</h1>
            <p>{data.app.title} · {data.app.version}판 · {at} 기준</p>
          </div>
        </div>
      </div>
      <main className="sheet">
        {isDemo && <p className="flag demo">데모 자료입니다. 가상 앱의 값이며 {at}에 만든 것입니다.{note && ` ${note}`}</p>}
        {data.preview && <p className="flag preview">미리 보기: {data.app.version}판(켠 판은 {data.enabled_version ?? "없음"}). 지금 켜져 있지 않은 판입니다.</p>}
        {data.blocks.length === 0 ? (
          <section className="panel empty">
            <p><b>이 판에는 대시보드가 없습니다.</b></p>
            <p className="muted">Claude에게 &ldquo;대시보드를 만들어 줘&rdquo;라고 말하면 됩니다. 보고 싶은 블록을 고르고 순서만 정합니다.</p>
          </section>
        ) : (
          <div className="dash-grid">
            {data.blocks.map((b, i) => (
              <div className={`blk ${b.width}`} key={`${b.type}-${i}`}><BlockView block={b} search={search} /></div>
            ))}
          </div>
        )}
      </main>
    </>
  );
}
