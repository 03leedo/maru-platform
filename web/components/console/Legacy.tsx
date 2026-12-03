"use client";

// 아직 옮기지 않은 화면으로 가는 다리. 옛 백엔드 화면(/p/<토큰>/...)을 누를 때만 연다.
// 옛 화면은 토큰이 주소 경로에 있어 지금과 같은 방식이다. 화면을 옮기면 이 다리를 지운다.
import { useEffect, useState } from "react";
import { API, apiUrl, stored } from "../../lib/session.ts";
import { BandHead, Shell, type Where } from "./Shell.tsx";

export function Legacy({ where, title, rest, what }: { where: Where; title: string; rest: string; what: string }) {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  useEffect(() => { setToken(stored()); }, []);
  const open = () => {
    if (token) location.assign(apiUrl(`/p/${encodeURIComponent(token)}${rest}`));
  };
  return (
    <Shell where={where} nav={null} band={<BandHead title={title} />}>
      <section className="panel token-card"><div className="pb">
        <p><strong>{what}은 아직 옛 화면에 있습니다.</strong></p>
        {!API ? <p className="muted">백엔드 주소가 아직 없어 열 수 없습니다.</p>
          : token ? <p><button type="button" onClick={open}>옛 화면에서 열기</button></p>
          : token === null && <p className="muted"><a href="/console">콘솔</a>에서 내 링크를 먼저 붙여 넣습니다.</p>}
      </div></section>
    </Shell>
  );
}
