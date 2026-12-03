"use client";

// 내가 맡은 사람(/console/manage)과 내 관리자(/console/managers). 초대 만들기·끊기 단추는 콘솔 쓰기 PR에서.
import { kst } from "../../lib/console.ts";
import type { Manage, Managers } from "../../lib/console-types.ts";
import { BandHead, ConsolePage } from "./Shell.tsx";

const day = (iso: string | null) => (iso ? iso.slice(0, 10) : "");

export function ConsoleManage() {
  return <ConsolePage<Manage> where="manage" title="내가 맡은 사람" path="/api/console/manage"
    ready={(d) => ({
      band: <BandHead title="내가 맡은 사람" sub="초대를 받아들인 사람의 정보만, 그 사람이 동의한 만큼 보입니다. 볼 때마다 기록이 남고, 그 사람이 언제든 끊을 수 있습니다." />,
      body: (
        <>
          {d.label ? <p className="muted">구독자에게는 운영자가 확인한 이름 「{d.label}」으로 보입니다.</p>
            : <p className="muted">관리자가 되려면 운영자의 확인이 필요합니다(기관 이름을 확인한 뒤 관리자로 둡니다).</p>}
          {!d.rows.length && <p className="muted">아직 맡은 사람이 없습니다.</p>}
          {d.rows.map((r) => (
            <article className="panel" key={r.person}><div className="pb">
              <p><strong>{r.person}</strong> <span className="muted">{day(r.since)}부터</span></p>
              <p>{r.counts.map((c) => `${c.name} ${c.n}`).join(" · ")}</p>
            </div></article>
          ))}
        </>
      ),
    })} />;
}

export function ConsoleManagers() {
  return <ConsolePage<Managers> where="managers" title="내 관리자" path="/api/console/managers"
    ready={(d) => ({
      band: <BandHead title="내 관리자" sub="내 정보를 맡긴 곳입니다. 끊으면 바로 볼 수 없게 됩니다." />,
      body: (
        <>
          {!d.links.length && <p className="muted">내 정보를 맡긴 곳이 없습니다.</p>}
          {d.links.map((l) => (
            <article className="panel" key={`${l.app_id}/${l.manager_id}`}><div className="pb">
              <p><strong>{l.label}</strong> <span className="muted">{day(l.since)}부터</span></p>
              <p className="muted" title={kst(l.since)}>{l.app_id}</p>
            </div></article>
          ))}
        </>
      ),
    })} />;
}
