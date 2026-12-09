"use client";

// 앱 상세의 러너 띠: 기관 안에서 도는 러너마다 마지막 보고(문서·조각 수, 최근 판 바뀜).
// 러너 토큰은 만든 그 자리에서 한 번만 보인다. 본문·파일 이름은 마루로 오지 않는다(수와 해시만).
import { useCallback, useContext, useEffect, useState } from "react";
import { comma, kst, runnerSetup, runnerState } from "../../lib/console.ts";
import { API, apiGet, stored } from "../../lib/session.ts";
import { Act, useSend } from "./Act.tsx";
import { ConsoleFixture } from "./Shell.tsx";

type Change = { doc: string; version: number; added: number; removed: number; modified: number; at: string };
type Report = { runner_version: string; documents: number; segments: number; failed: number;
  scanned_at: string | null; changes: Change[] };
type Runner = { id: string; label: string; created_at: string | null; revoked_at: string | null;
  last_seen_at: string | null; report: Report | null };
type Listed = { owner: boolean; runners: Runner[] };

const TONE = { ok: "ok", stale: "hold", off: "block", wait: "info" } as const;

function Made({ token }: { token: string }) {
  const setup = runnerSetup(API || location.origin, token);
  return (
    <div className="runner-made" role="status">
      <p><strong>러너 토큰을 만들었습니다.</strong> 이 화면을 벗어나면 다시 볼 수 없습니다. 러너를 띄울 PC의 <code>.env</code>에 아래 두 줄을 넣습니다.</p>
      <pre><code>{setup}</code></pre>
      <p className="muted">그다음 <code>uv run python scripts/runner.py watch &lt;폴더&gt;</code>. 토큰을 잃으면 새로 만들고 옛 것은 끊습니다.</p>
    </div>
  );
}

function Issue({ app, made }: { app: string; made: (token: string) => void }) {
  const [label, setLabel] = useState("");
  const { busy, note, send } = useSend();
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const out = await send(`/api/console/apps/${encodeURIComponent(app)}/runners`, { label });
    if (out.ok) { setLabel(""); made(String(out.body.token)); }
  };
  return (
    <form className="runner-issue" onSubmit={submit}>
      <label>이름표 <input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={50}
        placeholder="예: 1층 상담실 PC" required /></label>
      <button type="submit" disabled={busy}>{busy ? "만드는 중" : "러너 토큰 만들기"}</button>
      {note && <span className="warn" role="alert"> {note}</span>}
    </form>
  );
}

function Row({ r, app, owner, reload }: { r: Runner; app: string; owner: boolean; reload: () => void }) {
  const st = runnerState(r, new Date());
  const rep = r.report;
  const last = rep?.changes[0];
  return (
    <tr className={r.revoked_at ? "gone" : undefined}>
      <td><strong>{r.label}</strong><span className="id">{kst(r.created_at)} 만듦</span></td>
      <td><span className={`pill ${TONE[st.tone]}`}>{st.text}</span>{r.last_seen_at && <span className="id">{kst(r.last_seen_at)}</span>}</td>
      <td>{rep ? <>문서 {comma(rep.documents)}개, 조각 {comma(rep.segments)}개{rep.failed > 0 && <span className="warn-num">, 못 읽은 파일 {rep.failed}</span>}</> : "—"}</td>
      <td>{last ? <>판 {last.version}: 더함 {last.added}, 고침 {last.modified}, 뺌 {last.removed}<span className="id">{kst(last.at)}</span></> : "—"}</td>
      <td>{owner && !r.revoked_at && (
        <Act path={`/api/console/apps/${encodeURIComponent(app)}/runners/${encodeURIComponent(r.id)}/revoke`}
          label="끊기" ghost ask={`"${r.label}" 러너를 끊습니다. 이 토큰으로는 다시 보고할 수 없습니다.`} done={reload} />
      )}</td>
    </tr>
  );
}

export function Runners({ app }: { app: string }) {
  const [got, setGot] = useState<Listed | { error: string } | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const fixture = useContext(ConsoleFixture);
  const load = useCallback(() => {
    const fixed = fixture?.[`/api/console/apps/${app}/runners`] as Listed | undefined;
    if (fixed) { setGot(fixed); return; }
    const t = stored();
    if (!t) { setGot({ error: "내 링크가 이 탭에 없어 러너를 볼 수 없습니다. 콘솔에서 다시 붙여 넣습니다." }); return; }
    apiGet(`/api/console/apps/${encodeURIComponent(app)}/runners`, t)
      .then(async (r) => setGot(r.ok ? ((await r.json()) as Listed) : { error: `러너 목록을 불러오지 못했습니다(${r.status}).` }))
      .catch(() => setGot({ error: "러너 목록을 불러오지 못했습니다(연결)." }));
  }, [app, fixture]);
  useEffect(load, [load]);
  if (got === null) return <p className="muted">러너를 불러오는 중입니다.</p>;
  if ("error" in got) return <p className="warn" role="alert">{got.error}</p>;
  return (
    <>
      <p className="muted">러너는 기관 안 PC에서 공유 폴더를 지켜보고, 문서를 거기서 읽고 찾습니다. 마루에는 문서 수와 판 바뀜 수만 옵니다(파일 이름·본문은 오지 않습니다).</p>
      {token && <Made token={token} />}
      {got.runners.length > 0 ? (
        <div className="table-wrap"><table className="runners">
          <thead><tr><th>러너</th><th>상태</th><th>지금 색인</th><th>최근 판 바뀜</th><th /></tr></thead>
          <tbody>{got.runners.map((r) => <Row key={r.id} r={r} app={app} owner={got.owner} reload={load} />)}</tbody>
        </table></div>
      ) : <p className="empty-runners">아직 러너가 없습니다.{got.owner ? " 이름표를 붙여 토큰을 만들면 기관 PC에서 러너를 띄울 수 있습니다." : " 앱 주인이 만들 수 있습니다."}</p>}
      {got.owner && <Issue app={app} made={(t) => { setToken(t); load(); }} />}
    </>
  );
}
