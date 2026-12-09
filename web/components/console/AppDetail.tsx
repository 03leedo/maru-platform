"use client";

// 앱 하나(/console/app?app=<앱>&a=&b=). 판 비교는 고르고 보낼 때만 돌린다(쿼리에 a·b가 둘 다 있을 때).
import { useContext, useEffect, useState } from "react";
import { comma, kst, pct } from "../../lib/console.ts";
import type { AppDetail } from "../../lib/console-types.ts";
import { Avatar, Bar, Bars, GridTile, Items, Tile } from "./Parts.tsx";
import { Runners } from "./Runners.tsx";
import { BandHead, ConsoleFixture, ConsolePage, Shell } from "./Shell.tsx";

const STATE = { enabled: "켜 있음", was: "켠 적 있음", draft: "초안" } as const;

function query(): { app: string; path: string } | null {
  const q = new URLSearchParams(location.search);
  const app = q.get("app")?.trim();
  if (!app) return null;
  const pick = new URLSearchParams();
  for (const k of ["a", "b"]) { const v = q.get(k); if (v && /^\d+$/.test(v)) pick.set(k, v); }
  const s = pick.toString();
  return { app, path: `/api/console/apps/${encodeURIComponent(app)}${s ? `?${s}` : ""}` };
}

function band(d: AppDetail) {
  const v = d.app;
  const sent = v.days.reduce((a, b) => a + b, 0);
  const dash = d.dashboard_version !== null
    ? `/dashboard#${new URLSearchParams({ app: v.id, v: String(d.dashboard_version) })}` : null;
  return (
    <>
      <div className="band-head">
        <div className="title-row"><Avatar id={v.id} title={v.title} badge={v.badge} />
          <div><h1>{v.title}</h1>
            <p><span className="id">{v.id}</span> {v.current ? `판 ${v.current} 켜 있음` : "아직 켜지 않음"}.
              {" "}{d.sensitivity}, 구독자는 {d.definition.subjects.model}. 지켜보는 사람 {d.watchers}명.</p></div></div>
        <div className="band-actions">
          {dash && <a className="btn" href={dash}>대시보드 열기</a>}
          {d.front_page && <a className={`btn${dash ? " ghost" : ""}`} href={`/a?app=${encodeURIComponent(v.id)}`}>앱 화면 열기</a>}
          <a className="btn ghost" href="#versions">판 비교</a><a className="btn ghost" href="#budget">예산</a>
        </div>
      </div>
      <div className="band-tiles">
        <Tile color="info" icon="apps" label="켠 판" value={v.current ? `판 ${v.current}` : "없음"}
          sub={`판 ${v.versions}개${v.drafts ? `, 초안 ${v.drafts}` : ""}`} />
        <Tile color="alert" icon="bell" label="지난 7일 알림" value={sent} unit="개"><Bars counts={v.days} label={`지난 7일 알림 ${sent}개`} /></Tile>
        <GridTile grid={d.grid} />
        {v.budget ? (
          <Tile color={v.budget.ratio >= d.warn ? "hold" : "info"} icon="token" label="오늘 토큰" value={comma(v.budget.today)} unit={` / ${comma(v.budget.daily)}`}>
            <Bar ratio={v.budget.ratio} warn={d.warn} />
          </Tile>
        ) : <Tile color="info" icon="token" label="오늘 토큰" value={0} sub={`켜면 하루 한도 ${comma(d.cap)} 토큰 안에서 돕니다.`} />}
      </div>
    </>
  );
}

