"use client";
// 발표 B판의 살아 있는 무대 두 가지.
// - LiveSearch: 바람마켓이 쓰는 공개 검색을 슬라이드가 직접 불러 그린다. 어떤 이유로든 실패하면(인터넷, 한도, CORS)
//   2026-12-09에 운영에서 찾아 둔 결과(data.ts)를 그리고 그렇다고 적는다. 질문마다 한 번만 부른다(앱의 1분 한도를 아낀다).
// - LiveFrame: 떠 온 정적 화면을 덮개를 씌워 담는다(눌리지 않는다). 닿는지는 장에 들어올 때 한 번만 본다.
import { useEffect, useState, type ReactNode } from "react";
import { API } from "../../lib/session.ts";
import { DATA } from "./data.ts";

const WAIT_MS = 4000;
const SOURCE: Record<string, string> = { shop_help: "자주 묻는 질문", shop_terms: "이용약관" };
const FIELD = /^([a-z_]+):\s([\s\S]*)$/;

type Hit = { title: string; source: string; body: string };

// 행 글은 "열: 값" 줄로 온다. 바람마켓 화면(shop.js)처럼 body 값과 이름 없는 줄만 남긴다.
function bodyOf(text: string): string {
  return text.split("\n").flatMap((line) => {
    const m = FIELD.exec(line);
    return !m ? [line] : m[1] === "body" ? [m[2]] : [];
  }).map((s) => s.trim()).filter(Boolean).join(" ");
}

const asked = new Map<string, Promise<Hit[] | null>>();

function ask(q: string): Promise<Hit[] | null> {
  let p = asked.get(q);
  if (!p) {
    p = (async () => {
      if (!API) return null;
      const stop = new AbortController();
      const timer = setTimeout(() => stop.abort(), WAIT_MS);
      try {
        const r = await fetch(`${API.replace(/\/+$/, "")}/api/public/apps/shop-help/search?q=${encodeURIComponent(q)}`,
          { headers: { Accept: "application/json" }, signal: stop.signal });
        if (!r.ok) return null;
        const hits = (await r.json()).hits as { title?: string; source: string; text?: string }[];
        return hits.map((h) => ({ title: h.title ?? "", source: h.source, body: bodyOf(h.text ?? "") }));
      } catch {
        return null;
      } finally {
        clearTimeout(timer);
      }
    })();
    // 실패는 기억하지 않는다: 다음에 이 질문을 고르면 다시 불러 본다
    void p.then((v) => { if (!v) asked.delete(q); });
    asked.set(q, p);
  }
  return p;
}

export function LiveSearch({ q }: { q: string }) {
  const saved = DATA.searches.find((s) => s.q === q)?.hits ?? [];
  const [shown, setShown] = useState<{ q: string; hits: readonly Hit[]; live: boolean } | null>(null);
  useEffect(() => {
    let on = true;
    void ask(q).then((hits) => { if (on) setShown(hits ? { q, hits, live: true } : { q, hits: saved, live: false }); });
    return () => { on = false; };
  }, [q, saved]);
  // 새 질문의 답이 오기 전에는 앞의 답을 그대로 둔다(깜빡이지 않게)
  if (!shown) return <div className="tk-empty"><p>찾는 중입니다…</p></div>;
  return (
    <div className="tk-static top">
      <div className="tb-answers">
        <p className="tb-where">
          <span className="tb-shop">바람마켓 고객센터</span>
          {shown.live ? "마루 공개 검색에 지금 물은 결과" : "실시간 검색에 닿지 않아, 2026-12-09에 같은 질문으로 찾은 결과"}
        </p>
        <p className="tb-q"><span>고객이 물은 말</span>{shown.q}</p>
        <ol>
          {shown.hits.slice(0, 3).map((h) => (
            <li key={h.title + h.source}><b>{h.title}</b><p>{h.body}</p><small>근거 · {SOURCE[h.source] ?? h.source}</small></li>
          ))}
        </ol>
      </div>
    </div>
  );
}

async function reachable(url: string): Promise<boolean> {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), WAIT_MS);
  try {
    return (await fetch(url, { method: "HEAD", cache: "no-store", signal: stop.signal })).ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

// 정적 내보내기를 로컬에서 열면 /dashboard 대신 /dashboard.html이어야 한다
function local(src: string): string {
  if (typeof location === "undefined" || !/^(localhost|127\.0\.0\.1)$/.test(location.hostname)) return src;
  const [path, rest = ""] = src.split(/(?=[?#])/);
  return /\.[a-z]+$|\/$/.test(path) ? src : path + ".html" + rest;
}

export function LiveFrame({ src, probe, title, fallback, scripts }: {
  src: string; probe: string; title: string; fallback: ReactNode; scripts?: boolean;
}) {
  const [ok, setOk] = useState<boolean | null>(null);
  useEffect(() => {
    let on = true;
    void reachable(local(probe)).then((v) => { if (on) setOk(v); });
    return () => { on = false; };
  }, [probe]);
  if (ok === null) return <div className="tk-empty"><p>화면을 여는 중입니다…</p></div>;
  if (!ok) return <>{fallback}</>;
  return (
    <div className="tb-live">
      {/* 떠 온 정적 화면은 스크립트 없이 연다(sandbox). 마루 자기 화면(scripts)만 그대로 돌린다 */}
      {scripts
        ? <iframe className="tk-frame" src={local(src)} title={title} tabIndex={-1} />
        : <iframe className="tk-frame" src={src} title={title} tabIndex={-1} sandbox="allow-same-origin" />}
      <div className="tb-cover" aria-hidden="true" />
    </div>
  );
}
