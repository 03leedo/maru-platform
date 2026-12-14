"use client";

// 에이전트 앱의 LLM 문(/console/llm, ?app=<앱>, &run=<실행>). 요약·진단·실행·흐름·설정을 한 장에.
// 키 원문은 만든 그 자리에서 한 번만 보이고, 비밀값 값과 이름 명단의 이름은 어떤 화면에도 다시 나오지 않는다.
import { useContext, useEffect, useState, type FormEvent } from "react";
import { comma, kst } from "../../lib/console.ts";
import type { EvalDetail, LlmAppList, LlmCall, LlmFlow, LlmRun, LlmRunDetail, LlmView } from "../../lib/console-types.ts";
import { baseUrlLines, flowSteps, ms, outcomeLabel, rate, severityLabel, won } from "../../lib/llm.ts";
import { API } from "../../lib/session.ts";
import { Act, useSend } from "./Act.tsx";
import { Bar, Tile } from "./Parts.tsx";
import { AddToSuite, EvalsPanel, evalView } from "./Quality.tsx";
import { BandHead, ConsoleFixture, ConsolePage, Shell } from "./Shell.tsx";

type Q = { app: string | null; run: string | null; eval?: string | null };
const RECORD = { meta: "숫자와 분류만", masked: "가린 본문까지", full: "본문 그대로" } as const;
const enc = encodeURIComponent;

function pill(outcome: string) {
  const tone = outcome === "ok" ? "ok" : outcome.startsWith("blocked") ? "hold" : outcome === "client_closed" ? "info" : "block";
  return <span className={`pill ${tone}`}>{outcomeLabel(outcome)}</span>;
}

function Flow({ pattern }: { pattern: string }) {
  return (
    <span className="flow-steps">
      {flowSteps(pattern).map((s, i) => (
        <span key={i} className={s.outcome ? "bad" : undefined}>{s.step}{s.times > 1 && <b>×{s.times}</b>}{s.outcome && <em>{outcomeLabel(s.outcome)}</em>}</span>
      ))}
    </span>
  );
}

// ---- 앱 고르기 ----
function list(d: LlmAppList) {
  const calls = d.apps.reduce((a, x) => a + x.today.calls, 0);
  return {
    band: (
      <>
        <BandHead title="에이전트 앱" sub="OpenAI 호환 주소 하나로 LLM을 부르는 앱입니다. 호출마다 기록·금액·가리기·예산이 붙습니다." />
        <div className="band-tiles two">
          <Tile color="info" icon="engine" label="내 에이전트 앱" value={d.apps.length} unit="개" />
          <Tile color="ok" icon="token" label="오늘 호출" value={comma(calls)} unit="번" />
        </div>
      </>
    ),
    body: d.apps.length ? (
      <div className="table-wrap"><table>
        <thead><tr><th>앱</th><th>판</th><th>오늘 호출</th><th>오늘 금액</th><th>내 자리</th></tr></thead>
        <tbody>{d.apps.map((a) => (
          <tr key={a.id}><td><a href={`/console/llm?app=${enc(a.id)}`}><strong>{a.title}</strong></a><span className="id">{a.id}</span></td>
            <td>판 {a.version}</td><td>{comma(a.today.calls)}번</td><td>{won(a.today.cost_krw)}</td><td>{a.owner ? "주인" : "멤버"}</td></tr>
        ))}</tbody>
      </table></div>
    ) : (
      <div className="empty">
        <p><strong>아직 에이전트 앱이 없습니다.</strong></p>
        <p className="muted">에이전트에게 <code>kind: "agent"</code> 앱을 저장해 달라고 하거나(MCP <code>save_app</code>), <code>POST /api/console/agent-apps</code>로 만듭니다. 만든 뒤 여기서 앱 키를 받습니다.</p>
      </div>
    ),
  };
}

