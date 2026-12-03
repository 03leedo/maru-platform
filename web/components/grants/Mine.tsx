"use client";

// 내 지원사업(/me), 알림함(/me/alerts), 알림 근거(/me/alert?id=), 내 정보 지우기(/me/delete).
import { useEffect, useState } from "react";
import { kst } from "../../lib/console.ts";
import { calendarUrl, dDay, GROUPS, groupOf, meLink, type Group } from "../../lib/grants.ts";
import { API, apiSend, store, stored } from "../../lib/session.ts";
import { Page, States, takeToken, TokenAsk, useMine } from "./Frame.tsx";

const NAMES: Record<Group, string> = { eligible: "해당", near: "거의 해당", unknown: "확인 필요" };

type Reason = { outcome: string; outcome_name: string; detail: string; quote: string | null };
type Program = {
  item_id: string; title: string; org: string | null; deadline: string | null; d_day: number | null;
  next_change: { on: string; before_name: string; after_name: string } | null; near: string[]; reasons: Reason[];
};
type Programs = { as_of: string; group: Group; counts: Record<Group, number>; hidden: number; items: Program[] };
type Alert = { id: string; message: string; sent_at: string | null; status: string; item_id: string; evidence: boolean };
type Pair = { kind: string; before: string | null; after: string | null; where: string };
type Evidence = { id: string; item_id: string; title: string; message: string; sent_at: string | null; quotes: string[]; pairs: Pair[] };

const programsPath = () => `/api/me/programs?${new URLSearchParams({ group: groupOf(new URLSearchParams(location.search).get("group")) })}`;
const alertsPath = () => "/api/me/alerts";
const evidencePath = () => {
  const id = new URLSearchParams(location.search).get("id");
  return id ? `/api/me/alerts/${encodeURIComponent(id)}` : null;
};

function Card({ p, group }: { p: Program; group: Group }) {
  return (
    <li className="g-card">
      <div className="app-head"><span className={`pill ${group === "eligible" ? "ok" : group === "near" ? "hold" : "info"}`}>{NAMES[group]}</span>
        <h3><a href={`/programs?${new URLSearchParams({ id: p.item_id })}`}>{p.title}</a></h3></div>
      <p className="muted">{p.org && `${p.org}, `}{p.deadline ? `마감 ${p.deadline} (${dDay(p.d_day)})` : dDay(null)}</p>
      {p.next_change && <p className="note">{p.next_change.on}부터 판정이 바뀝니다: {p.next_change.before_name}에서 {p.next_change.after_name}(으)로</p>}
      {group === "near" && (
        <><p><strong>이 조건 하나만 맞으면 됩니다</strong></p><ul className="report">{p.near.map((n, i) => <li key={i}>{n}</li>)}</ul></>
      )}
      <details open={group !== "eligible"}>
        <summary>판정 근거</summary>
        <ul className="report">{p.reasons.map((r, i) => (
          <li key={i}><strong>{r.outcome_name}</strong>, {r.detail}{r.quote && <blockquote>“{r.quote}”</blockquote>}</li>
        ))}</ul>
      </details>
    </li>
  );
}

export function MyPrograms() {
  const { state, load } = useMine<Programs>(programsPath);
  const [cal, setCal] = useState("");
  const [link, setLink] = useState("");
  const [copied, setCopied] = useState("");
  useEffect(() => {
    const t = stored();
    setCal(t && API ? calendarUrl(API, t) : "");
    setLink(t ? meLink(location.origin, t) : "");
  }, [state]);
  const copy = () => {
    const done = (ok: boolean) => setCopied(ok ? "복사했습니다." : "복사하지 못했습니다. 칸을 눌러 직접 복사합니다.");
    if (!navigator.clipboard) return done(false);
    navigator.clipboard.writeText(link).then(() => done(true), () => done(false));
  };
  const pick = (g: Group) => {
    history.replaceState(null, "", `/me?${new URLSearchParams({ group: g })}`);
    void load();
  };
  const d = state.kind === "ready" ? state.data : null;
  return (
    <Page title="내 지원사업" lede={d ? `${d.as_of} 기준. 해당하지 않는 사업 ${d.hidden}개는 숨겼습니다.` : undefined}
      actions={<div className="band-actions"><a className="btn" href="/me/edit">조건 고치기</a><a className="btn ghost" href="/me/alerts">알림함</a></div>}>
      <States state={state} reload={() => void load()} />
      {d && (
        <>
          <div className="key-note"><strong>아래 주소가 내 열쇠입니다.</strong> 북마크해 두세요. 다른 사람에게 보여 주지 말고, 잃으면 되찾을 수 없습니다.
            <div className="my-link">
              <label className="sr" htmlFor="my-link">내 링크</label>
              <input id="my-link" type="text" readOnly value={link} onFocus={(e) => e.currentTarget.select()} />
              <button type="button" className="ghost" onClick={copy}>복사</button>
            </div>
            {copied && <span className="muted" role="status">{copied}</span>}
          </div>
          <nav className="g-tabs" aria-label="판정으로 나누기">
            {GROUPS.map((g) => (
              <button key={g} type="button" className={g === d.group ? undefined : "ghost"} aria-pressed={g === d.group} onClick={() => pick(g)}>
                {NAMES[g]} {d.counts[g]}</button>
            ))}
          </nav>
          {d.items.length ? <ul className="app-list">{d.items.map((p) => <Card key={p.item_id} p={p} group={d.group} />)}</ul>
            : <p className="empty">여기에 해당하는 사업이 없습니다.</p>}
          <section className="panel"><div className="ph"><h2>더 하기</h2></div><div className="pb g-more">
            {cal && <p><a href={cal}>캘린더에 마감일 넣기(ICS)</a> <span className="muted">이 주소에도 내 링크가 들어 있습니다. 달력 앱에만 넣습니다.</span></p>}
            <p><a href="/console">앱 콘솔</a> · <a href="/console/approvals">승인함</a> · <a href="/console/managers">내 관리자</a> · <a href="/console/manage">내가 맡은 사람</a></p>
            <p><a href="/me/delete">내 정보 지우기</a></p>
          </div></section>
        </>
      )}
    </Page>
  );
}