function Compare({ d }: { d: AppDetail }) {
  const { a, b, result: r } = d;
  return (
    <>
      <form className="compare" method="get" action="/console/app#versions">
        <input type="hidden" name="app" value={d.app.id} />
        <label>기준 판 <select name="a" defaultValue={a ?? undefined}>{d.versions.map((v) => <option key={v.version} value={v.version}>{v.version}</option>)}</select></label>
        <label>바꾼 판 <select name="b" defaultValue={b ?? undefined}>{d.versions.map((v) => <option key={v.version} value={v.version}>{v.version}</option>)}</select></label>
        <button type="submit">지난 정정으로 다시 돌려 나란히 보기</button>
      </form>
      <p className="muted">녹화본만 써서 토큰이 들지 않습니다. 고르고 보낼 때만 돌립니다.</p>
      {d.note && <p className="warn" role="alert">{d.note}</p>}
      {d.changes && (
        <>
          <h3>판 {a} → 판 {b}에서 고친 곳</h3>
          {!d.changes.length ? <p className="muted">판 번호 말고는 같습니다.</p> : (
            <div className="table-wrap"><table className="ledger">
              <thead><tr><th>자리</th><th>판 {a}</th><th>판 {b}</th></tr></thead>
              <tbody>{d.changes.map((c) => <tr key={c.path}><td><code>{c.path}</code></td><td><s className="before">{c.before}</s></td><td><strong className="after">{c.after}</strong></td></tr>)}</tbody>
            </table></div>
          )}
          {d.changes_total > d.changes.length && <p className="muted">그 밖에 {d.changes_total - d.changes.length}곳을 더 고쳤습니다.</p>}
        </>
      )}
      {r && (
        <>
          <h3>기록된 정정으로 다시 돌린 결과</h3>
          <p className="muted">녹화본이 없는 정정은 세지 못합니다(판 {a} {r.against_missing ?? 0}건, 판 {b} {r.missing_cassettes ?? 0}건).</p>
          <div className="table-wrap"><table>
            <thead><tr><th /><th>판 {a}</th><th>판 {b}</th></tr></thead>
            <tbody>{Object.entries(r.summary).map(([k, v]) => <tr key={k}><th>{k}</th><td>{r.against_summary?.[k] ?? ""}</td><td>{v}</td></tr>)}</tbody>
          </table></div>
          {r.diff && (
            <>
              <p>판 {b}에서 새로 생긴 알림 {r.diff.new}개(맞는 알림 {r.diff.right_new}, 가짜 알림 {r.diff.fake_new}), 사라진 알림 {r.diff.gone}개, 내용이 바뀐 알림 {r.diff.changed}개.</p>
              {r.diff.broken_tests > 0 && <p className="warn" role="alert">맞다고 표시한 알림 {r.diff.broken_tests}개가 판 {b}에서 사라집니다(깨진 시험).</p>}
            </>
          )}
        </>
      )}
    </>
  );
}

