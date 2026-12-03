"use client";

// 앱의 앞문: 공개 화면(/a?app=<앱>)과 내 화면(/me/a?app=<앱>). 마루가 앱 정의에서 그린다.
// 처음 지켜보면 개인정보 없이 링크(토큰)만 생긴다. 토큰은 이 탭에 두고, 북마크할 내 링크는 # 뒤에 싣는다.
import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { initial, kst, myAppLink, takeHashToken } from "../lib/console.ts";
import { safeUrl } from "../lib/hash.ts";
import { API, apiGet, apiSend, apiUrl, store, stored } from "../lib/session.ts";

type Item = { item_id: string; title: string; org: string | null; url: string | null };
type Head = {
  app: { id: string; title: string; badge: string; model: string };
  sources: { id: string; title: string; license: string }[];
  field_labels: string[]; watchable: boolean; grants: false; items: Item[]; q: string;
};
type Mine = Head & {
  mine: { item_id: string; title: string; org: string | null }[];
  alerts: { id: string; message: string; sent_at: string | null; status: string }[];
};
type Load<T> = { kind: "loading" } | { kind: "error"; note: string } | { kind: "token" } | { kind: "ready"; data: T };

function query(): { app: string | null; q: string; elsewhere: number } {
  const p = new URLSearchParams(location.search);
  return { app: p.get("app")?.trim() || null, q: p.get("q") ?? "", elsewhere: Number(p.get("elsewhere")) || 0 };
}

async function readJson<T>(r: Response): Promise<Load<T> | { grants: true }> {
  const got = (await r.json().catch(() => ({}))) as { error?: string; grants?: boolean };
  if (r.ok && got.grants) return { grants: true };
  if (r.ok) return { kind: "ready", data: got as T };
  if (r.status === 429) return { kind: "error", note: "잠시 동안 너무 많이 불렀습니다. 1분 뒤에 다시 열어 보세요." };
  return { kind: "error", note: got.error ?? `불러오지 못했습니다(${r.status}).` };
}

function Frame({ head, actions, children }: { head: Head | null; actions?: ReactNode; children: ReactNode }) {
  const t = head?.app.title ?? "앱";
  const lede = head ? `알리는 것: ${head.field_labels.length ? head.field_labels.join(", ") : "바뀐 내용"}. 읽는 곳: ${head.sources.map((s) => s.title).join(", ")}.` : "";
  return (
    <div className="front">
      <div className="front-top"><div className="front-wrap">
        <a className="wordmark" href="/"><span className="glyph" aria-hidden="true" />마루</a>
        <span className="front-tag">마루 위의 앱</span>
      </div></div>
      <header className="band"><div className="front-wrap">
        <div className="band-head">
          <div className="title-row">
            {head && <span className="ava" style={{ background: head.app.badge }} aria-hidden="true">{initial(t)}</span>}
            <div><h1>{t}</h1>{lede && <p>{lede}</p>}</div>
          </div>
          {actions}
        </div>
      </div></header>
      <main className="front-sheet"><div className="front-wrap">
        {children}
        {head && (
          <section className="panel credits" aria-labelledby="credits-h">
            <div className="ph"><h2 id="credits-h">출처와 이용 조건</h2></div>
            <div className="pb">
              {head.sources.map((s) => <p key={s.id}><strong>{s.title}</strong><br /><span className="muted">{s.license}</span></p>)}
              <p className="muted">공고 글은 출처의 발췌이고, 원문은 각 공고의 원문 링크에서 확인합니다.</p>
            </div>
          </section>
        )}
      </div></main>
      <footer className="site-foot"><div className="wrap"><a href={apiUrl("/privacy")}>개인정보 처리 안내</a><span>베타 서비스</span></div></footer>
    </div>
  );
}

