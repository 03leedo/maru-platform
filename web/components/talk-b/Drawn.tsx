"use client";
// 그려 넣은 실제 화면. 실제 사이트·콘솔과 같은 마크업과 같은 스타일시트로 그리고, 값은 떠 온 것을 넣는다.
// 클릭은 화면에 닿지 않는다(덱이 무대 클릭을 "다음"으로 쓴다). 인터넷이나 데모 링크 없이 늘 같다.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Dashboard } from "../../lib/types.ts";
import { ConsoleApp } from "../console/AppDetail.tsx";
import { ConsoleApps, ConsoleHome } from "../console/Overview.tsx";
import { ConsoleFixture } from "../console/Shell.tsx";
import { Ready } from "../DashboardApp.tsx";
import { FIX } from "./captures.ts";

// 고정 크기(w×h)로 그린 화면을 무대 크기에 맞춰 줄인다.
export function Scaled({ w, h, children }: { w: number; h: number; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [k, setK] = useState(0);
  const [left, setLeft] = useState(0);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const fit = () => {
      const s = Math.min(el.clientWidth / w, el.clientHeight / h);
      setK(s);
      setLeft(Math.max(0, (el.clientWidth - w * s) / 2));
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [w, h]);
  return (
    <div className="tb-scaled" ref={box}>
      <div className="tb-scaled-in" style={{ width: w, height: h, marginLeft: left, transform: `scale(${k})`, visibility: k ? "visible" : "hidden" }}>
        {children}
      </div>
    </div>
  );
}

// 바람마켓 고객센터(web/public/shop/index.html과 같은 마크업). 결과 칸만 떠 온 검색 결과로 채운다(shop.js와 같은 모양).
export type ShopHit = { title: string; source: string; body: string };
const SOURCES: Record<string, string> = { shop_help: "자주 묻는 질문", shop_terms: "이용약관" };
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

function shopDoc(q: string, hits: readonly ShopHit[] | null): string {
  const status = hits
    ? `'${esc(q)}'에 맞는 답 ${hits.length}개 (뜻이 비슷한 글까지)`
    : "자주 묻는 질문과 이용약관에서 답을 찾아 드려요.";
  const items = (hits ?? []).map((h) =>
    `<li><h2>${esc(h.title)}</h2><p>${esc(h.body)}</p><p class="from"><b>근거 </b>${esc(SOURCES[h.source] ?? "고객센터 자료")}</p></li>`).join("");
  const chips = ["반품 언제까지 돼요", "오늘 주문하면 언제 와요", "포인트 유효기간", "돈 언제 돌려받아요"]
    .map((c) => `<button type="button">${c}</button>`).join("");
  return `<!doctype html><html lang="ko"><head><meta charset="utf-8"><base href="${location.origin}/">
<link rel="stylesheet" href="/shop/shop.css"><style>html,body{overflow:hidden}</style></head><body>
<header class="top"><a class="brand">바람<span>마켓</span></a><nav aria-label="쇼핑몰 메뉴"><a>카테고리</a><a>오늘의 특가</a><a>새로 들어온</a><a aria-current="page">고객센터</a></nav><span class="fake">가상 쇼핑몰</span></header>
<main><section class="ask"><h1>무엇을 도와드릴까요?</h1><form id="ask" role="search"><input id="q" type="search" value="${esc(q)}" placeholder="예: 반품 언제까지 돼요?"><button type="submit">찾기</button></form>
<div class="chips">${chips}</div></section>
<section class="answers"><p id="status" class="status">${status}</p><ol id="results" class="results">${items}</ol></section>
${hits ? "" : `<section class="topics"><div><b>주문</b><span>취소·변경·영수증</span></div><div><b>배송</b><span>배송비·출고·새벽 배송</span></div><div><b>교환·반품</b><span>기한·배송비·하자</span></div><div><b>결제·환불</b><span>환불 시기·할부·쿠폰</span></div><div><b>회원</b><span>적립금·등급·개인정보</span></div></section>`}
</main><footer class="foot"><p>바람마켓은 발표용으로 지어낸 가상 쇼핑몰입니다. 이 페이지의 검색은 마루 공개 검색 API로 돌아갑니다(토큰 없이, 이 사이트에서만).</p></footer></body></html>`;
}

export function ShopDrawn({ q, hits }: { q: string; hits: readonly ShopHit[] | null }) {
  const [doc, setDoc] = useState("");
  useEffect(() => setDoc(shopDoc(q, hits)), [q, hits]);
  return (
    <div className="tb-browser">
      <p className="tb-browser-bar"><span /><span /><span /><code>maru.pusan.dev/shop</code></p>
      <div className="tb-browser-body">
        <Scaled w={1200} h={760}>
          {doc && <iframe className="tb-drawn-frame" srcDoc={doc} title="바람마켓 고객센터(그린 화면)" tabIndex={-1} />}
        </Scaled>
      </div>
    </div>
  );
}

// 마루 콘솔: 무대 폭을 꽉 채워 그린다(폭 1440 기준으로 줄이고, 높이는 무대에 맞춘다).
// html이 있으면 떠 온 마크업, 아니면 children(실제 콘솔 컴포넌트에 떠 온 응답을 넣은 것).
// hot: 누를 곳(선택자)에 고리를 그린다. focus: 그 id가 보이게 화면을 올린다.
export function ConsoleView({ path, html, hot, focus, children }:
  { path: string; html?: string; hot?: string; focus?: string; children?: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const [k, setK] = useState(0);
  const [vh, setVh] = useState(0);
  const [ch, setCh] = useState(0);  // 그린 화면의 실제 높이(줄이기 전)
  const W = 1440;
  useEffect(() => {
    const el = inner.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setCh(el.offsetHeight));
    ro.observe(el);
    return () => ro.disconnect();
  }, [html]);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const fit = () => { const s = el.clientWidth / W; setK(s); setVh(el.clientHeight / s); };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // 누를 곳 고리, 그리고 focus가 있으면 그 자리까지 내려 둔다(바퀴로 더 내리고 올릴 수 있다).
  useEffect(() => {
    const root = inner.current;
    const el = box.current;
    if (!root || !el || !k) return;
    const t = setTimeout(() => {
      root.querySelectorAll(".tb-hot").forEach((n) => n.classList.remove("tb-hot"));
      if (hot) root.querySelector(hot)?.classList.add("tb-hot");
      const f = focus ? root.querySelector<HTMLElement>(`#${focus}`) : null;
      el.scrollTop = f ? f.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop - 16 : 0;
    }, 30);
    return () => clearTimeout(t);
  }, [hot, focus, html, k]);
  return (
    <div className="tb-browser full">
      <p className="tb-browser-bar"><span /><span /><span /><code>maru.pusan.dev{path}</code></p>
      <div className="tb-browser-body scroll" ref={box}>
        <div style={{ height: Math.max(ch, vh) * k, overflow: "hidden" }}>
          <div className="tb-scaled-in" style={{ width: W, transform: `scale(${k})`, visibility: k ? "visible" : "hidden", ["--vh" as string]: `${vh}px` }}>
            {html
              ? <div ref={inner} className="tb-drawn-console" dangerouslySetInnerHTML={{ __html: html }} />
              : <div ref={inner} className="tb-drawn-console">{children}</div>}
          </div>
        </div>
      </div>
    </div>
  );
}

// 실제 콘솔 컴포넌트를 떠 온 응답(FIX)으로 그린다. API를 부르지 않는다.
export function RealConsole({ page, app }: { page: "home" | "apps" | "app"; app?: string }) {
  const value = useMemo(() => (app ? { ...FIX, "?app": { app, path: `/api/console/apps/${app}` } } : FIX), [app]);
  return (
    <ConsoleFixture.Provider value={value}>
      {page === "home" ? <ConsoleHome /> : page === "apps" ? <ConsoleApps /> : <ConsoleApp />}
    </ConsoleFixture.Provider>
  );
}

// 실제 대시보드 화면(DashboardApp의 Ready)에 떠 온 응답을 넣는다. 검색칸은 그리기만 한다.
export function RealDashboard({ data }: { data: unknown }) {
  return (
    <div className="dash">
      <header className="dash-top">
        <a className="wordmark"><span className="glyph" aria-hidden="true" />마루</a>
        <nav aria-label="대시보드 바깥"><a>소개</a><a>데모 대시보드</a></nav>
      </header>
      <Ready state={{ kind: "ready", data: data as Dashboard, demo: false, note: "", search: null }} />
    </div>
  );
}