// ---- 설정 조각 ----
function Made({ token }: { token: string }) {
  return (
    <div className="runner-made" role="status">
      <p><strong>앱 키를 만들었습니다.</strong> 이 화면을 벗어나면 다시 볼 수 없습니다. 서버의 환경 변수에 두 줄을 넣고 OpenAI 호환 클라이언트의 <code>base_url</code>·<code>api_key</code>로 넘깁니다. 모델은 <code>maru:default</code>입니다(예시는 <code>docs/llm-door.md</code>).</p>
      <pre><code>{baseUrlLines(API || location.origin, token)}</code></pre>
    </div>
  );
}

function IssueKey({ app, made }: { app: string; made: (t: string) => void }) {
  const [label, setLabel] = useState("");
  const [kind, setKind] = useState("secret");
  const { busy, note, send } = useSend();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const out = await send(`/api/console/apps/${enc(app)}/llm/keys`, { label, kind });
    if (out.ok) { setLabel(""); made(String(out.body.token)); }
  };
  return (
    <form className="runner-issue" onSubmit={submit}>
      <label>이름표 <input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={50} placeholder="예: 운영 서버" required /></label>
      <label>종류 <select value={kind} onChange={(e) => setKind(e.target.value)}><option value="secret">비밀 키(서버용)</option><option value="publishable">공개 키</option></select></label>
      <button type="submit" disabled={busy}>{busy ? "만드는 중" : "앱 키 만들기"}</button>
      {note && <span className="warn" role="alert"> {note}</span>}
    </form>
  );
}

function PutSecret({ app, done }: { app: string; done: () => void }) {
  const { busy, note, send } = useSend();
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const out = await send(`/api/console/apps/${enc(app)}/llm/secrets/${enc(String(f.get("name")))}`, { value: String(f.get("value")) });
    if (out.ok) { e.currentTarget?.reset(); done(); }
  };
  return (
    <form className="runner-issue" onSubmit={submit}>
      <label>이름 <input name="name" pattern="[a-z0-9][a-z0-9\-]{0,62}" placeholder="예: elice-luna" required /></label>
      <label>값 <input name="value" type="password" autoComplete="off" required /></label>
      <button type="submit" disabled={busy}>{busy ? "넣는 중" : "넣기"}</button>
      {note && <span className="warn" role="alert"> {note}</span>}
    </form>
  );
}

function PutNames({ app, done }: { app: string; done: () => void }) {
  const { busy, note, send } = useSend();
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const lines = String(new FormData(e.currentTarget).get("names")).split("\n").map((l) => l.trim()).filter(Boolean);
    const people = lines.map((l) => { const [full, ...aliases] = l.split(",").map((x) => x.trim()).filter(Boolean); return { full, aliases }; });
    const out = await send(`/api/console/apps/${enc(app)}/llm/names`, { people });
    if (out.ok) { e.currentTarget?.reset(); done(); }
  };
  return (
    <form className="names-form" onSubmit={submit}>
      <label className="sr" htmlFor="names">이름 명단</label>
      <textarea id="names" name="names" rows={4} placeholder={"한 줄에 한 사람: 성명, 부르는 이름\n(가상) 한가람, 가람이"} />
      <button type="submit" disabled={busy}>{busy ? "바꾸는 중" : "명단 통째로 바꾸기"}</button>
      {note && <span className="warn" role="alert"> {note}</span>}
    </form>
  );
}

