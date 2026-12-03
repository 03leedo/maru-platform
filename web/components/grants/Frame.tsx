"use client";

// 지원사업 화면의 틀과 내 링크로 불러오기. 앱의 앞문과 같은 모양(.front)을 쓴다.
import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { safeDecode, takeHashToken } from "../../lib/console.ts";
import { API, apiGet, apiUrl, store, stored } from "../../lib/session.ts";

export type Site = {
  contact: string | null;
  consent: { version: string; items: string; keep_until: string };
  sido: string[]; groups: string[]; group_names: Record<string, string>;
};

export type Load<T> = { kind: "loading" } | { kind: "error"; note: string; noProfile?: boolean }
  | { kind: "token" } | { kind: "ready"; data: T };

export function Page({ title, lede, actions, children }: { title: string; lede?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className="front">
      <div className="front-top"><div className="front-wrap">
        <a className="wordmark" href="/"><span className="glyph" aria-hidden="true" />마루</a>
        <span className="front-tag">지원사업 알림</span>
      </div></div>
      <header className="band"><div className="front-wrap">
        <div className="band-head">
          <div><h1>{title}</h1>{lede && <p>{lede}</p>}</div>
          {actions}
        </div>
      </div></header>
      <main className="front-sheet"><div className="front-wrap">{children}</div></main>
      <footer className="site-foot"><div className="wrap"><a href="/privacy">개인정보 처리 안내</a><span>베타 서비스</span></div></footer>
    </div>
  );
}

// # 뒤에 온 토큰은 탭에 두고 주소에서 지운다. 토큰은 경로·쿼리에 싣지 않는다.
// 탭 저장소가 막혔으면 주소에서 지우지 않는다(새로 고쳐도 잃지 않게. 한 번만 주는 새 링크일 수 있다).
export function takeToken(): string | null {
  const got = takeHashToken(location.hash);
  if (got.token && store(got.token)) history.replaceState(null, "", `${location.pathname}${location.search}${got.hash}`);
  return got.token ?? stored();
}

export async function publicGet<T>(path: string): Promise<Load<T>> {
  if (!API) return { kind: "error", note: "백엔드 주소가 아직 없어 열 수 없습니다." };
  try {
    const r = await fetch(apiUrl(path), { cache: "no-store", referrerPolicy: "no-referrer" });
    const got = (await r.json().catch(() => ({}))) as T & { error?: string };
    if (r.ok) return { kind: "ready", data: got };
    if (r.status === 429) return { kind: "error", note: "잠시 동안 너무 많이 불렀습니다. 1분 뒤에 다시 열어 보세요." };
    return { kind: "error", note: got.error ?? `불러오지 못했습니다(${r.status}).` };
  } catch {
    return { kind: "error", note: "백엔드에 닿지 않습니다. 잠시 뒤에 새로 고쳐 보세요." };
  }
}

// 내 링크로 부른다. 링크가 없거나 틀리면 붙여 넣는 칸(token), 지원사업 조건이 없으면 noProfile.
// path는 모듈 수준 함수로 준다(그릴 때마다 새로 만들면 계속 다시 부른다). 지금 주소에서 경로를 만든다.
export function useMine<T>(path: () => string | null) {
  const [state, setState] = useState<Load<T>>({ kind: "loading" });
  const latest = useRef(0);
  const load = useCallback(async () => {
    const token = takeToken();
    const p = path();
    if (!API) return setState({ kind: "error", note: "백엔드 주소가 아직 없어 열 수 없습니다." });
    if (!p) return setState({ kind: "error", note: "주소에 필요한 값이 없습니다." });
    if (!token) return setState({ kind: "token" });
    const mine = ++latest.current;
    try {
      const r = await apiGet(p, token);
      const got = (await r.json().catch(() => ({}))) as T & { error?: string };
      if (mine !== latest.current) return;
      if (r.status === 401) { store(null); return setState({ kind: "token" }); }
      if (r.ok) return setState({ kind: "ready", data: got });
      if (r.status === 429) return setState({ kind: "error", note: "잠시 동안 너무 많이 불렀습니다. 1분 뒤에 다시 열어 보세요." });
      return setState({ kind: "error", note: got.error ?? `불러오지 못했습니다(${r.status}).`, noProfile: r.status === 404 && p.startsWith("/api/me/pro") });
    } catch {
      if (mine === latest.current) setState({ kind: "error", note: "백엔드에 닿지 않습니다. 잠시 뒤에 새로 고쳐 보세요." });
    }
  }, [path]);
  useEffect(() => { void load(); }, [load]);
  return { state, load };
}

export function TokenAsk({ onToken }: { onToken: () => void }) {
  const [note, setNote] = useState("");
  const paste = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const raw = String(new FormData(e.currentTarget).get("link") ?? "").trim();
    const at = raw.indexOf("#");
    const legacy = raw.match(/\/p\/([^/?#]+)/); // 옛 링크(/p/<토큰>)도 받는다
    const t = at >= 0 ? takeHashToken(raw.slice(at)).token : legacy ? safeDecode(legacy[1]) : raw;
    if (!t) { setNote("주소에서 내 링크를 찾지 못했습니다. 받은 주소를 통째로 붙여 넣습니다."); return; }
    setNote("");
    store(t);
    onToken();
  };
  return (
    <section className="panel token-card"><div className="pb">
      <p><strong>내 링크가 필요합니다.</strong> 북마크해 둔 내 링크를 열거나, 그 주소를 붙여 넣습니다.</p>
      <form onSubmit={paste}>
        <label className="sr" htmlFor="link">내 링크</label>
        <input id="link" name="link" type="password" autoComplete="off" required placeholder="내 링크" />
        <button type="submit">열기</button>
      </form>
      {note && <p className="warn" role="alert">{note}</p>}
      <p className="muted">링크가 없으면 <a href="/grants">조건을 넣어 새로 만듭니다</a>.</p>
    </div></section>
  );
}

export function States<T>({ state, reload }: { state: Load<T>; reload: () => void }) {
  if (state.kind === "loading") return <p className="muted">불러오는 중입니다.</p>;
  if (state.kind === "token") return <TokenAsk onToken={reload} />;
  if (state.kind === "error") return (
    <>
      <p className="flag error" role="alert">{state.note}</p>
      {state.noProfile && <p><a className="btn" href="/grants">이 링크에 조건 넣기</a></p>}
    </>
  );
  return null;
}
