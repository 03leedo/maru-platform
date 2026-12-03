"use client";

// 누구나 보는 사업 하나(/programs?id=)와 개인정보 처리 안내(/privacy).
import { useEffect, useState } from "react";
import { kst } from "../../lib/console.ts";
import { safeUrl } from "../../lib/hash.ts";
import { Page, publicGet, States, type Load, type Site } from "./Frame.tsx";
import { Pairs } from "./Mine.tsx";

type Pair = { kind: string; before: string | null; after: string | null; where: string };
type Program = {
  id: string; title: string; org: string | null; versions: number; postings: string[];
  fields: { name: string; label: string; value: unknown; verified: boolean }[];
  corrections: { from_no: number | null; to_no: number; seen_at: string | null; total: number; added: number;
    removed: number; modified: number; unknown: number; hidden: number; pairs: Pair[] }[];
};

const show = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v));

export function ProgramPage() {
  const [state, setState] = useState<Load<Program>>({ kind: "loading" });
  const load = () => {
    const id = new URLSearchParams(location.search).get("id");
    if (!id) return setState({ kind: "error", note: "주소에 사업이 없습니다." });
    void publicGet<Program>(`/api/programs/${encodeURIComponent(id)}`).then(setState);
  };
  useEffect(load, []);
  const d = state.kind === "ready" ? state.data : null;
  const links = d ? d.postings.map(safeUrl).filter((u): u is string => !!u) : [];
  return (
    <Page title={d?.title ?? "사업"} lede={d ? `${d.org ? `${d.org}, ` : ""}버전 ${d.versions}개, 정정 ${d.corrections.length}번` : undefined}>
      <States state={state} reload={load} />
      {d && (
        <>
          <p className="note">참고용 정보입니다. 신청 전 최종 확인은 반드시 공고 원문에서 합니다.{" "}
            {links.map((u, i) => <a key={i} href={u} rel="noopener noreferrer" target="_blank">원문{links.length > 1 ? ` ${i + 1}` : ""} </a>)}</p>
          {d.fields.length > 0 && (
            <section className="panel"><div className="ph"><h2>지금 값</h2></div>
              <div className="table-wrap"><table className="facts"><tbody>
                {d.fields.map((f) => <tr key={f.name}><th>{f.label}</th><td>{show(f.value)}{!f.verified && <span className="muted"> (확인 필요)</span>}</td></tr>)}
              </tbody></table></div>
            </section>
          )}
          <h2>변경 이력</h2>
          {d.corrections.length ? (
            <ul className="app-list">{d.corrections.map((c) => (
              <li key={c.to_no}>
                <p><strong>v{c.from_no} → v{c.to_no}</strong> <span className="muted">{kst(c.seen_at)} 수집, 조각 {c.total}개 가운데 수정 {c.modified}, 추가 {c.added}, 삭제 {c.removed}{c.unknown ? `, 읽지 못한 첨부 ${c.unknown}` : ""}</span></p>
                <Pairs pairs={c.pairs} />
                {c.hidden > 0 && <p className="muted">조각 {c.hidden}개가 더 바뀌었습니다.</p>}
              </li>
            ))}</ul>
          ) : <p className="empty">처음 게시된 뒤로 정정이 없었습니다.</p>}
        </>
      )}
    </Page>
  );
}

export function Privacy() {
  const [site, setSite] = useState<Site | null>(null);
  useEffect(() => { void publicGet<Site>("/api/site").then((s) => s.kind === "ready" && setSite(s.data)); }, []);
  const items = site?.consent.items ?? "창업일, 대표자 생년월일, 사업장 소재지, 사업자 형태, 매출, 근로자 수, 예비·여성·재창업 여부";
  const until = site?.consent.keep_until ?? "베타 종료일";
  return (
    <Page title="개인정보 처리 안내" lede={`비공개 베타용 안내입니다${site ? `(문구 판 ${site.consent.version})` : ""}.`}>
      <section className="panel g-prose"><div className="pb">
        <h2>무엇을 받나요</h2>
        <p>{items}. 모두 골라 넣는 칸이고, 이름·전화번호·이메일은 받지 않습니다. 가입 대신 추측할 수 없는 개인 링크를 만들고, 그 링크로만 내 정보에 들어옵니다.</p>
        <h2>어디에 쓰나요</h2>
        <p>지원사업 공고의 자격 조건과 비교해 해당 여부를 보이고, 정정공고로 결과가 바뀌면 알림함에 알립니다. 선택 동의를 한 경우에만, 개인을 알아볼 수 없는 통계(예: 판정이 맞았던 비율)를 서비스 개선과 연구에 씁니다.</p>
        <p>에이전트 도우미(선택)에 동의한 경우에만, 내 링크로 연결한 AI 에이전트가 위 정보를 읽습니다. 에이전트에게 간 값은 그 에이전트가 쓰는 AI 서비스로 보내집니다. 읽을 때마다 기록이 남고, 동의를 끄면 바로 읽지 못합니다. 에이전트가 메일처럼 밖으로 나가는 일을 하려 하면 승인함에서 내 승인을 받아야 합니다.</p>
        <h2>밖으로 보내나요</h2>
        <p>기본으로는 보내지 않습니다. 공고문을 읽을 때 AI를 쓰지만, 넣은 조건은 AI에 보내지 않고 서버 안의 코드로만 판정합니다. 다른 곳에 제공하거나 맡기지 않습니다.</p>
        <p>예외: 에이전트 도우미(선택)를 켠 경우, 내 링크로 연결한 AI 에이전트가 읽은 값은 그 에이전트가 쓰는 AI 서비스로 보내집니다.</p>
        <p>관리 초대를 받아들인 경우, 그 기관(관리자)이 지금 넣어 둔 정보를 보고 고칠 수 있습니다. 볼 때마다 기록이 남고, &quot;내 관리자&quot;에서 끊으면 바로 볼 수 없습니다. 내 정보를 지우면 연결도 모두 끊깁니다.</p>
        <h2>언제 지우나요</h2>
        <p>직접 지우면 바로 지웁니다(구독, 판정 기록, 알림 포함). 지우지 않아도 베타가 끝나면({until}) 모두 지웁니다. 서버 백업에는 최대 14일 더 남았다가 지워집니다.</p>
        <h2>동의하지 않으면</h2>
        <p>필수 동의를 하지 않으면 개인 링크를 만들 수 없습니다. 선택 동의는 하지 않아도 똑같이 쓸 수 있고, 조건 고치기 화면에서 언제든 바꿉니다.</p>
        <h2>문의</h2>
        <p>{site?.contact ?? "베타 안내를 받은 연락처로 문의합니다."}</p>
      </div></section>
      <p><a href="/grants">조건 넣기로</a></p>
    </Page>
  );
}