// 원문 키는 화면 전체가 쥔다: 만든 뒤 다시 불러오면 이 칸이 새로 그려져도 한 번은 보여야 한다.
function Settings({ d, reload, token, setToken }: { d: LlmView; reload: () => void; token: string | null; setToken: (t: string) => void }) {
  const base = `/api/console/apps/${enc(d.app_id)}/llm`;
  const live = d.keys.filter((k) => !k.revoked_at);
  return (
    <div className="cols">
      <div>
        <section className="panel">
          <div className="ph"><h3>앱 키</h3><span className="muted">살아 있는 키 {live.length}개</span></div>
          <div className="pb">
            {token && <Made token={token} />}
            {d.keys.length > 0 ? (
              <div className="table-wrap"><table>
                <thead><tr><th>이름표</th><th>앞자리</th><th>마지막 쓴 날</th><th /></tr></thead>
                <tbody>{d.keys.map((k) => (
                  <tr key={k.id} className={k.revoked_at ? "gone" : undefined}>
                    <td><strong>{k.label}</strong><span className="id">{k.kind === "secret" ? "비밀 키" : "공개 키"}, {kst(k.created_at)} 만듦</span></td>
                    <td><code>{k.prefix}…</code></td><td>{k.revoked_at ? "끊음" : kst(k.last_used_at) || "아직 안 씀"}</td>
                    <td>{d.owner && !k.revoked_at && <Act path={`${base}/keys/${enc(k.id)}/revoke`} label="끊기" ghost
                      ask={`"${k.label}" 키를 끊습니다. 이 키로 부르던 서버는 곧바로 401을 받습니다.`} done={reload} />}</td>
                  </tr>))}</tbody>
              </table></div>
            ) : <p className="muted">아직 키가 없습니다.{d.owner ? " 이름표를 붙여 만듭니다." : " 앱 주인이 만듭니다."}</p>}
            {d.owner && <IssueKey app={d.app_id} made={(t) => { setToken(t); reload(); }} />}
          </div>
        </section>
        <section className="panel">
          <div className="ph"><h3>모델과 업스트림</h3><span className="muted">별칭 앞이 먼저, 뒤는 대체</span></div>
          <div className="table-wrap"><table>
            <thead><tr><th>부르는 이름</th><th>가는 곳</th></tr></thead>
            <tbody>
              {Object.entries(d.models).map(([alias, use]) => <tr key={alias}><td><code>{alias}</code></td><td>{use.join(" → ")}</td></tr>)}
              {Object.entries(d.upstreams).flatMap(([up, u]) => Object.entries(u.models).map(([m, spec]) => (
                <tr key={`${up}/${m}`}><td><code>{up}/{m}</code></td>
                  <td>{u.base_url}{spec.key && <> · 비밀값 <code>{spec.key}</code> {spec.has_secret ? <span className="pill ok">있음</span> : <span className="pill block">없음</span>}</>}
                    {spec.price_krw_per_m ? <span className="id">100만 토큰당 입력 {spec.price_krw_per_m.input}원, 출력 {spec.price_krw_per_m.output}원</span> : <span className="id">단가 없음(토큰만 셈)</span>}</td></tr>
              )))}
            </tbody>
          </table></div>
        </section>
      </div>
      <div>
        <section className="panel">
          <div className="ph"><h3>기록과 예산</h3></div>
          <div className="table-wrap"><table className="facts"><tbody>
            <tr><th>기록 수준</th><td>{RECORD[d.record]}, {d.retention_days}일 보관</td></tr>
            <tr><th>하루 예산</th><td>{d.budget.daily_krw !== null ? won(d.budget.daily_krw) : "없음"}</td></tr>
            <tr><th>한 달 예산</th><td>{d.budget.monthly_krw !== null ? won(d.budget.monthly_krw) : "없음"}</td></tr>
            <tr><th>실행당 호출</th><td>{d.budget.max_calls_per_session ?? "제한 없음"}</td></tr>
            {d.budget.optional_steps.length > 0 && <tr><th>먼저 막는 단계</th><td>{d.budget.optional_steps.join(", ")}</td></tr>}
            {d.dropped > 0 && <tr><th>못 쓴 기록</th><td className="warn-num">{comma(d.dropped)}건(큐가 넘침)</td></tr>}
          </tbody></table></div>
          <p className="muted pad">바꾸려면 앱 정의의 <code>llm</code> 칸을 고쳐 판을 올립니다.</p>
        </section>
        <section className="panel">
          <div className="ph"><h3>업스트림 비밀값</h3></div>
          <div className="pb">
            {d.secrets.length ? <ul className="report">{d.secrets.map((s) => (
              <li key={s.name}><code>{s.name}</code> <span className="id">{kst(s.updated_at)} 바꿈</span>
                {d.owner && <Act path={`${base}/secrets/${enc(s.name)}`} method="DELETE" label="지우기" ghost ask={`비밀값 ${s.name}을 지웁니다.`} done={reload} />}</li>
            ))}</ul> : <p className="muted">넣은 비밀값이 없습니다. 피클 무료 모델은 비밀값 없이 됩니다.</p>}
            {d.owner && <PutSecret app={d.app_id} done={reload} />}
            <p className="muted">값은 금고에 암호화해 두고 어떤 화면에도 다시 보이지 않습니다.</p>
          </div>
        </section>
        <section className="panel">
          <div className="ph"><h3>이름 명단</h3>{d.names !== null && <span className="muted">{d.names}명</span>}</div>
          <div className="pb">
            <p className="muted">명단의 이름은 받침이 같은 가명으로 바꿔 보내고 답에서 되돌립니다. 이름은 다시 보여 주지 않고 수만 보입니다.</p>
            {d.owner ? <PutNames app={d.app_id} done={reload} /> : <p className="muted">앱 주인이 바꿉니다.</p>}
          </div>
        </section>
      </div>
    </div>
  );
}

