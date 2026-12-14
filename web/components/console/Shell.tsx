"use client";

// 콘솔 틀(남색 옆 메뉴, 파란 띠, 종이 판)과 API 불러오기. 토큰은 # 에서 꺼내 곧바로 지우고 이 탭에만 둔다.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { safeDecode } from "../../lib/console.ts";
import { takeToken } from "../grants/Frame.tsx";
import { tokenFrom } from "../../lib/hash.ts";
import { API, apiGet, store } from "../../lib/session.ts";
import { Icon } from "../Icon.tsx";

export type Nav = { attention: number; approvals: number };
export type Where = "home" | "apps" | "llm" | "sources" | "approvals" | "manage" | "managers" | "me";

type Load<T> =
  | { kind: "loading" }
  | { kind: "noapi" }
  | { kind: "token"; note: string }
  | { kind: "error"; note: string }
  | { kind: "ready"; data: T };

const REASONS: Record<number, string> = {
  401: "링크 토큰이 맞지 않습니다. 내 링크를 다시 붙여 넣으세요.",
  429: "잠시 동안 너무 많이 불렀습니다. 1분 뒤에 다시 열어 보세요.",
};

// 발표 슬라이드용: 이 안에서는 API를 부르지 않고 넣어 둔 응답(path → 자료)으로 그린다. 보통 콘솔에서는 null.
export const ConsoleFixture = createContext<Record<string, unknown> | null>(null);

// path가 null이면 아직 부르지 않는다(쿼리를 읽기 전).
export function useConsole<T extends { nav: Nav }>(path: string | null) {
  const fixture = useContext(ConsoleFixture);
  const fixed = fixture && path !== null && path in fixture ? (fixture[path] as T) : null;
  const [state, setState] = useState<Load<T>>(fixed ? { kind: "ready", data: fixed } : { kind: "loading" });
  const latest = useRef(0);

  const load = useCallback(async () => {
    if (path === null || fixture) return;
    const mine = ++latest.current;
    const set = (s: Load<T>) => { if (mine === latest.current) setState(s); };
    const token = takeToken(); // 저장소가 막힌 창에서는 주소의 #token=을 남긴다
    if (!API) return set({ kind: "noapi" });
    if (!token) return set({ kind: "token", note: "" });
    set({ kind: "loading" });
    try {
      const r = await apiGet(path, token);
      if (r.status === 401) { store(null); return set({ kind: "token", note: REASONS[401] }); }
      if (!r.ok) {
        const why = ((await r.json().catch(() => ({}))) as { error?: string }).error;
        return set({ kind: "error", note: REASONS[r.status] ?? why ?? `불러오지 못했습니다(${r.status}).` });
      }
      set({ kind: "ready", data: (await r.json()) as T });
    } catch {
      set({ kind: "error", note: "백엔드에 닿지 않습니다. 잠시 뒤에 새로 고쳐 보세요." });
    }
  }, [path, fixture]);

  useEffect(() => {
    if (fixed) { setState({ kind: "ready", data: fixed }); return; }
    void load();
    const again = () => { if (location.hash.includes("token=")) void load(); };
    window.addEventListener("hashchange", again);
    return () => window.removeEventListener("hashchange", again);
  }, [load, fixed]);

  return { state, reload: load };
}

function SideNav({ where, nav }: { where: Where; nav: Nav | null }) {
  const item = (w: Where, href: string, icon: string, label: string, count = 0) => (
    <a className="item" href={href} aria-current={where === w ? "page" : undefined}>
      <Icon name={icon} /><span>{label}</span>{count > 0 && <span className="count">{count}</span>}
    </a>
  );
  return (
    <nav className="side" aria-label="콘솔 메뉴">
      <a className="wordmark" href="/console"><span className="glyph" aria-hidden="true" />마루<small>콘솔</small></a>
      {item("home", "/console", "alert", "주의할 일", nav?.attention)}
      {item("apps", "/console/apps", "apps", "내 앱")}
      {item("llm", "/console/llm", "engine", "에이전트 앱")}
      {item("sources", "/console/sources", "source", "출처")}
      {item("approvals", "/console/approvals", "inbox", "승인함", nav?.approvals)}
      <a className="item app-link" href="/me" aria-current={where === "me" ? "page" : undefined}><Icon name="home" /><span>내 지원사업(지원사업 알림)</span></a>
    </nav>
  );
}

export function BandHead({ title, sub, actions }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="band-head">
      <div><h1>{title}</h1>{sub && <p>{sub}</p>}</div>
      {actions && <div className="band-actions">{actions}</div>}
    </div>
  );
}

export function Shell({ where, nav, band, children }:
  { where: Where; nav: Nav | null; band: ReactNode; children: ReactNode }) {
  return (
    <div className="console">
      <SideNav where={where} nav={nav} />
      <div className="stage">
        <header className="band">{band}</header>
        <main className="sheet">{children}</main>
      </div>
    </div>
  );
}

// 불러오는 중, 토큰이 필요함, 오류. 다 되면 ready(data)를 그린다.
export function ConsolePage<T extends { nav: Nav }>({ where, title, path, ready }: {
  where: Where; title: string; path: string | null;
  ready: (data: T, reload: () => void) => { band: ReactNode; body: ReactNode };
}) {
  const { state, reload } = useConsole<T>(path);
  useEffect(() => { // 자료가 늦게 오므로 # 자리(#versions 등)로는 다 그린 뒤에 간다
    if (state.kind !== "ready" || !location.hash || location.hash.includes("=")) return;
    document.getElementById(safeDecode(location.hash.slice(1)))?.scrollIntoView();
  }, [state.kind]);
  if (state.kind === "ready") {
    const { band, body } = ready(state.data, () => void reload());
    return <Shell where={where} nav={state.data.nav} band={band}>{body}</Shell>;
  }
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const token = tokenFrom(String(new FormData(e.currentTarget).get("token") ?? ""));
    if (!token) return;
    store(token);
    void reload();
  };
  return (
    <Shell where={where} nav={null} band={<BandHead title={title} />}>
      {state.kind === "loading" && <p className="muted">불러오는 중입니다.</p>}
      {state.kind === "error" && <p className="flag error" role="alert">{state.note}</p>}
      {state.kind === "noapi" && (
        <div className="empty">
          <p><strong>백엔드 주소가 아직 없어 콘솔을 열 수 없습니다.</strong></p>
          <p className="muted">데모는 <a href="/dashboard#demo">데모 대시보드</a>에서 봅니다.</p>
        </div>
      )}
      {state.kind === "token" && (
        <section className="panel token-card">
          <div className="ph"><h2>내 링크가 필요합니다</h2></div>
          <div className="pb">
            {state.note && <p className="flag error">{state.note}</p>}
            <p className="muted">내 링크(주소 통째로)나 토큰을 붙여 넣으면 이 탭에서만 기억합니다. 탭을 닫으면 잊습니다.</p>
            <form onSubmit={submit}>
              <label className="sr" htmlFor="token">내 링크 또는 토큰</label>
              <input id="token" name="token" type="password" autoComplete="off" required placeholder="내 링크 또는 토큰" />
              <button type="submit">콘솔 열기</button>
            </form>
          </div>
        </section>
      )}
    </Shell>
  );
}
