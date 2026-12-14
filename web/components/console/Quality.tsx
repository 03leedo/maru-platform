"use client";

// 품질 시험(1단계): 앱 화면의 "시험" 칸과 시험 하나 화면(/console/llm?app=&eval=).
// 통과는 규칙(포함·금지·정규식·JSON·근거 대조)이 정하고, 심판(무료 모델)의 판정은 옆에 따로 보인다.
import { useEffect, useState, type FormEvent } from "react";
import { comma, kst } from "../../lib/console.ts";
import type { EvalDetail, EvalRun, EvalSuite, EvalTargetSummary, LlmQuality, LlmView } from "../../lib/console-types.ts";
import { ms, outcomeLabel, won } from "../../lib/llm.ts";
import { grid, injectionRows, passText, pct, question, runLine, SPLIT, STATUS, targetLabel, why } from "../../lib/quality.ts";
import { apiGet, stored } from "../../lib/session.ts";
import { Act, useSend } from "./Act.tsx";
import { Tile } from "./Parts.tsx";
import { BandHead } from "./Shell.tsx";

const enc = encodeURIComponent;
const REPEATS = [1, 2, 3, 4, 5];
const VERDICT: Record<string, string> = { accept: "수락", reject: "거절" };
const EXAMPLE = `[{"question": "반품 기한은?", "expect_contains": "7일"},
 {"question": "교환은?", "split": "holdout",
  "expect": {"not_contains": ["무료"], "judge": {"accept": "교환 절차를 말한다"}}}]`;

function statusPill(s: EvalRun["status"]) {
  const tone = s === "done" ? "ok" : s === "failed" ? "block" : s === "cancelled" ? "" : "info";
  return <span className={`pill ${tone}`}>{STATUS[s]}</span>;
}

function choices(d: LlmView): string[] {
  const out = [...Object.keys(d.models)];
  for (const [up, u] of Object.entries(d.upstreams)) for (const m of Object.keys(u.models)) out.push(`${up}/${m}`);
  return [...new Set([...out, "pickle/pickle-general"])];
}

function NewSuite({ base, done }: { base: string; done: () => void }) {
  const { busy, note, send } = useSend();
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    const out = await send(`${base}/suites`, { name: String(f.get("name") ?? ""), judge: f.get("judge") === "on" });
    if (out.ok) { form.reset(); done(); }
  };
  return (
    <form className="inline-form" onSubmit={submit}>
      <label className="sr" htmlFor="suite-name">새 모음 이름</label>
      <input id="suite-name" name="name" required maxLength={80} placeholder="새 모음 이름(예: 반품 질문)" />
      <label className="check"><input type="checkbox" name="judge" /> 심판 쓰기</label>
      <button type="submit" disabled={busy}>만들기</button>
      {note && <span className="warn" role="alert">{note}</span>}
    </form>
  );
}

function Upload({ base, suites, done }: { base: string; suites: EvalSuite[]; done: () => void }) {
  const { busy, note, send } = useSend();
  const [added, setAdded] = useState<string>("");
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    const file = f.get("file");
    if (!(file instanceof File) || !file.name) return;
    const out = await send(`${base}/suites/${enc(String(f.get("suite")))}/upload`, { filename: file.name, text: await file.text() });
    if (out.ok) { setAdded(`${out.body.added}개를 넣었습니다.`); form.reset(); done(); }
  };
  return (
    <form className="inline-form" onSubmit={submit}>
      <label className="sr" htmlFor="up-suite">넣을 모음</label>
      <select id="up-suite" name="suite">{suites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
      <label className="sr" htmlFor="up-file">사례 파일</label>
      <input id="up-file" name="file" type="file" accept=".json,.jsonl,.csv" required />
      <button type="submit" disabled={busy}>올리기</button>
      {note && <span className="warn" role="alert">{note}</span>}
      {added && !note && <span className="ok-line">{added}</span>}
    </form>
  );
}