// ---- 앱 하나 ----
const RUNS_FIRST = 12; // 처음에 보이는 실행 수. 나머지는 펼쳐 본다(아래 흐름·설정이 멀어지지 않게)

function RunRows({ app, runs }: { app: string; runs: LlmRun[] }) {
  return (
    <div className="table-wrap"><table>
      <thead><tr><th>시작</th><th>실행</th><th>호출</th><th>흐름</th><th>금액</th><th>끝</th></tr></thead>
      <tbody>{runs.map((r) => (
        <tr key={r.session}><td>{kst(r.started_at)}</td>
          <td><a href={`/console/llm?app=${enc(app)}&run=${enc(r.session)}`}><code>{r.session.length > 18 ? `${r.session.slice(0, 18)}…` : r.session}</code></a></td>
          <td>{r.calls}</td><td><Flow pattern={r.pattern} /></td><td>{won(r.cost_krw)}</td><td>{pill(r.last_outcome)}</td></tr>
      ))}</tbody>
    </table></div>
  );
}

function RunsTable({ app, runs }: { app: string; runs: LlmRun[] }) {
  if (!runs.length) return <p className="muted">아직 호출이 없습니다. 앱 키로 <code>/v1/chat/completions</code>를 부르면 여기에 실행이 쌓입니다.</p>;
  const rest = runs.slice(RUNS_FIRST);
  return (
    <>
      <RunRows app={app} runs={runs.slice(0, RUNS_FIRST)} />
      {rest.length > 0 && <details className="more-runs"><summary>나머지 실행 {rest.length}개 보기</summary><RunRows app={app} runs={rest} /></details>}
    </>
  );
}

function FlowsTable({ flows }: { flows: LlmFlow[] }) {
  if (!flows.length) return <p className="muted">최근 24시간에 실행이 없습니다.</p>;
  return (
    <div className="table-wrap"><table>
      <thead><tr><th>흐름</th><th>실행</th><th>평균 금액</th><th>실패 비율</th></tr></thead>
      <tbody>{flows.map((f) => (
        <tr key={f.pattern}><td><Flow pattern={f.pattern} /></td><td>{f.runs}</td><td>{won(f.avg_cost_krw)}</td>
          <td className="rate-cell"><span>{rate(f.failure_rate)}</span><Bar ratio={f.failure_rate} warn={0.3} /></td></tr>
      ))}</tbody>
    </table></div>
  );
}

