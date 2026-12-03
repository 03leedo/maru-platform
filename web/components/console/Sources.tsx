"use client";

// 출처(/console/sources): 내 앱이 읽는 곳, 내 파일 출처에 새 판 올리기·거두기.
import { useRef, type FormEvent } from "react";
import { kst } from "../../lib/console.ts";
import type { Sources } from "../../lib/console-types.ts";
import { Act, useSend } from "./Act.tsx";
import { GridTile, Strip, Tile, stripLabel } from "./Parts.tsx";
import { BandHead, ConsolePage } from "./Shell.tsx";

const appLink = (id: string) => `/console/app?app=${encodeURIComponent(id)}`;

function band(d: Sources) {
  const held = [...d.platform, ...d.sources].reduce((n, r) => n + r.held.length, 0);
  return (
    <>
      <BandHead title="출처" sub="내 앱이 읽는 곳입니다. 수집과 원문 맞추기는 출처마다 한 번 하고, 여러 앱이 나눠 씁니다." />
      <div className="band-tiles">
        <Tile color="info" icon="source" label="읽는 플랫폼 출처" value={d.platform.length} unit="곳" />
        <Tile color={held ? "block" : "ok"} icon="key" label="붙잡은 키" value={held} unit="개"
          sub={held ? "운영자가 확인하면 풀립니다" : "형식이 바뀐 키가 없습니다"} />
        <Tile color="info" icon="apps" label="내 출처" value={d.sources.length} unit="곳" sub="파일 올리기와 게시판" />
        <GridTile grid={d.grid} label="지난 7일 수집" />
      </div>
    </>
  );
}

function Upload({ id, maxMb, reload }: { id: string; maxMb: number; reload: () => void }) {
  const { busy, note, send } = useSend();
  const file = useRef<HTMLInputElement>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const f = file.current?.files?.[0];
    if (!f) return;
    const form = new FormData();
    form.set("file", f);
    const out = await send(`/api/console/sources/${encodeURIComponent(id)}/drop`, form);
    if (out.ok || out.status === 401) reload(); // 401이면 토큰 칸으로
  };
  return (
    <form className="upload" onSubmit={submit}>
      <input ref={file} type="file" name="file" accept=".csv,.json,.txt" required aria-label="올릴 파일" />
      <button type="submit" disabled={busy}>{busy ? "올리는 중" : "새 판 올리기"}</button>
      <span className="muted">CSV·JSON, {maxMb}MB까지</span>
      {note && <p className="warn" role="alert">{note}</p>}
    </form>
  );
}

function body(d: Sources, reload: () => void) {
  return (
    <>
      <h2>내 앱이 읽는 플랫폼 출처</h2>
      {d.platform.length ? (
        <>
          <div className="table-wrap"><table>
            <thead><tr><th>출처</th><th>종류</th><th>읽는 앱과 키</th><th>붙잡은 키</th></tr></thead>
            <tbody>{d.platform.map((s) => (
              <tr key={s.id}>
                <td>{s.title}<span className="id">{s.id}</span>{s.cells && <Strip cells={s.cells} label={stripLabel(s.title, s.cells)} />}</td>
                <td>{s.kind}</td>
                <td>{s.readers.map((r) => <p key={r.app_id}><a href={appLink(r.app_id)}>{r.title}</a><br />{r.read.map((k) => <code key={k}>{k} </code>)}</p>)}</td>
                <td>{s.held.length ? s.held.map((h) => <p className="held" key={h.key}><code>{h.key}</code> {h.kind_name}<br /><span className="muted">비교 {h.compared}개 중 {h.changed}개</span></p>)
                  : <span className="muted">없음</span>}</td>
              </tr>
            ))}</tbody>
          </table></div>
          {d.platform.some((s) => s.held.length) && <p className="warn">붙잡은 키는 형식이 바뀐 것으로 보여 변경으로 넘기지 않고 있습니다. 운영자가 확인하면 풀립니다.</p>}
        </>
      ) : <p className="muted">내 앱이 읽는 플랫폼 출처가 없습니다. 앱을 만들면 그 앱이 읽는 출처가 여기에 보입니다.</p>}

      <h2>내 출처</h2>
      {!d.sources.length && <p>내가 등록한 출처가 없습니다. 출처 등록은 에이전트가 제안하고 승인함에서 확인합니다.</p>}
      <ul className="app-list">
        {d.sources.map((s) => (
          <li key={s.id}>
            <div className="app-head"><h3>{s.title}</h3><span className="id">{s.id}</span>
              <span className="muted">{s.kind === "file_drop" ? "파일 올리기" : s.kind === "html_list" ? "게시판" : "피드"}</span></div>
            {s.held.map((h) => <p className="warn" key={h.key}><code>{h.key}</code> 값이 {h.kind_name}(비교 {h.compared}개 중 {h.changed}개). 형식이 바뀐 것으로 보여 변경으로 넘기지 않고 있습니다.</p>)}
            {s.cells && <p><Strip cells={s.cells} label={stripLabel(s.title, s.cells)} /></p>}
            {s.readers.length > 0 && <p className="muted">읽는 앱: {s.readers.map((r, i) => <span key={r.app_id}>{i > 0 && ", "}<a href={appLink(r.app_id)}>{r.title}</a></span>)}</p>}
            {s.kind === "file_drop" && (
              <>
                <p>「{s.item.id}」 칸으로 줄을 가리키고 「{s.item.title}」 칸을 제목으로 씁니다. 새 판을 올리면 다음 수집에서 바뀐 줄, 새 줄, 빠진 줄을 찾습니다.</p>
                <p className="warn">공고 목록용입니다. 개인정보가 든 파일은 올리지 마세요. 올린 줄은 수집한 공고처럼 보관되어, 내 정보를 지워도 파일만 지워지고 이미 받은 줄은 남습니다.</p>
                <Upload id={s.id} maxMb={d.max_mb} reload={reload} />
                {s.drops.length ? (
                  <div className="table-wrap"><table>
                    <thead><tr><th>판</th><th>파일</th><th>줄</th><th>올린 때</th><th /></tr></thead>
                    <tbody>{s.drops.map((x) => <tr key={x.id}><td>판 {x.seq}</td><td>{x.filename}</td><td>{x.rows}</td><td>{kst(x.uploaded_at)}</td>
                      <td>{x.withdrawn ? <span className="muted">거둠</span>
                        : <Act path={`/api/console/sources/drops/${encodeURIComponent(x.id)}/withdraw`} label="거두기" ghost done={reload} />}</td></tr>)}</tbody>
                  </table></div>
                ) : <p className="muted">아직 올린 판이 없습니다.</p>}
              </>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

export function ConsoleSources() {
  return <ConsolePage<Sources> where="sources" title="출처" path="/api/console/sources"
    ready={(d, reload) => ({ band: band(d), body: body(d, reload) })} />;
}
