"use client";

// 승인함(/console/approvals): 에이전트가 하려는 일을 승인·거절·고치기·취소하고, 연결된 세션을 닫는다.
import { useState, type FormEvent } from "react";
import { kst } from "../../lib/console.ts";
import type { Approvals as Data, ApprovalCard } from "../../lib/console-types.ts";
import { Act, useSend } from "./Act.tsx";
import { LeftChip, Tile } from "./Parts.tsx";
import { BandHead, ConsolePage } from "./Shell.tsx";

function band(d: Data) {
  const waiting = d.cards.filter((c) => c.status === "approved").length;
  const dl = d.deadline;
  return (
    <>
      <BandHead title="승인함" sub="내 링크로 연결한 AI 에이전트가 앱 켜기, 출처 등록, 메일 보내기처럼 사람의 확인이 필요한 일을 하려 하면 여기에 붙잡아 둡니다. 승인해도 보류 시간 동안은 취소할 수 있습니다." />
      <div className="band-tiles two">
        <Tile color={d.nav.approvals ? "hold" : "ok"} icon="inbox" label="기다리는 결정" value={d.nav.approvals} unit="개" sub={`승인 뒤 보류 중 ${waiting}개`} />
        {dl ? <Tile color="hold" icon="clock" label="가장 이른 마감" value={dl.hours || "곧"} unit={dl.hours ? "시간 남음" : " 마감"} sub={`${dl.what}, ${kst(dl.at)}까지`} />
          : <Tile color="ok" icon="clock" label="가장 이른 마감" value="없음" sub="기다리는 결정이 없습니다." />}
      </div>
    </>
  );
}

function Edit({ c, reload }: { c: ApprovalCard; reload: () => void }) {
  const [text, setText] = useState(String(c.arguments.body ?? ""));
  const { busy, note, send } = useSend();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const out = await send(`/api/console/approvals/${encodeURIComponent(c.id)}`, { do: "edit", body: text });
    if (out.ok || out.status === 401) reload(); // 401이면 토큰 칸으로
  };
  return (
    <details><summary>고치기</summary>
      <form onSubmit={submit}>
        <textarea rows={5} aria-label="고칠 본문" value={text} onChange={(e) => setText(e.target.value)} />
        <button type="submit" disabled={busy}>고친 내용으로 두기(다시 승인 필요)</button>
        {note && <p className="warn" role="alert">{note}</p>}
      </form>
    </details>
  );
}

function Card({ c, reload }: { c: ApprovalCard; reload: () => void }) {
  const path = `/api/console/approvals/${encodeURIComponent(c.id)}`;
  const targets = new Set(Object.keys(c.to));
  return (
    <li>
      <div className="app-head"><h2>{c.what}</h2>{c.left !== null && <LeftChip hours={c.left} />}</div>
      <p className="muted">{c.status_name}. 에이전트 {c.agent}.{" "}
        {c.commit_after ? `${kst(c.commit_after)}에 나갑니다.` : c.decide_by ? `${kst(c.decide_by)}까지 승인하지 않으면 버립니다.` : ""}</p>
      <div className="table-wrap"><table className="facts"><tbody>
        {Object.entries(c.to).map(([k, v]) => <tr key={`to-${k}`}><th>받는 쪽</th><td>{String(v ?? "")}</td></tr>)}
        {Object.entries(c.arguments).filter(([k]) => !targets.has(k) && k !== "actor").map(([k, v]) => (
          <tr key={k}><th>{k}</th><td className="pre">{typeof v === "string" ? v : JSON.stringify(v)}</td></tr>
        ))}
      </tbody></table></div>
      {c.marks.map((m, i) => (
        <p className="warn" role="alert" key={i}>{m.mark === "from_untrusted"
          ? `받는 쪽(${m.arg})이 에이전트가 읽은 외부 글에만 있던 값입니다. 공격일 수 있습니다.`
          : `받는 쪽(${m.arg})이 출처가 알려 준 문의처가 아닙니다.`}</p>
      ))}
      {c.dropped.length > 0 && <p className="muted">서식으로 다시 만들며 뺀 칸: {c.dropped.join(", ")}</p>}
      <p className="muted">왜 붙잡았나: {c.reason}</p>
      {c.evidence.length > 0 && (
        <details><summary>이 에이전트가 본 외부 글 {c.evidence.length}개</summary>
          <ul className="report">{c.evidence.map((e, i) => (
            <li key={i}>{kst(e.at)}, {e.tool} {Object.entries(e.args ?? {}).map(([k, v]) => `${k}=${String(v)}`).join(" ")}</li>
          ))}</ul>
        </details>
      )}
      <div className="decide">
        {c.status === "held" ? (
          <>
            <Act path={path} body={{ do: "approve" }} label="승인" done={reload} />
            <Act path={path} body={{ do: "reject" }} label="거절" ghost done={reload} />
          </>
        ) : <Act path={path} body={{ do: "cancel" }} label="취소" ghost done={reload} />}
      </div>
      {c.status === "held" && "body" in c.arguments && <Edit c={c} reload={reload} />}
    </li>
  );
}

function body(d: Data, reload: () => void) {
  return (
    <>
      {!d.cards.length && <p className="empty">기다리는 요청이 없습니다.</p>}
      <ul className="app-list">{d.cards.map((c) => <Card key={c.id} c={c} reload={reload} />)}</ul>
      <h2>연결된 에이전트</h2>
      {!d.sessions.length && <p className="muted">연결된 에이전트가 없습니다.</p>}
      <ul className="app-list">{d.sessions.map((s) => (
        <li key={s.id}>
          <p><strong>{s.agent}</strong> <span className="muted">마지막 사용 {kst(s.last_seen_at)}</span></p>
          <p className="muted">{s.flags.length ? s.flags.join(", ") : "아직 아무것도 읽지 않음"}</p>
          <Act path={`/api/console/sessions/${encodeURIComponent(s.id)}/close`} label="이 세션 닫기(기다리는 요청도 버림)" ghost
            ask="이 세션을 닫으면 기다리는 요청도 버립니다. 닫을까요?" done={reload} />
        </li>
      ))}</ul>
      {d.done.length > 0 && (
        <>
          <h2>지난 요청</h2>
          <div className="table-wrap"><table>
            <thead><tr><th>때</th><th>도구</th><th>결과</th></tr></thead>
            <tbody>{d.done.map((a) => <tr key={a.id}><td>{kst(a.requested_at)}</td><td><code>{a.tool}</code></td><td>{a.status_name}</td></tr>)}</tbody>
          </table></div>
        </>
      )}
    </>
  );
}

export function ConsoleApprovals() {
  return <ConsolePage<Data> where="approvals" title="승인함" path="/api/console/approvals"
    ready={(d, reload) => ({ band: band(d), body: body(d, reload) })} />;
}
