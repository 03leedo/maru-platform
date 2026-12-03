"use client";

// 조건 넣기(/grants)와 고치기(/me/edit). 값은 백엔드가 고르고 금고에 암호화해 둔다.
import { useEffect, useState, type FormEvent } from "react";
import { formAttributes } from "../../lib/grants.ts";
import { apiGet, apiSend, store, stored } from "../../lib/session.ts";
import { Page, publicGet, States, takeToken, useMine, type Load, type Site } from "./Frame.tsx";

type Attrs = Record<string, string | number | boolean>;
type Mine = { attributes: Attrs; research_ok: boolean; assist_ok: boolean };

const val = (a: Attrs, k: string) => (a[k] === undefined || a[k] === null ? "" : String(a[k]));

function Fields({ site, attrs }: { site: Site; attrs: Attrs }) {
  return (
    <div className="g-fields">
      <label className="check wide"><input type="checkbox" name="is_pre_founder" defaultChecked={attrs.is_pre_founder === true} /> 아직 창업 전입니다(예비 창업자)</label>
      <label>창업일(개업일)<input type="date" name="founded_on" defaultValue={val(attrs, "founded_on")} /></label>
      <label>대표자 생년월일<input type="date" name="ceo_birth_date" defaultValue={val(attrs, "ceo_birth_date")} /></label>
      <label>사업장 소재지
        <select name="region_sido" defaultValue={val(attrs, "region_sido")}>
          <option value="">고르지 않음</option>
          {site.sido.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </label>
      <label>사업자 형태
        <select name="business_type" defaultValue={val(attrs, "business_type")}>
          <option value="">고르지 않음</option><option value="individual">개인</option><option value="corporation">법인</option>
        </select>
      </label>
      <label>작년 매출(원)<input type="text" inputMode="numeric" name="revenue_krw" placeholder="예: 300,000,000" defaultValue={val(attrs, "revenue_krw")} /></label>
      <label>상시 근로자 수(명)<input type="number" min={0} name="employees" defaultValue={val(attrs, "employees")} /></label>
      <label className="check"><input type="checkbox" name="is_women_owned" defaultChecked={attrs.is_women_owned === true} /> 여성기업입니다</label>
      <label className="check"><input type="checkbox" name="is_restart" defaultChecked={attrs.is_restart === true} /> 재창업입니다</label>
    </div>
  );
}

const loadSite = () => publicGet<Site>("/api/site");

export function GrantsStart() {
  const [site, setSite] = useState<Load<Site>>({ kind: "loading" });
  const [has, setHas] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [deleted, setDeleted] = useState(false);
  useEffect(() => {
    setDeleted(new URLSearchParams(location.search).get("deleted") === "1");
    const token = takeToken();
    void loadSite().then(setSite);
    // 탭의 링크에 이미 조건이 있으면 새로 만들지 않고 내 사업으로 안내한다
    if (token) void apiGet("/api/me/profile", token).then((r) => setHas(r.ok)).catch(() => undefined);
  }, []);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    if (f.get("agree") !== "on") { setNote("개인정보 수집·이용에 동의해야 내 링크를 만들 수 있습니다."); return; }
    setBusy(true);
    setNote("");
    const token = stored(); // 앞문·콘솔로 먼저 온 링크가 있으면 그 사람에게 단다
    const out = await apiSend("/api/profiles", token, { agree: true, attributes: formAttributes(f), research_ok: f.get("research_ok") === "on" });
    setBusy(false);
    if (!out.ok && out.status === 401) { store(null); setNote("탭에 있던 링크가 맞지 않아 지웠습니다. 다시 누르면 새 링크를 만듭니다."); return; }
    if (!out.ok && out.status === 409) { setHas(true); return; }
    if (!out.ok) { setNote(out.note); return; }
    const fresh = typeof out.body.token === "string" ? out.body.token : null;
    // 새 토큰은 # 뒤에 실어 옮긴다(탭 저장소가 막혀도 잃지 않게)
    location.assign(fresh ? `/me#${new URLSearchParams({ token: fresh })}` : "/me");
  };
  return (
    <Page title="내가 받을 수 있는 지원사업 찾기" lede="가입은 필요 없습니다. 저장하면 나만의 링크가 생기고, 그 링크로 다시 들어옵니다.">
      {deleted && <p className="note">내 정보를 모두 지웠습니다. 그 링크는 이제 열리지 않습니다.</p>}
      {has && (
        <section className="panel token-card"><div className="pb">
          <p><strong>이 탭의 내 링크에 이미 조건이 있습니다.</strong></p>
          <p><a className="btn" href="/me">내 지원사업 보기</a> <a className="btn ghost" href="/me/edit">조건 고치기</a></p>
        </div></section>
      )}
      {site.kind !== "ready" ? <States state={site} reload={() => void loadSite().then(setSite)} /> : !has && (
        <form className="panel g-form" onSubmit={submit}>
          <div className="ph"><h2>내 조건</h2><span className="muted">모르는 칸은 비워 둡니다. 비운 조건은 &quot;확인 필요&quot;로 보입니다.</span></div>
          <div className="pb">
            <Fields site={site.data} attrs={{}} />
            <fieldset className="consent">
              <legend>개인정보 수집·이용 동의</legend>
              <table className="facts"><tbody>
                <tr><th>받는 정보</th><td>{site.data.consent.items}(모두 골라 넣음). 이름·연락처는 받지 않습니다.</td></tr>
                <tr><th>쓰는 곳</th><td>지원사업 자격 판정과 정정공고 알림</td></tr>
                <tr><th>보관 기간</th><td>직접 지울 때까지. 베타가 끝나면({site.data.consent.keep_until}) 모두 지웁니다.</td></tr>
                <tr><th>밖으로 보내는지</th><td>보내지 않습니다. AI에도 보내지 않고, 서버 안의 코드로만 판정합니다. 나중에 에이전트 도우미를 직접 켜면 그 에이전트에게만 보냅니다.</td></tr>
              </tbody></table>
              <label className="check"><input type="checkbox" name="agree" required /> (필수) 위 내용에 동의합니다</label>
              <label className="check"><input type="checkbox" name="research_ok" /> (선택) 서비스 개선과 연구에 쓰는 데 동의합니다</label>
              <p className="muted">필수에 동의하지 않을 수 있지만, 그러면 내 링크를 만들 수 없습니다. 선택은 동의하지 않아도 똑같이 쓸 수 있습니다. <a href="/privacy">자세히 보기</a></p>
            </fieldset>
            {note && <p className="warn" role="alert">{note}</p>}
            <button type="submit" disabled={busy}>{busy ? "보내는 중" : "내 지원사업 보기"}</button>
          </div>
        </form>
      )}
    </Page>
  );
}

