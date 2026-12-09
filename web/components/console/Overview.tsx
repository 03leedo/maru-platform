"use client";

// 주의할 일(/console)과 내 앱(/console/apps). 둘 다 GET /api/console 한 번으로 그린다.
import { comma, kst } from "../../lib/console.ts";
import type { Overview } from "../../lib/console-types.ts";
import { AppGrid, Bar, Bars, GridTile, Items, LeftChip, Meter, Seg, Strip, Tile, stripLabel } from "./Parts.tsx";
import { BandHead, ConsolePage } from "./Shell.tsx";

const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0);

function counts(d: Overview) {
  const on = d.apps.filter((v) => v.current !== null).length;
  const drafts = sum(d.apps.map((v) => v.drafts));
  const sent = sum(d.alerts_by_day);
  return { on, drafts, sent };
}

function homeBand(d: Overview) {
  const { on, drafts, sent } = counts(d);
  const attention = d.nav.attention;
  return (
    <>
      <BandHead title="주의할 일" sub={`${kst(d.as_of)} 기준, 지난 7일`}
        actions={<><a className="btn ghost" href="/console/sources">출처 보기</a><a className="btn" href="/console/approvals">승인함 열기</a></>} />
      <div className="band-tiles">
        <Tile color={attention ? "hold" : "ok"} icon="alert" label="확인할 일" value={attention} unit="건"
          sub={`확인 ${d.sev.hold}, 막힘 ${d.sev.block}${d.sev.info ? `, 알림만 ${d.sev.info}` : ""}`}>
          <Seg sev={d.sev} />
        </Tile>
        <Tile color="info" icon="apps" label="켜 둔 앱" value={on} unit="개"
          sub={d.waiting ? `초안 ${d.waiting}개가 승인을 기다립니다` : drafts ? `초안 ${drafts}개` : "초안 없음"} />
        {d.has_apps ? <GridTile grid={d.grid} />
          : <Tile color="ok" icon="sync" label="수집" value="없음" sub="앱을 만들면 그 앱이 읽는 출처의 수집이 보입니다." />}
        <Tile color="alert" icon="bell" label="나간 알림" value={sent} unit="개">
          <Bars counts={d.alerts_by_day} label={`지난 7일 알림 ${sent}개`} />
        </Tile>
      </div>
    </>
  );
}