function body(d: AppDetail) {
  const v = d.app;
  const def = d.definition;
  const st = v.status;
  const bud = v.budget;
  return (
    <>
      <nav className="toc" aria-label="이 쪽의 차례"><a href="#status">개요와 상태</a><a href="#runners">러너</a><a href="#definition">정의</a><a href="#versions">판</a><a href="#budget">예산</a></nav>
      <section id="status">
        <h2>개요와 상태</h2>
        {d.mine.length > 0 && <Items rows={d.mine} here />}
        {st ? (
          <>
            <h3>지난 7일 상태 보고</h3>
            <ul className="report">{d.lines.map((l) => <li key={l}>{l}</li>)}</ul>
            <div className="table-wrap"><table className="facts"><tbody>
              <tr><th>수집</th><td>{st.runs !== null ? `${st.runs}번, 가장 긴 빈틈 ${st.longest_gap_hours}시간` : "이 서버에서는 수집 기록을 볼 수 없습니다"}</td></tr>
              <tr><th>나간 알림</th><td>{st.sent}개</td></tr>
              <tr><th>붙잡힌 알림</th><td className={st.held ? "warn-num" : undefined}>{st.held}개</td></tr>
            </tbody></table></div>
          </>
        ) : <p className="muted">아직 켜지 않아 상태 보고가 없습니다. 켜면 수집, 알림, 예산 상태가 여기에 보입니다.</p>}
      </section>

      <section id="runners">
        <h2>러너</h2>
        <Runners app={v.id} />
      </section>

      <section id="definition">
        <h2>정의</h2>
        <p className="muted">{v.current ? `켜 있는 판 ${v.latest}` : `가장 새 초안, 판 ${v.latest}`}의 내용입니다. 앱은 이 설정 한 장으로 돕니다.</p>
        <h3>읽는 출처</h3>
        <div className="table-wrap"><table>
          <thead><tr><th>출처</th><th>읽는 키</th><th>첨부</th></tr></thead>
          <tbody>{def.sources.map((s) => <tr key={s.id}><td>{s.title}<span className="id">{s.id}</span></td><td>{s.read.map((k) => <code key={k}>{k} </code>)}</td><td>{s.attachments ? "읽음" : "읽지 않음"}</td></tr>)}</tbody>
        </table></div>
        <h3>필드</h3>
        <div className="table-wrap"><table>
          <thead><tr><th>필드</th><th>종류</th><th>어디서</th><th>안내</th></tr></thead>
          <tbody>{def.fields.map((f) => <tr key={f.name}><td>{f.label}<span className="id">{f.name}</span></td><td>{f.type}</td>
            <td>{f.from}{f.fallback && <><br /><span className="muted">없으면 {f.fallback}</span></>}</td><td>{f.guide}</td></tr>)}</tbody>
        </table></div>
        <h3>구독자</h3>
        <p>{def.subjects.model}{def.subjects.attributes.length > 0 && ", 아래 속성으로 판정합니다(값은 개인정보 금고에 있습니다)"}.</p>
        {def.subjects.attributes.length > 0 && (
          <div className="table-wrap"><table><thead><tr><th>속성</th><th>종류</th></tr></thead>
            <tbody>{def.subjects.attributes.map((a) => <tr key={a.name}><td>{a.label}<span className="id">{a.name}</span></td><td>{a.type}</td></tr>)}</tbody></table></div>
        )}
        <h3>알림</h3>
        <ul className="report">
          {def.alerts.rules.map((r, i) => <li key={i}>{r.on}{r.fields.length > 0 && `: ${r.fields.join(", ")}`}{r.urgent.length > 0 && ` (곧바로: ${r.urgent.join(", ")})`}</li>)}
          <li>보내는 곳: {def.alerts.channels.join(", ")}</li>
          <li>붙잡는 기준: 한 정정이 {def.alerts.hold.mass_impact}명보다 많은 사람에게 닿거나, 근거 신뢰도가 {def.alerts.hold.min_confidence}보다 낮을 때</li>
        </ul>
        <details><summary>정의 원본(JSON)</summary><pre><code>{d.raw}</code></pre></details>
      </section>

      <section id="versions">
        <h2>판</h2>
        <div className="table-wrap"><table>
          <thead><tr><th>판</th><th>상태</th><th>넣은 때</th></tr></thead>
          <tbody>{d.versions.map((x) => <tr key={x.version}><td>판 {x.version}</td>
            <td>{x.state === "enabled" ? <strong>{STATE.enabled}</strong> : STATE[x.state]}</td><td>{kst(x.created_at)}</td></tr>)}</tbody>
        </table></div>
        <Compare d={d} />
      </section>

      <section id="budget">
        <h2>예산</h2>
        {bud ? (
          <>
            <div className="meter">
              <p><strong>하루 한도</strong> 오늘 {comma(bud.today)} / {comma(bud.daily)} 토큰</p>
              <div className={`bar${bud.ratio >= d.warn ? " hot" : ""}`} role="img" aria-label={`하루 한도의 ${Math.round(bud.ratio * 100)}%`}><i style={{ width: pct(bud.ratio) }} /></div>
              <p className="muted">지난 7일 {comma(bud.period)} 토큰.</p>
            </div>
            {bud.shared_daily !== null && bud.shared_ratio !== null && (
              <div className="meter">
                <p><strong>다른 앱들의 공동 몫</strong> 오늘 {comma(bud.shared_today ?? 0)} / {comma(bud.shared_daily)} 토큰</p>
                <div className={`bar${bud.shared_ratio >= d.warn ? " hot" : ""}`} role="img" aria-label={`공동 몫의 ${Math.round(bud.shared_ratio * 100)}%`}><i style={{ width: pct(bud.shared_ratio) }} /></div>
                <p className="muted">주 앱 밖의 앱들이 하루 전체 한도의 {d.shared_pct}%를 함께 씁니다.</p>
              </div>
            )}
          </>
        ) : <p>켜면 하루 한도 {comma(d.cap)} 토큰 안에서 돕니다.</p>}
        <p className="muted">한도를 바꾸려면 에이전트에게 말합니다. 올리는 것은 승인함에서 확인합니다.</p>
      </section>
    </>
  );
}

export function ConsoleApp() {
  const [q, setQ] = useState<{ app: string; path: string } | null | undefined>(undefined);
  const fixture = useContext(ConsoleFixture);
  useEffect(() => { setQ((fixture?.["?app"] as { app: string; path: string } | undefined) ?? query()); }, [fixture]);
  if (q === null) {
    return (
      <Shell where="apps" nav={null} band={<BandHead title="앱" />}>
        <p className="flag error">주소에 앱이 없습니다. <a href="/console/apps">내 앱</a>에서 고릅니다.</p>
      </Shell>
    );
  }
  return <ConsolePage<AppDetail> where="apps" title="앱" path={q?.path ?? null}
    ready={(d) => ({ band: band(d), body: body(d) })} />;
}
