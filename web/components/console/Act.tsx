"use client";

// 쓰기 단추. 누르면 보내고, 되면 화면을 다시 불러오고, 안 되면 백엔드가 준 이유를 단추 옆에 보인다.
import { useState, type ReactNode } from "react";
import { apiSend, store, stored, type Sent } from "../../lib/session.ts";

export function useSend() {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const send = async (path: string, body: Record<string, unknown> | FormData = {},
    method: "POST" | "DELETE" = "POST"): Promise<Sent> => {
    const token = stored();
    if (!token) {
      const out: Sent = { ok: false, status: 401, note: "내 링크가 이 탭에 없습니다. 콘솔에서 다시 붙여 넣습니다." };
      setNote(out.note);
      return out;
    }
    setBusy(true);
    setNote("");
    const out = await apiSend(path, token, body, method);
    setBusy(false);
    if (!out.ok && out.status === 401) store(null); // 틀린·지난 토큰은 버려 다시 붙여 넣게 한다
    if (!out.ok) setNote(out.note);
    return out;
  };
  return { busy, note, send };
}

export function Act({ path, body, label, ghost = false, ask, done, children, method = "POST" }: {
  path: string; body?: Record<string, unknown>; label: string; ghost?: boolean;
  ask?: string; done: (sent: Sent) => void; children?: ReactNode; method?: "POST" | "DELETE";
}) {
  const { busy, note, send } = useSend();
  const click = async () => {
    if (ask && !window.confirm(ask)) return;
    const out = await send(path, body ?? {}, method);
    if (out.ok || out.status === 401) done(out); // 401이면 다시 불러 토큰 칸을 보인다
  };
  return (
    <span className="act">
      <button type="button" className={ghost ? "ghost" : undefined} disabled={busy} onClick={click}>{busy ? "보내는 중" : label}</button>
      {children}
      {note && <span className="warn" role="alert"> {note}</span>}
    </span>
  );
}