function homeBody(d: Overview) {
  const g = d.grid;
  return (
    <>
      <div className="cols">
        <section className="panel" aria-labelledby="attn-h">
          <div className="ph"><h2 id="attn-h">먼저 볼 것</h2>
            {d.items.length > 0 && <p className="counts">{d.kind_counts.map((k) => <span key={k.kind} className={`pill ${k.severity}`}>{k.name} <b>{k.n}</b></span>)}</p>}
          </div>
          {d.items.length ? <Items rows={d.items} /> : (
            <div className="empty">
              <p><span className="dot ok" aria-hidden="true" /><strong>지금 확인할 일이 없습니다.</strong></p>
              {d.quiet.runs !== null ? <p className="muted">지난 7일 수집 {d.quiet.runs}번이 모두 제대로 돌았고, 알림 {d.quiet.sent}개가 나갔습니다.</p>
                : d.has_apps && <p className="muted">지난 7일 알림 {d.quiet.sent}개가 나갔습니다.</p>}
            </div>
          )}
        </section>
        <div className="rail">
          <section className="panel" aria-labelledby="runs-h">
            <div className="ph"><h2 id="runs-h">수집 기록</h2><a href="/console/sources">출처 보기</a></div>
            <div className="pb">
              {!d.has_apps ? <p className="muted">앱을 만들면 그 앱이 읽는 출처의 수집이 보입니다.</p>
                : !g ? <p className="muted">이 서버에서는 수집 기록을 볼 수 없습니다.</p>
                : !g.total ? <p className="muted">지난 7일 수집 기록이 없습니다.</p> : (
                  <>
                    {g.rows.map((r) => <div className="src-row" key={r.id}><span>{r.title}</span><Strip cells={r.cells} label={stripLabel(r.title, r.cells)} /></div>)}
                    <p className="legend"><span><i className="ok" />정상</span><span><i className="fail" />멈춤</span><span><i />빠짐</span><span className="at">마지막 수집 {kst(g.last)}</span></p>
                  </>
                )}
            </div>
          </section>
          <section className="panel" aria-labelledby="tokens-h">
            <div className="ph"><h2 id="tokens-h">오늘 토큰</h2></div>
            <div className="pb">
              {d.tokens.length ? (
                <>
                  {d.tokens.map((t) => <Meter key={t.app_id} label={t.title} used={t.today} cap={t.daily} ratio={t.ratio} warn={d.warn} />)}
                  {d.shared && <Meter label={`함께 쓰는 몫(하루 전체의 ${d.shared_pct}%)`} used={d.shared.today} cap={d.shared.daily} ratio={d.shared.ratio} warn={d.warn} kind="shared" />}
                </>
              ) : <p className="muted">켠 앱이 없어 오늘 쓴 토큰이 없습니다.</p>}
            </div>
          </section>
          <section className="panel" aria-labelledby="ask-h">
            <div className="ph"><h2 id="ask-h">승인함</h2><a href="/console/approvals">열기</a></div>
            <div className="pb">
              {d.deadline ? (
                <div className="ask"><p><LeftChip hours={d.deadline.hours} /><br /><b>{d.deadline.what}</b><br />
                  <span className="muted">{kst(d.deadline.at)}까지 승인하지 않으면 버립니다.</span></p></div>
              ) : <p className="muted">기다리는 결정이 없습니다.</p>}
            </div>
          </section>
        </div>
      </div>
      <div className="sec-head"><h2>내 앱</h2>{d.apps.length > 0 && <a href="/console/apps">모두 보기</a>}</div>
      <AppGrid apps={d.apps} warn={d.warn} />
    </>
  );
}

export function appsBand(d: Overview) {
  const { on, drafts, sent } = counts(d);
  const used = sum(d.tokens.map((t) => t.today));
  const cap = sum(d.tokens.map((t) => t.daily));
  const ratio = cap ? Math.min(used / cap, 1) : 0;
  return (
    <>
      <BandHead title="내 앱" sub="내가 만든 앱마다 켠 판과 지난 7일의 상태입니다." />
      <div className="band-tiles">
        <Tile color="info" icon="apps" label="켜 둔 앱" value={on} unit="개" sub={`만든 앱 ${d.apps.length}개`} />
        <Tile color={d.waiting ? "hold" : "ok"} icon="plus" label="초안" value={drafts} unit="개"
          sub={d.waiting ? `켜기 요청 ${d.waiting}개가 승인을 기다립니다` : "기다리는 켜기 요청이 없습니다"} />
        <Tile color="alert" icon="bell" label="지난 7일 알림" value={sent} unit="개"><Bars counts={d.alerts_by_day} label={`지난 7일 알림 ${sent}개`} /></Tile>
        {d.tokens.length ? (
          <Tile color={ratio >= d.warn ? "hold" : "info"} icon="token" label="오늘 토큰" value={comma(used)} unit={` / ${comma(cap)}`}>
            <Bar ratio={ratio} warn={d.warn} />
          </Tile>
        ) : <Tile color="info" icon="token" label="오늘 토큰" value={0} sub="켠 앱이 없어 쓴 토큰이 없습니다." />}
      </div>
    </>
  );
}

export function ConsoleHome() {
  return <ConsolePage<Overview> where="home" title="주의할 일" path="/api/console"
    ready={(d) => ({ band: homeBand(d), body: homeBody(d) })} />;
}

export function ConsoleApps() {
  return <ConsolePage<Overview> where="apps" title="내 앱" path="/api/console/apps"
    ready={(d) => ({ band: appsBand(d), body: <AppGrid apps={d.apps} warn={d.warn} /> })} />;
}