function view(d: LlmView, reload: () => void, token: string | null, setToken: (t: string) => void) {
  const t = d.summary.today;
  const p = d.summary.period;
  const crit = d.diagnosis.findings.filter((f) => f.severity === "critical").length;
  return {
    band: (
      <>
        <div className="band-head">
          <div><h1>{d.title}</h1>
            <p><span className="id">{d.app_id}</span> 판 {d.version}. 기록은 {RECORD[d.record]}. 관문 {comma(d.summary.modes.gateway)}번, 옆에서 기록 {comma(d.summary.modes.side)}번(지난 {p.days}일).</p></div>
          <div className="band-actions"><a className="btn" href="#settings">키와 설정</a><a className="btn ghost" href="#evals">시험</a><a className="btn ghost" href="#runs">실행</a><a className="btn ghost" href="/console/llm">다른 앱</a></div>
        </div>
        <div className="band-tiles">
          <Tile color="info" icon="token" label="오늘 호출" value={comma(t.calls)} unit="번" sub={`지난 ${p.days}일 ${comma(p.calls)}번, 토큰 ${comma(p.tokens)}`} />
          <Tile color={d.summary.budget_ratio !== null && d.summary.budget_ratio >= 0.8 ? "hold" : "ok"} icon="key" label="오늘 금액" value={won(t.cost_krw)}
            sub={d.budget.daily_krw !== null ? `하루 예산 ${won(d.budget.daily_krw)}` : `지난 ${p.days}일 ${won(p.cost_krw)}`}>
            {d.summary.budget_ratio !== null && <Bar ratio={d.summary.budget_ratio} warn={0.8} />}
          </Tile>
          <Tile color={t.failure_rate !== null && t.failure_rate >= 0.3 ? "block" : "info"} icon="alert" label="오늘 호출 실패율" value={rate(t.failure_rate)}
            sub={crit ? `심각한 진단 ${crit}개` : d.diagnosis.judged ? "심각한 진단 없음" : "표본이 적어 진단 전"} />
          <Tile color="info" icon="clock" label="응답 시간 p95" value={ms(t.p95_ms)} sub={`지난 ${p.days}일 ${ms(p.p95_ms)}`} />
        </div>
      </>
    ),
    body: (
      <>
        <nav className="toc" aria-label="이 쪽의 차례"><a href="#diagnosis">진단</a><a href="#runs">실행</a><a href="#flows">흐름</a><a href="#evals">시험</a><a href="#settings">키와 설정</a></nav>
        <section id="diagnosis">
          <h2>진단 <small className="muted">최근 {d.diagnosis.hours}시간을 그 앞과 비교, AI를 부르지 않습니다</small></h2>
          {!d.diagnosis.judged ? <p className="muted">{d.diagnosis.reason}</p>
            : d.diagnosis.findings.length ? (
              <ul className="findings">{d.diagnosis.findings.map((f, i) => (
                <li key={i} className={f.severity}><span className={`pill ${f.severity === "critical" ? "block" : "hold"}`}>{severityLabel(f.severity)}</span> {f.text}
                  {f.samples.length > 0 && <span className="id">예: {f.samples.map((s) => <a key={s} href={`/console/llm?app=${enc(d.app_id)}&run=${enc(s)}`}>{s.slice(0, 12)}</a>)}</span>}</li>
              ))}</ul>
            ) : <p className="ok-line">짚을 것이 없습니다.</p>}
          {d.summary.fingerprint_warnings.length > 0 && (
            <p className="warn">단계 {d.summary.fingerprint_warnings.join(", ")}은 오늘 프롬프트 지문이 20종을 넘었습니다. system에 바뀌는 값이 섞였다면 <code>X-Maru-Prompt</code> 머리로 이름을 붙입니다.</p>
          )}
        </section>
        <section id="runs"><h2>실행 <small className="muted">세션마다, 최근 50개</small></h2><RunsTable app={d.app_id} runs={d.runs} /></section>
        <section id="flows"><h2>흐름 <small className="muted">같은 순서끼리 묶음, 최근 24시간</small></h2><FlowsTable flows={d.flows} /></section>
        <section id="evals"><h2>시험 <small className="muted">질문 모음으로 모델·설정을 견줍니다</small></h2><EvalsPanel d={d} reload={reload} /></section>
        <section id="settings"><h2>키와 설정</h2><Settings d={d} reload={reload} token={token} setToken={setToken} /></section>
      </>
    ),
  };
}