const profilePath = () => "/api/me/profile";

export function EditProfile() {
  const { state, load } = useMine<Mine>(profilePath);
  const [site, setSite] = useState<Load<Site>>({ kind: "loading" });
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  useEffect(() => { void loadSite().then(setSite); }, []);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const token = stored();
    if (!token) return void load();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    const out = await apiSend("/api/me/profile", token, {
      attributes: formAttributes(f), research_ok: f.get("research_ok") === "on", assist_ok: f.get("assist_ok") === "on" });
    setBusy(false);
    if (out.ok) location.assign("/me");
    else if (out.status === 401) { store(null); void load(); }
    else setNote(out.note);
  };
  const d = state.kind === "ready" ? state.data : null;
  return (
    <Page title="내 조건 고치기" actions={<div className="band-actions"><a className="btn ghost" href="/me">내 지원사업으로</a></div>}>
      <States state={state} reload={() => void load()} />
      {d && site.kind !== "ready" && <States state={site} reload={() => void loadSite().then(setSite)} />}
      {d && site.kind === "ready" && (
        <form className="panel g-form" onSubmit={submit}>
          <div className="ph"><h2>내 조건</h2><span className="muted">비운 칸은 지웁니다.</span></div>
          <div className="pb">
            <Fields site={site.data} attrs={d.attributes} />
            <label className="check"><input type="checkbox" name="research_ok" defaultChecked={d.research_ok} /> (선택) 서비스 개선과 연구에 쓰는 데 동의합니다</label>
            <p className="muted">개인을 알아볼 수 없는 통계로만 씁니다. 언제든 끄거나, <a href="/me/delete">내 정보를 모두 지울</a> 수 있습니다.</p>
            <label className="check"><input type="checkbox" name="assist_ok" defaultChecked={d.assist_ok} /> (선택) 내가 쓰는 AI 에이전트가 내 링크로 연결되면, 위 정보를 읽어 자격 확인을 돕는 데 동의합니다</label>
            <p className="muted">에이전트에게 간 값은 그 에이전트의 AI 서비스로 보내집니다. 에이전트는 도구 게이트웨이를 거쳐서만 읽고, 메일처럼 밖으로 나가는 일은 내 승인 없이는 하지 못합니다. 끄면 바로 읽지 못합니다. <a href="/privacy">자세히 보기</a></p>
            {note && <p className="warn" role="alert">{note}</p>}
            <button type="submit" disabled={busy}>{busy ? "보내는 중" : "저장하고 다시 보기"}</button>
          </div>
        </form>
      )}
    </Page>
  );
}