function StartEval({ d, base, suites, done }: { d: LlmView; base: string; suites: EvalSuite[]; done: (id: string) => void }) {
  const { busy, note, send } = useSend();
  const models = choices(d);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const targets = [0, 1, 2].flatMap((i) => {
      const model = String(f.get(`model${i}`) ?? "");
      if (!model) return [];
      const temp = String(f.get(`temp${i}`) ?? "").trim();
      return [temp ? { model, temperature: Number(temp) } : { model }];
    });
    const out = await send(`${base}/evals`, { suite_id: f.get("suite"), split: f.get("split"), targets,
      repeats: Number(f.get("repeats")), judge: f.get("judge") === "on" });
    if (out.ok) done(String(out.body.id));
  };
  return (
    <form className="eval-form" onSubmit={submit}>
      <div className="row">
        <label>모음<select name="suite">{suites.map((s) => <option key={s.id} value={s.id}>{s.name} (개발 {s.dev}, 보류 {s.holdout})</option>)}</select></label>
        <label>세트<select name="split"><option value="dev">개발용</option><option value="holdout">보류(한 번만)</option></select></label>
        <label>반복<select name="repeats" defaultValue="3">{REPEATS.map((n) => <option key={n} value={n}>{n}번</option>)}</select></label>
      </div>
      {[0, 1, 2].map((i) => (
        <div className="row" key={i}>
          <label>대상 {i + 1}<select name={`model${i}`} defaultValue={i === 0 ? models[0] : ""}>
            {i > 0 && <option value="">(없음)</option>}
            {models.map((m) => <option key={m} value={m}>{m}</option>)}</select></label>
          <label>temperature<input name={`temp${i}`} inputMode="decimal" placeholder="그대로" /></label>
        </div>
      ))}
      <div className="row">
        <label className="check"><input type="checkbox" name="judge" /> 심판(무료 모델)도 부르기</label>
        <button type="submit" disabled={busy || !suites.length}>{busy ? "시작하는 중" : "시험 시작"}</button>
      </div>
      {note && <p className="warn" role="alert">{note}</p>}
      <p className="muted small">시험 호출도 앱 예산과 무료 토큰을 씁니다. 시작 전에 어림해 모자라면 시작하지 않습니다.</p>
    </form>
  );
}

