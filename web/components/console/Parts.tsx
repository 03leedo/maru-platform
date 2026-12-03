// 콘솔 그림 부품(옛 templates/console/_ui.html, _items.html와 같은 모양).
import type { ReactNode } from "react";
import { barHeights, comma, consoleHref, initial, pct } from "../../lib/console.ts";
import type { Card, Grid, Item } from "../../lib/console-types.ts";
import { Icon } from "../Icon.tsx";

export function Tile({ color, icon, label, value, unit, sub, children }: {
  color: string; icon: string; label: string; value: ReactNode; unit?: string; sub?: string; children?: ReactNode;
}) {
  return (
    <div className={`tile ${color}`}>
      <p className="lab"><span className="chip"><Icon name={icon} /></span>{label}</p>
      <p className="val">{value}{unit && <small>{unit}</small>}</p>
      {children}
      {sub && <p className="sub">{sub}</p>}
    </div>
  );
}

export function Strip({ cells, label }: { cells: string[]; label: string }) {
  return (
    <span className="strip" role="img" aria-label={label}>
      {cells.map((c, i) => <i key={i} className={`cell ${c}`} />)}
    </span>
  );
}

export function stripLabel(title: string, cells: string[]): string {
  return `${title} 수집 ${cells.length}번 중 ${cells.filter((c) => c === "ok").length}번 성공`;
}

export function Bars({ counts, label }: { counts: number[]; label: string }) {
  return (
    <span className="bars" role="img" aria-label={label}>
      {barHeights(counts).map((h, i) => <i key={i} style={{ height: `${h}%` }} />)}
    </span>
  );
}

export function Seg({ sev }: { sev: { hold: number; block: number; info: number } }) {
  if (!sev.hold && !sev.block && !sev.info) return <span className="seg" aria-hidden="true"><b className="ok" style={{ flex: 1 }} /></span>;
  return (
    <span className="seg" aria-hidden="true">
      {sev.hold > 0 && <b className="hold" style={{ flex: sev.hold }} />}
      {sev.block > 0 && <b className="block" style={{ flex: sev.block }} />}
      {sev.info > 0 && <b className="info" style={{ flex: sev.info }} />}
    </span>
  );
}

export function Bar({ ratio, warn, kind = "" }: { ratio: number; warn: number; kind?: string }) {
  return <div className={`bar${ratio >= warn ? " hot" : kind ? ` ${kind}` : ""}`} aria-hidden="true"><i style={{ width: pct(ratio) }} /></div>;
}

export function Meter({ label, used, cap, ratio, warn, kind }: {
  label: string; used: number; cap: number; ratio: number; warn: number; kind?: string;
}) {
  return (
    <div className="meter-row">
      <p><span>{label}</span><span className={ratio >= warn ? "warn-num" : undefined}>{comma(used)} / {comma(cap)}</span></p>
      <Bar ratio={ratio} warn={warn} kind={kind} />
    </div>
  );
}

export function LeftChip({ hours }: { hours: number }) {
  return <span className="left-chip"><Icon name="clock" />{hours ? `${hours}시간 남음` : "곧 마감"}</span>;
}

export function Avatar({ id, title, badge }: { id: string; title: string; badge: string }) {
  return <span className="ava" style={{ background: badge }} aria-hidden="true" data-app={id}>{initial(title)}</span>;
}

export function GridTile({ grid, label = "수집", empty = "이 서버에서는 수집 기록을 볼 수 없습니다." }:
  { grid: Grid | null; label?: string; empty?: string }) {
  if (!grid) return <Tile color="ok" icon="sync" label={label} value="없음" sub={empty} />;
  return (
    <Tile color={grid.failed ? "block" : "ok"} icon="sync" label={label} value={grid.ok} unit={` / ${grid.total}번 정상`}>
      {grid.total ? <Strip cells={grid.overall} label={`지난 7일 수집 ${grid.total}번 중 ${grid.ok}번 정상`} />
        : <p className="sub">지난 7일 수집 기록이 없습니다.</p>}
    </Tile>
  );
}

export function Items({ rows, here = false }: { rows: Item[]; here?: boolean }) {
  return (
    <ul className="items">
      {rows.map((i, n) => {
        const href = here && i.href.startsWith("apps/") ? null : consoleHref(i.href);
        return (
          <li className={`item ${i.severity}`} key={`${i.kind}-${n}`}>
            <span className="what">
              <span className={`kind ${i.severity}`}>{i.name}</span>
              <span className="text">{i.text}</span>
              {i.before !== null && (
                <small className="delta"><span className="sr">바뀌기 전 </span><s className="before">{i.before}</s>
                  <span className="arrow" aria-hidden="true">→</span><span className="sr">, 바뀐 뒤 </span>
                  <strong className="after">{i.after}</strong></small>
              )}
              {i.detail && <small>{i.detail}</small>}
            </span>
            <span className="go">{href && <a href={href}>{i.go}</a>}</span>
          </li>
        );
      })}
    </ul>
  );
}

export function AppCard({ v, warn }: { v: Card; warn: number }) {
  const sent = v.days.reduce((a, b) => a + b, 0);
  return (
    <article className="panel app-card">
      <header>
        <Avatar id={v.id} title={v.title} badge={v.badge} />
        <div className="who"><h3><a href={`/console/app?app=${encodeURIComponent(v.id)}`}>{v.title}</a></h3><span className="id">{v.id}</span></div>
        {!v.status ? <span className="pill neutral">초안</span>
          : v.mine ? <span className="pill hold">확인 {v.mine}</span> : <span className="pill ok">정상</span>}
      </header>
      <p className="muted">{v.current ? `판 ${v.current} 켜 있음` : "아직 켜지 않음"}, 판 {v.versions}개{v.drafts ? `, 초안 ${v.drafts}` : ""}</p>
      {v.status ? (
        <>
          <div className="facts">
            <span><b>{v.status.sent}개</b>지난 7일 알림</span>
            {v.status.runs !== null && <span><b>{v.status.runs}번</b>지난 7일 수집</span>}
            {v.status.held > 0 && <span><b className="warn-num">{v.status.held}개</b>붙잡힌 알림</span>}
          </div>
          <Bars counts={v.days} label={`지난 7일 알림 ${sent}개`} />
          {v.budget && <Meter label="오늘 토큰" used={v.budget.today} cap={v.budget.daily} ratio={v.budget.ratio} warn={warn} />}
        </>
      ) : <p className="muted">켜면 수집, 알림, 예산 상태가 여기에 보입니다.</p>}
    </article>
  );
}

export function NewAppCard() {
  return (
    <article className="panel app-card new">
      <span className="ava plus" aria-hidden="true"><Icon name="plus" /></span>
      <h3>새 앱 만들기</h3>
      <p className="muted">쓰는 AI 에이전트에게 말하면 설정을 만들고, 켜기는 승인함에서 내가 확인합니다.</p>
    </article>
  );
}

export function NoApps() {
  return (
    <div className="empty">
      <p>아직 만든 앱이 없습니다. 쓰는 AI 에이전트에게 앱을 만들어 달라고 하면 여기에 보입니다.</p>
      <p className="muted">에이전트는 MCP로 이 링크에 연결하고, 앱 켜기는 승인함에서 내가 확인합니다.</p>
    </div>
  );
}

export function AppGrid({ apps, warn }: { apps: Card[]; warn: number }) {
  if (!apps.length) return <NoApps />;
  return <div className="app-grid">{apps.map((v) => <AppCard key={v.id} v={v} warn={warn} />)}<NewAppCard /></div>;
}
