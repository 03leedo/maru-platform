"use client";
// 발표 B판. 장마다 말할 것(왼쪽)과 무대(오른쪽). 무대에서 할 수 있는 건 위의 버튼뿐이다.
// 키: ←/→(PageUp/PageDown)로 장, 1~9로 무대 버튼. 무대를 아무 데나 누르면 다음 버튼(마지막이면 다음 장).
import { useCallback, useEffect, useRef, useState } from "react";
import { Token } from "../talk/Deck.tsx";
import { SCENES_B } from "./scenes.tsx";

function fromHash(): number {
  const n = Number(location.hash.replace(/^#/, ""));
  return Number.isInteger(n) && n >= 1 && n <= SCENES_B.length ? n - 1 : 0;
}

export function DeckB() {
  const [i, setI] = useState(0);
  const [choice, setChoice] = useState(0);
  const [token, setToken] = useState(false);
  const [gen, setGen] = useState(0);  // 링크를 넣거나 지우면 콘솔 장면을 다시 그린다
  const scene = SCENES_B[i];

  const go = useCallback((n: number) => {
    const next = Math.max(0, Math.min(SCENES_B.length - 1, n));
    setI(next);
    setChoice(0);
    history.replaceState(null, "", `#${next + 1}`);
  }, []);

  useEffect(() => {
    const sync = () => { setI(fromHash()); setChoice(0); };
    sync();
    addEventListener("hashchange", sync);
    return () => removeEventListener("hashchange", sync);
  }, []);

  const keyRef = useRef<(e: KeyboardEvent) => void>(() => {});
  keyRef.current = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (["ArrowRight", "PageDown"].includes(e.key)) { e.preventDefault(); go(i + 1); return; }
    if (["ArrowLeft", "PageUp"].includes(e.key)) { e.preventDefault(); go(i - 1); return; }
    const d = /^Digit([1-9])$/.exec(e.code);
    if (d && scene.choices && Number(d[1]) <= scene.choices.length) setChoice(Number(d[1]) - 1);
  };
  useEffect(() => {
    const key = (e: KeyboardEvent) => keyRef.current(e);
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);

  return (
    <div className="tk">
      <header className="tk-top">
        <a className="wordmark" href="/"><span className="glyph" aria-hidden="true" />마루</a>
        <ol className="tk-dots" aria-label="장">
          {SCENES_B.map((s, n) => (
            <li key={s.id}><button type="button" className={n === i ? "on" : ""} onClick={() => go(n)}
              aria-current={n === i ? "step" : undefined}>{n + 1}. {s.short}</button></li>
          ))}
        </ol>
        <button type="button" className="ghost tb-link" onClick={() => setToken((v) => !v)}>데모 링크</button>
      </header>
      {token && <Token onClose={() => setToken(false)} onChange={() => setGen((g) => g + 1)} />}
      <main className="tk-body">
        <section className="tk-say">
          <p className="tk-n">{i + 1} / {SCENES_B.length}</p>
          <h1>{scene.title}</h1>
          {scene.say}
          <p className="tk-nav">
            <button type="button" className="ghost" onClick={() => go(i - 1)} disabled={i === 0}>이전</button>
            <button type="button" onClick={() => go(i + 1)} disabled={i === SCENES_B.length - 1}>다음</button>
          </p>
        </section>
        <section className="tk-stage">
          {scene.choices && (
            <p className="tb-choices" role="group" aria-label="이 장에서 보일 것">
              {scene.choices.map((c, n) => (
                <button key={c} type="button" className={n === choice ? "on" : ""} aria-pressed={n === choice}
                  onClick={() => setChoice(n)}><kbd>{n + 1}</kbd>{c}</button>
              ))}
            </p>
          )}
          <div className={`tk-screen${scene.choices ? " clicky" : ""}`} key={gen}
            onClick={() => { if (scene.choices) { if (choice < scene.choices.length - 1) setChoice(choice + 1); else go(i + 1); } }}>
            {scene.stage(choice)}
          </div>
        </section>
      </main>
    </div>
  );
}