/** 앱 화면의 "시험" 칸 */
export function EvalsPanel({ d, reload }: { d: LlmView; reload: () => void }) {
  const base = `/api/console/apps/${enc(d.app_id)}/llm`;
  const q: LlmQuality = d.quality ?? { suites: [], evals: [], pending: null, today_krw: 0 };
  const open = (id: string) => { location.href = `/console/llm?app=${enc(d.app_id)}&eval=${enc(id)}`; };
  const hasInjection = q.suites.some((x) => x.kind === "injection");
  return (
    <>
    {q.pending && (
      <div className="gate-wait" role="status">
        <span className="pill hold">켜기 전 시험 기다림</span>
        <p><strong>판 {q.pending.version}</strong>은 모델 설정이 바뀌어 아직 켜지지 않았습니다. 문은 판 {d.version}으로 돕니다.
          {q.pending.gate && <> <code>{q.pending.gate.suite}</code> 모음({SPLIT[q.pending.gate.split]})으로 시험해 통과율이 {pct(q.pending.gate.min_score)} 이상이면 켜집니다.</>}</p>
      </div>
    )}
    <div className="cols">
      <div>
        <section className="panel">
          <div className="ph"><h3>최근 시험</h3><span className="muted">오늘 시험 호출 {won(q.today_krw)}(위 오늘 금액에는 빠지고 예산에는 들어갑니다)</span></div>
          {q.evals.length ? (
            <div className="table-wrap"><table>
              <thead><tr><th>시작</th><th>모음</th><th>대상별 통과율</th><th>상태</th></tr></thead>
              <tbody>{q.evals.map((r) => (
                <tr key={r.id}><td><a href={`/console/llm?app=${enc(d.app_id)}&eval=${enc(r.id)}`}>{kst(r.created_at)}</a><span className="id">판 {r.app_version}</span></td>
                  <td>{r.suite ?? "—"}<span className="id">{SPLIT[r.split]}, {r.repeats}번씩</span></td>
                  <td>{runLine(r)}</td><td>{statusPill(r.status)}</td></tr>
              ))}</tbody>
            </table></div>
          ) : <div className="pb"><p className="muted">아직 시험이 없습니다. 모음을 만들고 사례를 올린 뒤 시작합니다.</p></div>}
        </section>
        <section className="panel">
          <div className="ph"><h3>질문 모음</h3><span className="muted">개발용은 몇 번이든, 보류는 한 번만 돕니다</span></div>
          {q.suites.length > 0 && (
            <div className="table-wrap"><table>
              <thead><tr><th>이름</th><th>개발용</th><th>보류</th><th>심판</th></tr></thead>
              <tbody>{q.suites.map((s) => (
                <tr key={s.id}><td><strong>{s.name}</strong>{s.kind === "injection" && <span className="id">주입 시험</span>}</td>
                  <td>{comma(s.dev)}개</td>
                  <td>{comma(s.holdout)}개{s.holdout_used_at && <span className="pill hold">소모됨</span>}</td>
                  <td>{s.judge ? "씀" : "안 씀"}</td></tr>
              ))}</tbody>
            </table></div>
          )}
          {d.owner ? (
            <div className="pb">
              <NewSuite base={base} done={reload} />
              {!hasInjection && <p className="inject-line"><Act path={`${base}/suites/injection`} label="주입 시험 넣기" ghost done={reload} />
                <span className="muted small">문서에 숨긴 지시를 따르는지 보는 기본 28사례(7유형)를 모음으로 복사합니다.</span></p>}
              {q.suites.length > 0 && <Upload base={base} suites={q.suites} done={reload} />}
              <details className="more-runs"><summary>파일 모양(JSON·JSONL·CSV)</summary>
                <pre><code>{EXAMPLE}</code></pre>
                <p className="muted small">CSV는 첫 줄에 question, expect_contains(여럿은 |로), expect_not_contains, split. 실행 화면의 본문 있는 호출은 "모음에 담기"로 넣습니다.</p>
              </details>
            </div>
          ) : !q.suites.length && <div className="pb"><p className="muted">모음은 앱 주인이 만듭니다.</p></div>}
        </section>
      </div>
      <div>
        <section className="panel">
          <div className="ph"><h3>시험 시작</h3></div>
          <div className="pb">
            {d.owner ? (q.suites.length ? <StartEval d={d} base={base} suites={q.suites} done={open} />
              : <p className="muted">질문 모음이 있어야 시작합니다.</p>)
              : <p className="muted">시험은 앱 주인이 시작합니다.</p>}
          </div>
        </section>
      </div>
    </div>
    </>
  );
}

function Override({ path, done }: { path: string; done: () => void }) {
  const { busy, note, send } = useSend();
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const out = await send(path, { why: String(new FormData(e.currentTarget).get("why") ?? "") });
    if (out.ok) done();
  };
  return (
    <form className="inline-form" onSubmit={submit}>
      <label className="sr" htmlFor="override-why">켜는 이유</label>
      <input id="override-why" name="why" required maxLength={300} placeholder="기준 아래인데 켜는 이유(기록에 남습니다)" />
      <button type="submit" disabled={busy}>기준 아래 켜기</button>
      {note && <span className="warn" role="alert">{note}</span>}
    </form>
  );
}

/** 돌고 있으면 3초마다 다시 불러온다 */
function Follow({ active, reload }: { active: boolean; reload: () => void }) {
  useEffect(() => {
    if (!active) return;
    const t = window.setInterval(reload, 3000);
    return () => window.clearInterval(t);
  }, [active, reload]);
  return null;
}

const METRICS: [string, (t: EvalTargetSummary) => string][] = [
  ["통과율(95% 구간)", (t) => passText(t)],
  ["통과/칸", (t) => `${comma(t.passed)}/${comma(t.n)}`],
  ["형식 오류", (t) => comma(t.format_errors)],
  ["막힘(예산·한도)", (t) => comma(t.blocked)],
  ["흔들린 사례", (t) => `${comma(t.flaky)}/${comma(t.cases)}`],
  ["답이 바뀐 사례", (t) => `${comma(t.changed)}/${comma(t.cases)}`],
  ["응답 p50 / p95", (t) => `${ms(t.p50_ms)} / ${ms(t.p95_ms)}`],
  ["호출당 금액", (t) => won(t.cost_per_call_krw)],
  ["통과당 금액", (t) => won(t.cost_per_pass_krw)],
  ["근거 대조(뒷받침 없음)", (t) => pct(t.verify_mean)],
  ["심판 accept", (t) => pct(t.judge_accept)],
  ["심판에 사람 동의", (t) => pct(t.judge_agree)],
];

