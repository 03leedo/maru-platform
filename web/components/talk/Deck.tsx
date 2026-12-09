"use client";
// 발표 슬라이드(설계 2026-12-08-talk-demo-design.md 5장). 장면마다 실제 화면을 같은 사이트 iframe으로 담는다.
// 화면이 안 뜨면(파일이 없거나 백엔드에 닿지 않으면) 저절로 캡처본(/talk/shots/)을 보인다. 「캡처본으로」(c)로 직접 바꿀 수도 있다.
// 데모 링크는 이 탭의 sessionStorage에만 둔다(session.ts). 같은 사이트 iframe의 콘솔이 같은 저장소를 읽는다.
import { useCallback, useEffect, useRef, useState } from "react";
import { API, store, stored } from "../../lib/session.ts";
import { SCENES, type Scene, type View } from "./scenes.tsx";

const PROBE_MS = 4000;

function sceneFromHash(): number {
  const n = Number(location.hash.replace(/^#/, ""));
  return Number.isInteger(n) && n >= 1 && n <= SCENES.length ? n - 1 : 0;
}

// 이 화면이 지금 뜨는가. 정적 파일은 있는지, 백엔드를 부르는 화면은 백엔드가 답하는지 본다.
async function reachable(view: View): Promise<boolean> {
  const url = view.backend
    ? `${API.replace(/\/+$/, "")}/api/public/apps/shop-help/search?q=${encodeURIComponent("반품")}`
    : view.src!;
  if (view.backend && !API) return false;
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), PROBE_MS);
  try {
    const r = await fetch(url, { method: view.backend ? "GET" : "HEAD", cache: "no-store", signal: stop.signal });
    return r.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

function Shot({ view, why }: { view: View; why: string }) {
  const [missing, setMissing] = useState(false);
  useEffect(() => setMissing(false), [view]);
  if (!view.shot || missing) return <div className="tk-empty"><p>{why ? `${why} ` : ""}이 장면의 캡처본도 아직 없습니다.</p></div>;
  return (
    <>
      {(why || view.shotNote) && <p className="tk-why">{why ? `${why} 캡처본을 보입니다. ` : ""}{view.shotNote ?? ""}</p>}
      <img className="tk-shot" src={view.shot} alt={`${view.label} 캡처본`} onError={() => setMissing(true)} />
    </>
  );
}

function Stage({ view, shot, gen, onKeys }: { view: View; shot: boolean; gen: number; onKeys: (w: Window) => void }) {
  const [live, setLive] = useState<"checking" | "yes" | "no">("checking");
  useEffect(() => {
    if (!view.src || shot) return;
    let on = true;
    setLive("checking");
    void reachable(view).then((ok) => { if (on) setLive(ok ? "yes" : "no"); });
    return () => { on = false; };
  }, [view, shot]);
  if (view.body) return <div className="tk-static">{view.body}</div>;
  if (shot || !view.src) return <Shot view={view} why="" />;
  if (live === "checking") return <div className="tk-empty"><p>화면을 여는 중입니다…</p></div>;
  if (live === "no") return <Shot view={view} why="실제 화면이 뜨지 않아" />;
  // 떠 온 정적 화면은 sandbox로 연다: 그 안의 스크립트는 돌지 않으므로 이 탭의 저장소(데모 링크)를 읽지 못한다.
  // allow-same-origin은 같은 사이트로 그리게 둘 뿐이다(스크립트 없이는 저장소에 닿을 길이 없다).
  return (
    <iframe key={gen} className="tk-frame" src={view.src} title={view.label}
      sandbox={view.sandbox ? "allow-same-origin" : undefined}
      onLoad={(e) => { try { onKeys(e.currentTarget.contentWindow!); } catch { /* 다른 출처 */ } }} />
  );
}

export function Token({ onClose, onChange }: { onClose: () => void; onChange: () => void }) {
  const [has, setHas] = useState(false);
  const [note, setNote] = useState("");
  useEffect(() => setHas(Boolean(stored())), []);
  return (
    <form className="tk-token" onSubmit={(e) => {
      e.preventDefault();
      const v = String(new FormData(e.currentTarget).get("t") ?? "").trim();
      if (!v) return;
      if (store(v)) {
        setNote("이 탭에 넣었습니다. 콘솔 장면이 이 링크로 열립니다.");
        setHas(true);
      } else {
        store(null);
        setNote("이 창은 저장소가 막혀 콘솔 장면에 링크를 넘길 수 없습니다. 보통 창(사생활 보호 창이 아닌)에서 여세요.");
      }
      e.currentTarget.reset();
      onChange();
    }}>
      <p><b>데모 링크</b> {has ? "이 탭에 있습니다." : "아직 없습니다. 콘솔 장면은 링크가 있어야 열립니다."}</p>
      <label className="sr" htmlFor="tk-t">데모 링크 토큰</label>
      <input id="tk-t" name="t" type="password" autoComplete="off" placeholder="데모 소유자 토큰" />
      <button type="submit">이 탭에 넣기</button>
      {has && <button type="button" className="ghost" onClick={() => { store(null); setHas(false); setNote("지웠습니다."); onChange(); }}>지우기</button>}
      <button type="button" className="ghost" onClick={onClose}>닫기</button>
      {note && <p className="note">{note}</p>}
    </form>
  );
}

export function Deck() {
  const [i, setI] = useState(0);
  const [tab, setTab] = useState(0);
  const [shot, setShot] = useState(false);
  const [token, setToken] = useState(false);
  const [gen, setGen] = useState(0); // 데모 링크를 바꾸면 iframe을 다시 연다
  const scene: Scene = SCENES[i];
  const view = scene.views[Math.min(tab, scene.views.length - 1)];

  const go = useCallback((n: number) => {
    const next = Math.max(0, Math.min(SCENES.length - 1, n));
    setI(next);
    setTab(0);
    history.replaceState(null, "", `#${next + 1}`);
  }, []);

  useEffect(() => {
    const fromHash = () => { setI(sceneFromHash()); setTab(0); };
    fromHash();
    addEventListener("hashchange", fromHash);
    return () => removeEventListener("hashchange", fromHash);
  }, []);

  // 키 처리는 이 문서와, 발표자가 눌러 포커스가 들어간 iframe 문서(같은 사이트) 둘 다에 건다
  const keyRef = useRef<(e: KeyboardEvent) => void>(() => {});
  keyRef.current = (e: KeyboardEvent) => {
    if ((e.target as HTMLElement | null)?.closest?.("input, textarea, [contenteditable]")) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (["ArrowRight", "PageDown"].includes(e.key)) { e.preventDefault(); go(i + 1); }
    else if (["ArrowLeft", "PageUp"].includes(e.key)) { e.preventDefault(); go(i - 1); }
    else if (e.code === "KeyC") setShot((s) => !s);
  };
  const onKeys = useCallback((w: Window) => {
    w.addEventListener("keydown", (e) => keyRef.current(e));
  }, []);
  useEffect(() => {
    const key = (e: KeyboardEvent) => keyRef.current(e);
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);

  return (
    <div className="tk">
      <header className="tk-top">
        <a className="wordmark" href="/"><span className="glyph" aria-hidden="true" />마루</a>
        <ol className="tk-dots" aria-label="장면">
          {SCENES.map((s, n) => (
            <li key={s.id}><button type="button" className={n === i ? "on" : ""} onClick={() => go(n)}
              aria-current={n === i ? "step" : undefined}>{n + 1}. {s.short}</button></li>
          ))}
        </ol>
        <div className="tk-tools">
          <button type="button" className={`ghost${shot ? " on" : ""}`} onClick={() => setShot((s) => !s)}
            title="키보드 c">{shot ? "실제 화면으로" : "캡처본으로"}</button>
          <button type="button" className="ghost" onClick={() => setToken((t) => !t)}>데모 링크</button>
        </div>
      </header>
      {token && <Token onClose={() => setToken(false)} onChange={() => setGen((g) => g + 1)} />}

      <main className="tk-body">
        <section className="tk-say">
          <p className="tk-n">{i + 1} / {SCENES.length}</p>
          <h1>{scene.title}</h1>
          {scene.say}
          <p className="tk-nav">
            <button type="button" className="ghost" onClick={() => go(i - 1)} disabled={i === 0}>이전</button>
            <button type="button" onClick={() => go(i + 1)} disabled={i === SCENES.length - 1}>다음</button>
          </p>
        </section>
        <section className="tk-stage">
          {scene.views.length > 1 && (
            <p className="tk-tabs" role="tablist">
              {scene.views.map((v, n) => (
                <button key={v.label} type="button" role="tab" aria-selected={n === tab}
                  className={n === tab ? "on" : ""} onClick={() => setTab(n)}>{v.label}</button>
              ))}
            </p>
          )}
          {view.flag && <p className="tk-flag">{view.flag}</p>}
          <div className="tk-screen"><Stage view={view} shot={shot} gen={gen} onKeys={onKeys} /></div>
        </section>
      </main>
    </div>
  );
}
