"use client";
// 실제 화면을 담되 눌리지 않게 막는다(덮개). 바꾸는 건 슬라이드의 버튼뿐이다.
// backend 화면은 공개 검색이 답하는지 먼저 보고, 닿지 않으면 fallback(떠 온 결과)을 그린다.
import { useEffect, useState, type ReactNode } from "react";
import { API } from "../../lib/session.ts";

const PROBE_MS = 4000;

async function reachable(src: string, backend: boolean): Promise<boolean> {
  if (backend && !API) return false;
  const url = backend ? `${API.replace(/\/+$/, "")}/api/public/apps/shop-help/search?q=${encodeURIComponent("반품")}` : src;
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), PROBE_MS);
  try {
    const r = await fetch(url, { method: backend ? "GET" : "HEAD", cache: "no-store", signal: stop.signal });
    return r.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

export function Live({ src, title, backend = false, sandbox = false, fallback }: {
  src: string; title: string; backend?: boolean; sandbox?: boolean; fallback?: ReactNode;
}) {
  const [ok, setOk] = useState<boolean | null>(null);
  useEffect(() => {
    let on = true;
    setOk(null);
    void reachable(src, backend).then((v) => { if (on) setOk(v); });
    return () => { on = false; };
  }, [src, backend]);
  if (ok === null) return <div className="tk-empty"><p>화면을 여는 중입니다…</p></div>;
  if (!ok) return fallback ? <div className="tk-static top">{fallback}</div>
    : <div className="tk-empty"><p>이 화면에 닿지 않습니다.</p></div>;
  return (
    <div className="tb-live">
      {/* 떠 온 정적 화면은 스크립트 없이 연다(sandbox). 이 탭의 저장소에 닿을 길이 없다 */}
      <iframe className="tk-frame" src={src} title={title} tabIndex={-1}
        sandbox={sandbox ? "allow-same-origin" : undefined} />
      <div className="tb-cover" aria-hidden="true" />
    </div>
  );
}