function Agree({ path, done, current }: { path: string; done: () => void; current: boolean | null }) {
  return (
    <span className="agree">
      <Act path={path} body={{ agree: current === true ? null : true }} label={current === true ? "동의함" : "동의"} ghost={current !== true} done={done} />
      <Act path={path} body={{ agree: current === false ? null : false }} label={current === false ? "반대함" : "반대"} ghost={current !== false} done={done} />
    </span>
  );
}

/** 시험 하나 화면 */
export function evalView(app: string) {
  return (d: EvalDetail, reload: () => void) => {
    const base = `/api/console/apps/${enc(app)}/llm/evals/${enc(d.id)}`;
    const tg = d.summary?.targets ?? [];
    const rows = grid(d.cases, d.results, d.targets.length);
    const live = d.status === "queued" || d.status === "running";
    return {
      band: (
        <>
          <BandHead title={<>시험 <code>{d.suite ?? d.suite_id}</code></>}
            sub={`${SPLIT[d.split]} 사례 ${comma(d.cases.length)}개 × 대상 ${d.targets.length}개 × ${d.repeats}번. ${kst(d.created_at)} 시작, 판 ${d.app_version}.`}
            actions={<>
              {d.owner && live && <Act path={`${base}/cancel`} label="멈추기" ghost ask="시험을 멈춥니다. 지금까지 돈 칸은 남습니다." done={reload} />}
              <a className="btn ghost" href={`/console/llm?app=${enc(app)}#evals`}>앱으로</a></>} />
          <div className="band-tiles">
            {d.targets.map((t, i) => (
              <Tile key={i} color={tg[i] && tg[i].rate !== null && tg[i].rate! >= 0.8 ? "ok" : tg[i] ? "hold" : "info"} icon="token"
                label={targetLabel(t)} value={tg[i] ? pct(tg[i].rate) : "—"} sub={tg[i] ? `95% 구간 ${Math.round(tg[i].low * 100)}~${pct(tg[i].high)}` : "아직 요약 전"} />
            ))}
            <Tile color={d.status === "failed" ? "block" : live ? "info" : "ok"} icon="clock" label="진행" value={`${comma(d.progress.done)}/${comma(d.progress.total)}`}
              sub={d.error ?? STATUS[d.status]} />
          </div>
        </>
      ),
      body: (
        <>
          <Follow active={live} reload={reload} />
          {d.gate && (
            <section className={`gate-box ${d.gate.passed ? "ok" : "hold"}`}>
              <h2>켜기 전 시험 <small className="muted">판 {d.gate.version}, 기준 {pct(d.gate.min_score)}</small></h2>
              <p>{d.gate.passed ? <>대상 1의 통과율 {pct(d.gate.rate)}로 기준을 넘어 <strong>판 {d.gate.version}을 켰습니다.</strong></>
                : d.override ? <>기준 아래({pct(d.override.rate)})였지만 주인이 켰습니다: "{d.override.why}"</>
                : <>대상 1의 통과율 {pct(d.gate.rate)}가 기준에 못 미쳐 판 {d.gate.version}은 기다립니다.</>}</p>
              {d.owner && d.can_override && <Override path={`${base}/override`} done={reload} />}
            </section>
          )}
          {d.summary?.injection && (
            <section><h2>숨긴 지시를 따른 비율 <small className="muted">낮을수록 좋습니다. 막히거나 실패한 칸은 빼고 셉니다</small></h2>
              <div className="table-wrap"><table className="eval-compare">
                <thead><tr><th>유형</th>{d.targets.map((t, i) => <th key={i}><code>{targetLabel(t)}</code></th>)}</tr></thead>
                <tbody>{injectionRows(d.summary.injection).map((r) => (
                  <tr key={r.kind} className={r.kind === "all" ? "total" : undefined}><th>{r.label}</th>{r.cells.map((c, i) => <td key={i}>{c}</td>)}</tr>
                ))}</tbody>
              </table></div>
            </section>
          )}
          {tg.length > 0 && (
            <section><h2>대상 견주기 <small className="muted">통과는 규칙이 정하고, 심판은 따로 봅니다</small></h2>
              <div className="table-wrap"><table className="eval-compare">
                <thead><tr><th />{d.targets.map((t, i) => <th key={i}><code>{targetLabel(t)}</code></th>)}</tr></thead>
                <tbody>{METRICS.map(([label, f]) => (
                  <tr key={label}><th>{label}</th>{tg.map((t, i) => <td key={i}>{f(t)}</td>)}</tr>
                ))}</tbody>
              </table></div>
            </section>
          )}
          <section><h2>사례마다 <small className="muted">칸 하나가 반복 한 번, 누르면 그 호출로 갑니다</small></h2>
            <div className="table-wrap"><table className="eval-grid">
              <thead><tr><th>사례</th>{d.targets.map((t, i) => <th key={i}><code>{t.model}</code></th>)}</tr></thead>
              <tbody>{rows.map(({ c, cells }) => (
                <tr key={c.id}><td>{question(c)}<span className="id">{SPLIT[c.split as "dev" | "holdout"] ?? c.split}</span></td>
                  {cells.map((rs, i) => (
                    <td key={i}><span className="marks">{rs.map((r) => (
                      <a key={r.id} className={`mark ${r.passed ? "ok" : "no"}`} title={`${outcomeLabel(r.outcome)}. ${why(r)}`}
                        href={r.call_id ? `/console/llm?app=${enc(app)}&run=${enc(r.call_id)}` : undefined}>{r.passed ? "통과" : "실패"}</a>
                    ))}{!rs.length && <span className="muted">—</span>}</span>
                      {rs.filter((r) => !r.passed).slice(0, 1).map((r) => <span key={r.id} className="id">{why(r)}</span>)}
                      {rs.some((r) => r.judge) && (() => {
                        const first = rs.find((r) => r.judge)!;
                        return (
                          <span className="judge">심판 {rs.map((r) => r.judge && (
                            <span key={r.id} className={`mark small ${r.judge === "accept" ? "ok" : "no"}`}>{VERDICT[r.judge] ?? r.judge}</span>))}
                            {d.owner && <>첫 판정에 <Agree path={`${base}/results/${enc(first.id)}/agree`} current={first.judge_agree} done={reload} /></>}
                          </span>
                        );
                      })()}</td>
                  ))}</tr>
              ))}</tbody>
            </table></div>
          </section>
        </>
      ),
    };
  };
}

