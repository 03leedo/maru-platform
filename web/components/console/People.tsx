"use client";

// 내가 맡은 사람(/console/manage, 초대 만들기)과 내 관리자(/console/managers, 끊기),
// 초대 받기(/invite#code=...).
import { useEffect, useState, type FormEvent } from "react";
import { inviteCode, inviteLink } from "../../lib/console.ts";
import type { Manage, Managers } from "../../lib/console-types.ts";
import { tokenFrom } from "../../lib/hash.ts";
import { API, apiUrl, store, stored } from "../../lib/session.ts";
import { takeToken } from "../grants/Frame.tsx";
import { Act, useSend } from "./Act.tsx";
import { BandHead, ConsolePage, Shell } from "./Shell.tsx";

const day = (iso: string | null) => (iso ? iso.slice(0, 10) : "");

function Invite({ label }: { label: string }) {
  const [link, setLink] = useState<{ url: string; days: number } | null>(null);
  return (
    <>
      <p className="muted">구독자에게는 운영자가 확인한 이름 「{label}」으로 보입니다.</p>
      {link ? (
        <p className="note">초대 링크: <code>{link.url}</code> · {link.days}일 동안 여러 사람이 받을 수 있습니다. 이 화면을 벗어나면 다시 볼 수 없습니다.</p>
      ) : (
        <Act path="/api/console/manage/invite" label="초대 링크 만들기"
          done={(sent) => sent.ok && setLink({ url: inviteLink(location.origin, String(sent.body.code)), days: Number(sent.body.days) })} />
      )}
    </>
  );
}

export function ConsoleManage() {
  return <ConsolePage<Manage> where="manage" title="내가 맡은 사람" path="/api/console/manage"
    ready={(d) => ({
      band: <BandHead title="내가 맡은 사람" sub="초대를 받아들인 사람의 정보만, 그 사람이 동의한 만큼 보입니다. 볼 때마다 기록이 남고, 그 사람이 언제든 끊을 수 있습니다." />,
      body: (
        <>
          {d.label ? <Invite label={d.label} />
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
    ready={(d, reload) => ({
      band: <BandHead title="내 관리자" sub="내 정보를 맡긴 곳입니다. 끊으면 바로 볼 수 없게 됩니다." />,
      body: (
        <>
          {!d.links.length && <p className="muted">내 정보를 맡긴 곳이 없습니다.</p>}
          {d.links.map((l) => (
            <article className="panel" key={`${l.app_id}/${l.manager_id}`}><div className="pb">
              <p><strong>{l.label}</strong> <span className="muted">{day(l.since)}부터, 앱 <code>{l.app_id}</code></span></p>
              <Act path={`/api/console/managers/${encodeURIComponent(l.app_id)}/${encodeURIComponent(l.manager_id)}/revoke`}
                label="끊기(바로 볼 수 없게 됩니다)" ask={`「${l.label}」을 끊을까요? 바로 내 정보를 볼 수 없게 됩니다.`} done={reload} />
            </div></article>
          ))}
        </>
      ),
    })} />;
}

type Seen = { kind: "loading" } | { kind: "gone"; note: string } | { kind: "ready"; code: string; label: string };

export function InvitePage() {
  const [seen, setSeen] = useState<Seen>({ kind: "loading" });
  const [token, setToken] = useState<string | null>(null);
  const { busy, note, send } = useSend();
  useEffect(() => {
    setToken(takeToken()); // 옛 주소(/p/<토큰>/invite/<코드>)에서 넘어오면 # 뒤에 토큰도 있다
    const code = inviteCode(location.hash);
    if (!API || !code) { setSeen({ kind: "gone", note: API ? "주소에 초대가 없습니다. 받은 초대 링크를 통째로 엽니다." : "백엔드 주소가 아직 없어 초대를 열 수 없습니다." }); return; }
    // 초대 토큰은 경로가 아니라 본문으로 보낸다(백엔드 접근 기록에 남지 않게)
    fetch(apiUrl("/api/invites/peek"), { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }), cache: "no-store", referrerPolicy: "no-referrer" })
      .then(async (r) => setSeen(r.ok ? { kind: "ready", code, label: String(((await r.json()) as { label: string }).label) }
        : { kind: "gone", note: r.status === 429 ? "잠시 뒤에 다시 엽니다." : "없거나 기한이 지난 초대입니다." }))
      .catch(() => setSeen({ kind: "gone", note: "백엔드에 닿지 않습니다. 잠시 뒤에 다시 엽니다." }));
  }, []);
  const accept = async () => {
    if (seen.kind !== "ready") return;
    const out = await send("/api/invites/accept", { code: seen.code });
    if (out.ok) location.assign("/console/managers");
    else if (out.status === 401) setToken(null); // 링크를 다시 붙여 넣게 한다
  };
  const paste = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const t = tokenFrom(String(new FormData(e.currentTarget).get("link") ?? ""));
    if (t) { store(t); setToken(t); }
  };
  return (
    <Shell where="managers" nav={null} band={<BandHead title="초대 받기" />}>
      {seen.kind === "loading" && <p className="muted">불러오는 중입니다.</p>}
      {seen.kind === "gone" && <p className="flag error" role="alert">{seen.note}</p>}
      {seen.kind === "ready" && (
        <section className="panel token-card"><div className="pb">
          <p><strong>「{seen.label}」</strong>이 내 지원사업 정보를 맡아 보겠다고 초대했습니다. 이름은 운영자가 확인한 것입니다.</p>
          <p className="muted">받아들이면 이 기관이 내 조건과 자격 요약을 봅니다. 볼 때마다 기록이 남고, 내 관리자 화면에서 언제든 끊을 수 있습니다.</p>
          {token ? (
            <p><button type="button" disabled={busy} onClick={accept}>받아들이기</button>{note && <span className="warn" role="alert"> {note}</span>}</p>
          ) : (
            <form onSubmit={paste}>
              <label className="sr" htmlFor="link">내 링크</label>
              <input id="link" name="link" type="password" autoComplete="off" required placeholder="내 지원사업 링크" />
              <button type="submit">내 링크로 열기</button>
            </form>
          )}
        </div></section>
      )}
    </Shell>
  );
}