// ---- 실행 하나 ----
function CallRow({ c, app, owner }: { c: LlmCall; app: string; owner: boolean }) {
  const masked = Object.values(c.mask_counts).reduce((a, b) => a + b, 0);
  return (
    <>
      <tr><td>{kst(c.created_at)}</td><td>{c.step ?? "unnamed"}{c.mode === "side" && <span className="id">옆에서 기록</span>}{c.mode === "eval" && <span className="id">시험</span>}</td>
        <td><code>{c.model ?? c.alias ?? "—"}</code>{c.fallback_from && <span className="id">대체: {c.fallback_from}</span>}</td>
        <td>{comma(c.input_tokens)} / {comma(c.output_tokens)}{c.reasoning_tokens > 0 && <span className="id">추론 {comma(c.reasoning_tokens)}</span>}</td>
        <td>{won(c.cost_krw)}</td><td>{ms(c.elapsed_ms)}{c.ttft_ms !== null && <span className="id">첫 글 {ms(c.ttft_ms)}</span>}</td>
        <td>{pill(c.outcome)}{masked > 0 && <span className="id">가림 {masked}</span>}</td></tr>
      {c.body && (
        <tr className="body-row"><td colSpan={7}><details><summary>본문({c.body.level === "full" ? "그대로" : "가린 것"})</summary>
          <pre><code>{JSON.stringify({ request: c.body.request, response: c.body.response }, null, 2)}</code></pre></details>
          {owner && c.mode !== "side" && <AddToSuite app={app} callId={c.id} />}</td></tr>
      )}
    </>
  );
}

function run(app: string) {
  return (d: LlmRunDetail) => {
    const cost = d.calls.reduce((a, c) => a + (c.cost_krw ?? 0), 0);
    const last = d.calls[d.calls.length - 1];
    return {
      band: (
        <>
          <BandHead title={<>실행 <code>{d.session}</code></>} sub={`호출 ${d.calls.length}번, ${kst(d.calls[0]?.created_at)}부터`}
            actions={<a className="btn ghost" href={`/console/llm?app=${enc(app)}#runs`}>앱으로</a>} />
          <div className="band-tiles">
            <Tile color="info" icon="token" label="호출" value={d.calls.length} unit="번" />
            <Tile color="ok" icon="key" label="금액" value={won(d.calls.some((c) => c.cost_krw !== null) ? cost : null)} />
            <Tile color="info" icon="clock" label="걸린 시간 합" value={ms(d.calls.reduce((a, c) => a + c.elapsed_ms, 0))} />
            <Tile color={last && last.outcome !== "ok" ? "block" : "ok"} icon="alert" label="끝" value={last ? outcomeLabel(last.outcome) : "—"} />
          </div>
        </>
      ),
      body: (
        <>
          {!d.bodies && <p className="muted">본문 기록은 앱 주인만 봅니다.</p>}
          <div className="table-wrap"><table>
            <thead><tr><th>때</th><th>단계</th><th>모델</th><th>토큰(입력/출력)</th><th>금액</th><th>시간</th><th>끝</th></tr></thead>
            <tbody>{d.calls.map((c) => <CallRow key={c.id} c={c} app={app} owner={d.bodies} />)}</tbody>
          </table></div>
        </>
      ),
    };
  };
}

export function ConsoleLlm() {
  const [q, setQ] = useState<Q | undefined>(undefined);
  const [made, setMade] = useState<string | null>(null);
  const fixture = useContext(ConsoleFixture);
  useEffect(() => {
    const s = new URLSearchParams(location.search);
    setQ((fixture?.["?llm"] as Q | undefined) ?? { app: s.get("app")?.trim() || null, run: s.get("run")?.trim() || null,
      eval: s.get("eval")?.trim() || null });
  }, [fixture]);
  if (q === undefined) return <Shell where="llm" nav={null} band={<BandHead title="에이전트 앱" />}><p className="muted">불러오는 중입니다.</p></Shell>;
  if (!q.app) return <ConsolePage<LlmAppList> where="llm" title="에이전트 앱" path="/api/console/agent-apps" ready={list} />;
  if (q.eval) return <ConsolePage<EvalDetail> where="llm" title="시험" path={`/api/console/apps/${enc(q.app)}/llm/evals/${enc(q.eval)}`} ready={evalView(q.app)} />;
  if (q.run) return <ConsolePage<LlmRunDetail> where="llm" title="실행" path={`/api/console/apps/${enc(q.app)}/llm/runs/${enc(q.run)}`} ready={run(q.app)} />;
  return <ConsolePage<LlmView> where="llm" title="에이전트 앱" path={`/api/console/apps/${enc(q.app)}/llm`}
    ready={(d, reload) => view(d, reload, made, setMade)} />;
}