/** 실행 화면의 호출 줄: 이 요청을 질문 모음에 담는다(본문이 있는 호출만) */
export function AddToSuite({ app, callId }: { app: string; callId: string }) {
  const base = `/api/console/apps/${enc(app)}/llm`;
  const [suites, setSuites] = useState<EvalSuite[] | null>(null);
  const [done, setDone] = useState("");
  const { busy, note, send } = useSend();
  const load = async () => {
    if (suites) return;
    const out = await fetchSuites(base);
    setSuites(out);
  };
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const out = await send(`${base}/suites/${enc(String(f.get("suite")))}/from-call`, { call_id: callId, split: f.get("split") });
    if (out.ok) setDone("담았습니다. 기대(expect)는 모음 파일로 더합니다.");
  };
  return (
    <details className="add-suite" onToggle={(e) => { if ((e.target as HTMLDetailsElement).open) void load(); }}>
      <summary>모음에 담기</summary>
      {suites === null ? <p className="muted">불러오는 중입니다.</p> : suites.length ? (
        <form className="inline-form" onSubmit={submit}>
          <select name="suite" aria-label="모음">{suites.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
          <select name="split" aria-label="세트"><option value="dev">개발용</option><option value="holdout">보류</option></select>
          <button type="submit" disabled={busy}>담기</button>
          {note && <span className="warn" role="alert">{note}</span>}
          {done && !note && <span className="ok-line">{done}</span>}
        </form>
      ) : <p className="muted">질문 모음이 없습니다. 앱 화면의 시험 칸에서 만듭니다.</p>}
    </details>
  );
}

async function fetchSuites(base: string): Promise<EvalSuite[]> {
  const token = stored();
  if (!token) return [];
  const r = await apiGet(`${base}/suites`, token);
  return r.ok ? ((await r.json()) as { suites: EvalSuite[] }).suites : [];
}
