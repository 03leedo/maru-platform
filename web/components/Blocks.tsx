"use client";

// 대시보드 블록 7종. 백엔드가 준 값은 모두 글로만 그린다(HTML로 넣지 않는다).
import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { safeUrl } from "../lib/hash.ts";
import type { Block, Hit } from "../lib/types.ts";
import { Icon } from "./Icon.tsx";

const METRIC_LOOK: Record<string, [string, string]> = {
  "7일 안에 바뀐 항목": ["var(--primary)", "match"],
  "7일 동안 보낸 알림": ["var(--violet)", "bell"],
  "지켜보는 사람": ["var(--ok-fill)", "eye"],
  "열린 항목": ["var(--hold-fill)", "apps"],
};

export type SearchFn = (q: string) => Promise<Hit[]>;

function Title({ text, href }: { text: string; href: string | null }) {
  const url = safeUrl(href);
  return url ? <a href={url} target="_blank" rel="noreferrer noopener">{text}</a> : <>{text}</>;
}

function Panel({ title, children, extra }: { title: string; children: ReactNode; extra?: ReactNode }) {
  return (
    <section className="panel">
      <div className="ph"><h2>{title}</h2>{extra}</div>
      {children}
    </section>
  );
}

function Empty({ text }: { text: string }) {
  return <div className="pb"><p className="muted">{text}</p></div>;
}

function when(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric",
    hour: "2-digit", minute: "2-digit" });
}

function Search({ run }: { run: SearchFn | null }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [error, setError] = useState("");
  const asked = useRef(0);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!run || !q.trim()) return;
    const mine = ++asked.current; // 연달아 찾으면 마지막 낱말의 응답만 쓴다
    setError("");
    setHits(null);
    try {
      const got = await run(q.trim());
      if (mine === asked.current) setHits(got);
    } catch {
      if (mine === asked.current) setError("검색하지 못했습니다. 잠시 뒤에 다시 해 보세요.");
    }
  };
  return (
    <div className="pb">
      <form className="search-form" onSubmit={submit} role="search">
        <label className="sr" htmlFor="dash-q">찾을 낱말</label>
        <input id="dash-q" type="text" value={q} onChange={(e) => setQ(e.target.value)}
          placeholder={run ? "예: 접수 마감" : "데모에서는 검색할 수 없습니다"} disabled={!run} />
        <button type="submit" disabled={!run}>찾기</button>
      </form>
      {error && <p className="muted">{error}</p>}
      {hits && hits.length === 0 && <p className="muted">맞는 조각이 없습니다. 다른 낱말로 찾아 보세요.</p>}
      {hits && hits.length > 0 && (
        <ul className="hits">
          {hits.map((h, i) => (
            <li key={`${h.item_id}-${i}`}>
              <b><Title text={h.title} href={h.url} /></b> <span className="muted">{h.where}</span>
              <p>{h.text}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function BlockView({ block, search }: { block: Block; search: SearchFn | null }) {
  switch (block.type) {
    case "metric": {
      const [color, icon] = METRIC_LOOK[block.data.label] ?? ["var(--primary)", "apps"];
      return (
        <section className="panel metric">
          <span className="chip" style={{ background: color }}><Icon name={icon} /></span>
          <div><p className="lab">{block.title}</p><p className="val">{block.data.value.toLocaleString("ko-KR")}</p></div>
        </section>
      );
    }
    case "deadlines": {
      const rows = block.data.rows;
      return (
        <Panel title={block.title} extra={<span className="muted">{block.data.label} 기준</span>}>
          {rows.length === 0 ? <Empty text="기간 안에 다가오는 마감이 없습니다." /> : (
            <ul className="dl">
              {rows.map((r) => (
                <li key={r.item_id}>
                  <span className={`dday${r.days_left <= 3 ? " soon" : r.days_left <= 7 ? " near" : ""}`}>
                    {r.days_left === 0 ? "오늘" : `D-${r.days_left}`}
                  </span>
                  <span className="t"><Title text={r.title} href={r.url} /></span>
                  <span className="when">{r.value}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      );
    }
    case "changes": {
      const rows = block.data.rows;
      return (
        <Panel title={block.title}>
          {rows.length === 0 ? <Empty text="기간 안에 바뀐 항목이 없습니다." /> : (
            <ul className="chg">
              {rows.map((r, i) => (
                <li key={`${r.item_id}-${i}`}>
                  <p className="t"><span><Title text={r.title} href={r.url} /></span>
                    <small>{when(r.at)} · 문단 {r.paragraphs}개 바뀜</small></p>
                  {r.fields.map((f) => (
                    <p className="f" key={f.name}>
                      <span>{f.label}</span>
                      {f.before && <s className="before">{f.before}</s>}
                      {f.before && <span className="arrow" aria-hidden="true">→</span>}
                      <strong className="after">{f.after || "(비어 있음)"}</strong>
                    </p>
                  ))}
                </li>
              ))}
            </ul>
          )}
        </Panel>
      );
    }
    case "items": {
      const { columns, rows } = block.data;
      return (
        <Panel title={block.title}>
          {rows.length === 0 ? <Empty text="열린 항목이 없습니다." /> : (
            <div className="table-wrap">
              <table>
                <thead><tr><th scope="col">항목</th>{columns.map((c) => <th scope="col" key={c.name}>{c.label}</th>)}</tr></thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.item_id}>
                      <td><Title text={r.title} href={r.url} /></td>
                      {r.values.map((v, i) => <td key={columns[i]?.name ?? i}>{v || "—"}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      );
    }
    case "alerts_trend": {
      const { days, labels } = block.data;
      const top = Math.max(0, ...days);
      const total = days.reduce((a, b) => a + b, 0);
      return (
        <Panel title={block.title} extra={<span className="muted">7일 합계 {total}건</span>}>
          <div className="trend">
            <span className="bars" role="img" aria-label={`하루 알림 수: ${days.join(", ")}`}>
              {days.map((n, i) => <i key={i} style={{ height: `${top ? Math.round((n / top) * 100) : 0}%` }} />)}
            </span>
            <p className="days">{labels.map((l, i) => <span key={l}><b>{days[i]}</b>{l}</span>)}</p>
          </div>
        </Panel>
      );
    }
    case "sources": {
      const d = block.data;
      if (!d.available) return <Panel title={block.title}><Empty text="수집 기록을 아직 볼 수 없습니다." /></Panel>;
      return (
        <Panel title={block.title} extra={<span className="muted">최근 7일 {d.ok}/{d.total} 성공</span>}>
          <div className="pb">
            {d.rows.map((r) => (
              <div className="src-row" key={r.id}>
                <span>{r.name}</span>
                <span className="strip" role="img" aria-label={`${r.name}: ${r.cells.filter((c) => c === "ok").length}번 성공`}>
                  {r.cells.map((c, i) => <i key={i} className={`cell ${c}`} />)}
                </span>
              </div>
            ))}
            <p className="legend"><span><i className="ok" />성공</span><span><i className="fail" />오류</span>
              {d.last && <span className="at">마지막 {when(d.last)}</span>}</p>
          </div>
        </Panel>
      );
    }
    case "search":
      return <Panel title={block.title}><Search run={search} /></Panel>;
  }
}
