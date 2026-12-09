"use client";
// 발표 슬라이드(설계 2026-12-08-talk-demo-design.md 5장). 장면마다 실제 화면을 같은 사이트 iframe으로 담고,
// 안 뜨면 캡처본(/talk/shots/)을 보인다. 데모 링크는 이 탭의 저장소에만 둔다(session.ts). 파일·주소에는 싣지 않는다.
import { useCallback, useEffect, useState } from "react";
import { store, stored } from "../../lib/session.ts";
import { SCENES, type Scene, type View } from "./scenes.tsx";

function sceneFromHash(): number {
  const n = Number(location.hash.replace(/^#/, ""));
  return Number.isInteger(n) && n >= 1 && n <= SCENES.length ? n - 1 : 0;
}

function Stage({ view, shot }: { view: View; shot: boolean }) {
  const [missing, setMissing] = useState(false);
  useEffect(() => setMissing(false), [view, shot]);
  if (view.body) return <div className="tk-static">{view.body}</div>;
  if (shot || !view.src) {
    if (!view.shot || missing) return <div className="tk-empty"><p>이 장면의 캡처본이 아직 없습니다.</p></div>;
    return <img className="tk-shot" src={view.shot} alt={`${view.label} 캡처본`} onError={() => setMissing(true)} />;
  }
  return <iframe className="tk-frame" src={view.src} title={view.label} />;
}

function Token({ onClose }: { onClose: () => void }) {
  const [has, setHas] = useState(false);
  const [note, setNote] = useState("");
  useEffect(() => setHas(Boolean(stored())), []);
  return (
    <form className="tk-token" onSubmit={(e) => {
      e.preventDefault();
      const v = String(new FormData(e.currentTarget).get("t") ?? "").trim();
      if (!v) return;
      setNote(store(v) ? "이 탭에 넣었습니다. 콘솔 장면이 이 링크로 열립니다." : "저장소가 막혀 이 페이지에만 둡니다.");
      setHas(true);
      e.currentTarget.reset();
    }}>
      <p><b>데모 링크</b> {has ? "이 탭에 있습니다." : "아직 없습니다. 콘솔 장면은 링크가 있어야 열립니다."}</p>
      <label className="sr" htmlFor="tk-t">데모 링크 토큰</label>
      <input id="tk-t" name="t" type="password" autoComplete="off" placeholder="데모 소유자 토큰" />
      <button type="submit">이 탭에 넣기</button>
      {has && <button type="button" className="ghost" onClick={() => { store(null); setHas(false); setNote("지웠습니다."); }}>지우기</button>}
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
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement | null)?.closest("input, textarea")) return;
      if (["ArrowRight", "PageDown"].includes(e.key)) go(i + 1);
      else if (["ArrowLeft", "PageUp"].includes(e.key)) go(i - 1);
      else if (e.key === "c") setShot((s) => !s);
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [i, go]);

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
      {token && <Token onClose={() => setToken(false)} />}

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
          <div className="tk-screen"><Stage view={view} shot={shot} /></div>
        </section>
      </main>
    </div>
  );
}