// 탭에 내 링크가 있으면(콘솔에서 왔어도) 그 사람에게 더한다. 없을 때만 새 링크를 만든다.
// 내 화면에서 링크가 사라졌으면 새 사람을 만들지 않고 onLost로 링크 칸을 보인다.
function Picker({ head, mine, watching, onSearch, onDone, onLost }: {
  head: Head; mine: boolean; watching: Set<string>; onSearch: (q: string) => void;
  onDone: (token: string | null, elsewhere: number) => void; onLost: () => void;
}) {
  const [q, setQ] = useState(head.q);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const items = new FormData(e.currentTarget).getAll("item").map(String);
    if (!items.length) { setNote("지켜볼 공고를 하나 이상 고릅니다."); return; }
    const token = stored();
    if (mine && !token) { onLost(); return; }
    setBusy(true);
    setNote("");
    const path = `/api/apps/${encodeURIComponent(head.app.id)}/watch`;
    let out;
    if (token) {
      out = await apiSend(path, token, { items });
      if (!out.ok && out.status === 401) { store(null); setBusy(false); return mine ? onLost() : setNote("탭에 있던 링크가 맞지 않아 지웠습니다. 다시 누르면 새 링크를 만듭니다."); }
    } else {
      try {
        const r = await fetch(apiUrl(path), { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items }), cache: "no-store", referrerPolicy: "no-referrer" });
        const got = (await r.json().catch(() => ({}))) as Record<string, unknown>;
        out = r.ok ? { ok: true as const, body: got } : { ok: false as const, status: r.status, note: String(got.error ?? `하지 못했습니다(${r.status}).`) };
      } catch {
        out = { ok: false as const, status: 0, note: "백엔드에 닿지 않습니다. 잠시 뒤에 다시 해 보세요." };
      }
    }
    setBusy(false);
    if (!out.ok) { setNote(out.note); return; }
    onDone(typeof out.body.token === "string" ? out.body.token : null, Number(out.body.elsewhere) || 0);
  };
  const search = (e: FormEvent) => { e.preventDefault(); onSearch(q.trim()); };
  return (
    <section className="panel" aria-labelledby="pick-h">
      <div className="ph"><h2 id="pick-h">{mine ? "더 고르기" : "지켜볼 공고 고르기"}</h2>
        <form className="pick-search" onSubmit={search} role="search">
          <label className="sr" htmlFor="q">제목으로 찾기</label>
          <input id="q" type="text" value={q} onChange={(e) => setQ(e.target.value)} placeholder="제목으로 찾기" />
          <button className="ghost" type="submit">찾기</button>
        </form>
      </div>
      {head.items.length ? (
        <form onSubmit={submit}>
          <ul className="pick-list">
            {head.items.map((it) => {
              const on = watching.has(it.item_id);
              const url = safeUrl(it.url);
              return (
                <li key={`${it.item_id}:${on}`}><label>
                  <input type="checkbox" name="item" value={it.item_id} defaultChecked={on} disabled={on} />
                  <span><strong>{it.title}</strong>{it.org && <span className="muted">{it.org}</span>}</span>
                  {on && <span className="pill ok">지켜보는 중</span>}
                </label>{url && <a className="go-link" href={url} rel="noopener noreferrer" target="_blank">원문</a>}</li>
              );
            })}
          </ul>
          <div className="pb pick-submit"><button type="submit" disabled={busy}>{busy ? "보내는 중" : "고른 공고 지켜보기"}</button>
            <span className="muted">{mine ? "내 링크에 더합니다." : "지켜보면 내 링크가 생깁니다. 이메일 같은 개인정보는 받지 않습니다."}</span>
            {note && <span className="warn" role="alert">{note}</span>}</div>
        </form>
      ) : <div className="pb"><p className="muted">{head.q ? `「${head.q}」에 맞는 열린 공고가 없습니다.` : "지금 열려 있는 공고가 없습니다."}</p></div>}
    </section>
  );
}

function setQuery(app: string, q: string, extra: Record<string, string> = {}, hash = "") {
  const p = new URLSearchParams({ app, ...(q ? { q } : {}), ...extra });
  history.replaceState(null, "", `${location.pathname}?${p}${hash}`);
}

function NotWatchable({ head }: { head: Head }) {
  return (
    <section className="panel"><div className="pb">
      <p><strong>이 앱은 아직 이 화면에서 구독할 수 없습니다.</strong></p>
      <p className="muted">{head.app.model === "rules" ? "자격 조건으로 대상을 판정하는 앱이라 조건 입력 화면이 따로 필요합니다." : "모두에게 알리는 앱이라 구독 방식이 다릅니다."} 지금 마루가 만들어 주는 화면은 고른 공고를 지켜보는 앱만 받습니다.</p>
    </div></section>
  );
}