export function MyAlerts() {
  const { state, load } = useMine<{ alerts: Alert[] }>(alertsPath);
  const d = state.kind === "ready" ? state.data : null;
  return (
    <Page title="알림함" actions={<div className="band-actions"><a className="btn ghost" href="/me">내 지원사업으로</a></div>}>
      <States state={state} reload={() => void load()} />
      {d && (d.alerts.length ? (
        <ul className="items panel">{d.alerts.map((a) => (
          <li className="item info" key={a.id}>
            <span className="what"><span className="kind info">{kst(a.sent_at)}</span><span className="text">{a.message}</span>
              {a.status === "corrected" && <small>뒤에 바로잡은 알림이 있습니다.</small>}</span>
            <span className="go">{a.evidence && <a href={`/me/alert?${new URLSearchParams({ id: a.id })}`}>근거 보기</a>}</span>
          </li>
        ))}</ul>
      ) : <p className="empty">아직 받은 알림이 없습니다. 공고가 정정되어 내 판정이나 마감일이 바뀌면 여기에 쌓입니다.</p>)}
    </Page>
  );
}

export function AlertEvidence() {
  const { state, load } = useMine<Evidence>(evidencePath);
  const d = state.kind === "ready" ? state.data : null;
  return (
    <Page title="왜 이 알림을 받았나요" actions={<div className="band-actions"><a className="btn ghost" href="/me/alerts">알림함</a></div>}>
      <States state={state} reload={() => void load()} />
      {d && (
        <>
          <section className="panel"><div className="pb">
            <p><strong>{d.message}</strong></p>
            <p className="muted">{d.title} · <a href={`/programs?${new URLSearchParams({ id: d.item_id })}`}>공고 변경 이력</a></p>
          </div></section>
          <h2>근거가 된 공고 문장(정정 뒤)</h2>
          {d.quotes.length ? d.quotes.map((q, i) => <blockquote key={i}>“{q}”</blockquote>) : <p className="muted">근거 문장을 찾지 못했습니다.</p>}
          <h2>이번 정정에서 바뀐 부분</h2>
          {d.pairs.length ? <Pairs pairs={d.pairs} /> : <p className="muted">근거 문장 자체는 그대로이고, 다른 곳의 변경으로 판정이 바뀌었습니다.</p>}
          <p className="note">참고용 정보입니다. 신청 전 최종 확인은 반드시 공고 원문에서 합니다.</p>
        </>
      )}
    </Page>
  );
}

const KIND: Record<string, string> = { modified: "수정", added: "추가", removed: "삭제" };

export function Pairs({ pairs }: { pairs: Pair[] }) {
  return (
    <ul className="g-pairs">{pairs.map((p, i) => (
      <li key={i} className={`k-${p.kind}`}>
        <span className="muted">{KIND[p.kind] ?? p.kind}, {p.where}</span>
        {p.before && <span className="old">{p.before}</span>}
        {p.after && <span className="new">{p.after}</span>}
      </li>
    ))}</ul>
  );
}

export function DeleteMe() {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  useEffect(() => { setToken(takeToken()); }, []);
  const go = async () => {
    if (!token) return;
    setBusy(true);
    const out = await apiSend("/api/me", token, {}, "DELETE");
    setBusy(false);
    if (out.ok) { store(null); location.assign("/grants?deleted=1"); }
    else if (out.status === 401) { store(null); setToken(null); }
    else setNote(out.note);
  };
  return (
    <Page title="내 정보 지우기">
      {token === null && <TokenAsk onToken={() => setToken(stored())} />}
      {token && (
        <section className="panel token-card"><div className="pb">
          <p>이 링크로 남긴 것을 모두 지웁니다: 넣은 조건, 지켜보기, 판정 기록, 알림, 관리자 연결, 올린 파일. 되돌릴 수 없고, 이 링크는 더 열리지 않습니다.</p>
          <p><button type="button" className="danger" disabled={busy} onClick={() => void go()}>{busy ? "지우는 중" : "모두 지우기"}</button>{" "}
            <a href="/me">지우지 않고 돌아가기</a></p>
          {note && <p className="warn" role="alert">{note}</p>}
        </div></section>
      )}
    </Page>
  );
}