export function PublicFront() {
  const [state, setState] = useState<Load<Head>>({ kind: "loading" });
  const latest = useRef(0);
  const load = useCallback(async (q?: string) => {
    const at = query();
    if (!at.app) return setState({ kind: "error", note: "주소에 앱이 없습니다. 받은 앱 주소를 통째로 엽니다." });
    if (!API) return setState({ kind: "error", note: "백엔드 주소가 아직 없어 앱 화면을 열 수 없습니다." });
    if (q !== undefined) setQuery(at.app, q);
    const mine = ++latest.current;
    const search = q ?? at.q;
    try {
      const r = await fetch(apiUrl(`/api/apps/${encodeURIComponent(at.app)}/front${search ? `?${new URLSearchParams({ q: search })}` : ""}`),
        { cache: "no-store", referrerPolicy: "no-referrer" });
      const got = await readJson<Head>(r);
      if (mine !== latest.current) return;
      if ("grants" in got) { location.replace(apiUrl("/grants")); return; } // D 전까지 백엔드 화면
      setState(got);
    } catch {
      if (mine === latest.current) setState({ kind: "error", note: "백엔드에 닿지 않습니다. 잠시 뒤에 새로 고쳐 보세요." });
    }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const head = state.kind === "ready" ? state.data : null;
  const done = (token: string | null, elsewhere: number) => {
    const mine = token ?? stored();
    const extra: Record<string, string> = elsewhere ? { elsewhere: String(elsewhere) } : {};
    // 토큰을 # 뒤에 실어 옮긴다. 탭 저장소가 막혀도 방금 만든 링크를 잃지 않는다.
    if (mine) location.assign(myAppLink("", head!.app.id, mine, extra));
    else location.assign(`/me/a?${new URLSearchParams({ app: head!.app.id, ...extra })}`);
  };
  return (
    <Frame head={head}>
      {state.kind === "loading" && <p className="muted">불러오는 중입니다.</p>}
      {state.kind === "error" && <p className="flag error" role="alert">{state.note}</p>}
      {head && (head.watchable ? (
        <>
          <ol className="front-steps" aria-label="쓰는 법">
            <li><b>1</b>지켜볼 공고를 고릅니다</li>
            <li><b>2</b>내 링크가 생깁니다. 그 링크가 열쇠입니다</li>
            <li><b>3</b>고른 공고의 {head.field_labels.length ? head.field_labels.join(", ") : "내용"}이 바뀌면 알림함에 옵니다</li>
          </ol>
          <Picker head={head} mine={false} watching={new Set()} onSearch={(q) => void load(q)} onDone={done} onLost={() => undefined} />
        </>
      ) : <NotWatchable head={head} />)}
    </Frame>
  );
}

export function MyFront() {
  const [state, setState] = useState<Load<Mine>>({ kind: "loading" });
  const [link, setLink] = useState("");
  const [note, setNote] = useState("");
  const [elsewhere, setElsewhere] = useState(0);
  const [round, setRound] = useState(0);
  const latest = useRef(0);
  const load = useCallback(async (q?: string) => {
    const got = takeHashToken(location.hash);
    if (got.token) { store(got.token); history.replaceState(null, "", `${location.pathname}${location.search}${got.hash}`); }
    const at = query();
    if (!at.app) return setState({ kind: "error", note: "주소에 앱이 없습니다." });
    if (!API) return setState({ kind: "error", note: "백엔드 주소가 아직 없어 앱 화면을 열 수 없습니다." });
    const token = stored();
    if (!token) return setState({ kind: "token" });
    setLink(myAppLink(location.origin, at.app, token));
    if (q !== undefined) setQuery(at.app, q);
    const mine = ++latest.current;
    const search = q ?? at.q;
    try {
      const r = await apiGet(`/api/me/apps/${encodeURIComponent(at.app)}${search ? `?${new URLSearchParams({ q: search })}` : ""}`, token);
      if (r.status === 401) { store(null); if (mine === latest.current) setState({ kind: "token" }); return; }
      const out = await readJson<Mine>(r);
      if (mine !== latest.current) return;
      if ("grants" in out) { location.replace(apiUrl("/grants")); return; } // D 전까지 백엔드 화면
      setState(out);
    } catch {
      if (mine === latest.current) setState({ kind: "error", note: "백엔드에 닿지 않습니다. 잠시 뒤에 새로 고쳐 보세요." });
    }
  }, []);
  useEffect(() => {
    // 첫 지켜보기에서 건너뛴 수는 한 번만 알리고 주소에서 지운다(새로 고쳐도 다시 뜨지 않게)
    const at = query();
    setElsewhere(at.elsewhere);
    if (at.app && at.elsewhere) setQuery(at.app, at.q, {}, location.hash);
    void load();
  }, [load]);
  const d = state.kind === "ready" ? state.data : null;
  const copy = () => {
    const done = (ok: boolean) => setNote(ok ? "" : "복사하지 못했습니다. 칸을 눌러 직접 복사합니다.");
    if (!navigator.clipboard) return done(false);
    navigator.clipboard.writeText(link).then(() => done(true), () => done(false));
  };
  const unwatch = async (item: string) => {
    const token = stored();
    if (!token || !d) return;
    try {
      const r = await fetch(apiUrl(`/api/me/apps/${encodeURIComponent(d.app.id)}/watch/${encodeURIComponent(item)}`), {
        method: "DELETE", headers: { Authorization: `Bearer ${token}` }, cache: "no-store", referrerPolicy: "no-referrer" });
      if (r.status === 401) store(null);
      if (!r.ok && r.status !== 401) { setNote(((await r.json().catch(() => ({}))) as { error?: string }).error ?? "그만두지 못했습니다."); return; }
    } catch { setNote("백엔드에 닿지 않습니다."); return; }
    void load();
  };
  const paste = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const raw = String(new FormData(e.currentTarget).get("link") ?? "").trim();
    const at = raw.indexOf("#");
    const t = at >= 0 ? takeHashToken(raw.slice(at)).token : raw;
    if (t) { store(t); void load(); }
  };
  const fields = d?.field_labels.length ? d.field_labels.join(", ") : "내용";
  return (
    <Frame head={d} actions={d?.watchable ? <div className="band-actions"><a className="btn ghost" href="#pick-h">더 고르기</a></div> : undefined}>
      {state.kind === "loading" && <p className="muted">불러오는 중입니다.</p>}
      {state.kind === "error" && <p className="flag error" role="alert">{state.note}</p>}
      {state.kind === "token" && (
        <section className="panel token-card"><div className="pb">
          <p><strong>내 링크가 필요합니다.</strong> 북마크해 둔 내 링크를 열거나, 그 주소를 붙여 넣습니다.</p>
          <form onSubmit={paste}>
            <label className="sr" htmlFor="link">내 링크</label>
            <input id="link" name="link" type="password" autoComplete="off" required placeholder="내 링크" />
            <button type="submit">열기</button>
          </form>
        </div></section>
      )}
      {d && (
        <>
          <div className="key-note"><strong>아래 주소가 내 열쇠입니다.</strong> 북마크해 두세요. 다른 사람에게 보여 주지 말고, 잃으면 되찾을 수 없습니다.
            <div className="my-link">
              <label className="sr" htmlFor="my-link">내 링크</label>
              <input id="my-link" type="text" readOnly value={link} onFocus={(e) => e.currentTarget.select()} />
              <button type="button" className="ghost" onClick={copy}>복사</button>
            </div>
          </div>
          {elsewhere > 0 && <p className="warn">고른 것 가운데 {elsewhere}개는 다른 앱에서 이미 지켜보는 공고라 이 앱에 더하지 않았습니다.</p>}
          {note && <p className="warn" role="alert">{note}</p>}
          <div className="cols">
            <section className="panel" aria-labelledby="inbox-h">
              <div className="ph"><h2 id="inbox-h">알림함</h2></div>
              {d.alerts.length ? (
                <ul className="items">{d.alerts.map((a) => (
                  <li className="item info" key={a.id}>
                    <span className="what"><span className="kind info">{kst(a.sent_at)}</span><span className="text">{a.message}</span>
                      {a.status === "corrected" && <small>뒤에 바로잡은 알림이 있습니다.</small>}</span>
                    <span className="go" />
                  </li>
                ))}</ul>
              ) : <div className="pb"><p className="muted">아직 온 알림이 없습니다. 지켜보는 공고의 {fields}이 바뀌면 여기에 옵니다.</p></div>}
            </section>
            <div className="rail">
              <section className="panel" aria-labelledby="mine-h">
                <div className="ph"><h2 id="mine-h">지켜보는 공고</h2><span className="pill info">{d.mine.length}개</span></div>
                {d.mine.length ? (
                  <ul className="watch-list">{d.mine.map((m) => (
                    <li key={m.item_id}><span><strong>{m.title}</strong>{m.org && <span className="muted">{m.org}</span>}</span>
                      {d.watchable && <button className="ghost" type="button" onClick={() => void unwatch(m.item_id)}>그만두기</button>}</li>
                  ))}</ul>
                ) : <div className="pb"><p className="muted">지켜보는 공고가 없습니다. 아래에서 고릅니다.</p></div>}
              </section>
            </div>
          </div>
          {d.watchable ? <Picker key={round} head={d} mine watching={new Set(d.mine.map((m) => m.item_id))} onSearch={(q) => void load(q)}
            onDone={(_, skipped) => { setElsewhere(skipped); setRound((n) => n + 1); void load(); }}
            onLost={() => { store(null); setState({ kind: "token" }); }} />
            : <NotWatchable head={d} />}
          <p className="muted">이 링크로 남긴 것(지켜보기, 알림)을 모두 지우려면 <a href="/me/delete">내 정보 지우기</a>.</p>
        </>
      )}
    </Frame>
  );
}
