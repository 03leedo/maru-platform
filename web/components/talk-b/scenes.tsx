// 발표 B판(설계 2026-12-08-talk-demo-design.md 5장 B판). 바람마켓 하나를 따라가고, 러너로 끝을 맺는다.
// 장마다 할 수 있는 동작은 무대 위 버튼(choices)뿐이다. 실제 화면은 눌리지 않게 막고, 버튼으로만 바꾼다.
// 콘솔 데이터는 슬라이드 안에 그린다(데모 링크 없이 어느 컴퓨터에서나 같다). 떠 온 값은 data.ts에 있다.
import type { ReactNode } from "react";
import { Wrap } from "../talk/scenes.tsx";
import { Behind, Does, Manage, MANAGE, Register, STEP_NAMES } from "./parts.tsx";
import { DATA } from "./data.ts";
import { LiveFrame, LiveSearch } from "./Live.tsx";

export type SceneB = {
  id: string; short: string; title: string; say: ReactNode;
  choices?: string[];             // 무대 위 버튼. 키보드 1, 2, 3…으로도 고른다
  stage: (choice: number) => ReactNode;
};

const Cover = (
  <div className="tk-cover">
    <p className="tk-cover-name">마루</p>
    <p className="tk-cover-line">RAG와 에이전트에 드는 일을 맡는 플랫폼</p>
    <p className="tk-cover-sub">문서를 모으고, 근거와 함께 찾고, 바뀐 곳만 다시 읽는 일을 마루가 맡습니다. 서비스는 설정 한 장만 적습니다.</p>
    <ul className="tk-cover-apps two" aria-label="오늘 보일 예시">
      <li><b>바람마켓 고객센터</b>오늘 처음부터 끝까지 따라갈 서비스(가상 쇼핑몰)</li>
      <li><b>가람테크 사내 문서</b>민감한 문서는 회사 노트북 안에서(가상 회사)</li>
    </ul>
  </div>
);

const Problem = (
  <div className="tk-problem">
    <div className="tk-pipes">
      {["쇼핑몰 고객센터", "사내 문서 도우미", "그다음 서비스"].map((s) => (
        <div key={s} className="tk-pipe">
          <b>{s}</b>
          {["수집", "파싱", "조각 나누기", "임베딩", "검색", "바뀐 곳 찾기", "승인·기록"].map((p) => <span key={p}>{p}</span>)}
        </div>
      ))}
    </div>
    <p className="tk-arrow" aria-hidden="true">↓</p>
    <div className="tk-one">
      <b>마루</b>
      <span>자료 넣기</span><span>근거와 찾기</span><span>바뀐 곳만</span><span>승인·기록</span>
      <em>서비스는 설정 한 장</em>
    </div>
  </div>
);

function Terms({ after }: { after: boolean }) {
  const t = DATA.terms;
  const moved = t.rows.filter((r) => r.kind !== "same");
  return (
    <div className="tb-terms">
      <div className="tb-terms-head">
        <p><b>이용약관</b> {after ? `1판 ${t.v1}조 → 2판 ${t.v2}조` : `1판 ${t.v1}조`}</p>
        {after
          ? <p className="tb-badge">다시 읽은 조항 {moved.length}개 · 그대로 둔 조항 {t.rows.length - moved.length}개</p>
          : <p className="tb-badge quiet">2판을 올리면 조항마다 전후를 맞춥니다</p>}
      </div>
      <ul>
        {(after ? [...moved, ...t.rows.filter((r) => r.kind === "same")] : t.rows).map((r) => {
          const kind = after ? r.kind : (r.kind === "added" ? null : "same");
          if (!kind) return null;
          return (
            <li key={r.id} className={`tb-row ${kind}`}>
              <b>{r.title}</b>
              {kind === "changed" && <p><del>{r.before}</del><ins>{r.after}</ins></p>}
              {kind === "added" && <p><ins>{r.after}</ins></p>}
              {kind === "same" && <p>{after ? "그대로" : r.before}</p>}
              {after && kind !== "same" && <small>{kind === "added" ? "새 조항" : "고침"}</small>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

const RUNNER_PAGES = ["q-1", "q-2", "q-3", "q-4", "change-1"];

function Runner({ n }: { n: number }) {
  return (
    <div className="tb-runner">
      <figure className="tb-laptop">
        <figcaption>노트북 화면(발표 전에 떠 온 것) · 이 화면과 문서는 노트북 밖으로 나가지 않습니다</figcaption>
        <LiveFrame src={`/talk/runner/${RUNNER_PAGES[n]}.html`} probe="/talk/runner/index.html" title="노트북의 러너 화면(떠 온 것)"
          fallback={<img className="tk-shot" src="/talk/shots/runner.png" alt="노트북의 러너 화면 캡처본" />} />
      </figure>
      <aside className="tb-server">
        <p className="tb-server-h">마루 서버가 받은 것</p>
        <dl>
          <div><dt>러너</dt><dd>발표 노트북 · 방금 보고</dd></div>
          <div><dt>지금 색인</dt><dd>문서 24개, 조각 105개</dd></div>
          <div><dt>최근 판 바뀜</dt><dd>판 2: 더함 1, 고침 2, 뺌 0</dd></div>
        </dl>
        <p className="tb-server-no">문서 본문, 파일 이름, 질문은<br /><b>서버에 오지 않습니다.</b></p>
        <p className="tb-note">실제 콘솔에 들어온 보고(2026-12-09)를 옮겨 그렸습니다.</p>
      </aside>
    </div>
  );
}

const SEARCH_Q = DATA.searches.map((s) => s.q);

export const SCENES_B: SceneB[] = [
  {
    id: "cover", short: "마루", title: "마루를 소개합니다",
    say: <ul><li>RAG를 쓰는 서비스가 매번 다시 만드는 부품을 맡는 플랫폼입니다.</li>
      <li>오늘은 마루가 무엇을 대신해 주는지 보고, 가상 쇼핑몰 하나를 등록해서 쓰고 관리하는 데까지 따라갑니다.</li></ul>,
    stage: () => <div className="tk-static">{Cover}</div>,
  },
  {
    id: "problem", short: "문제", title: "서비스마다 같은 부품을 새로 짭니다",
    say: <ul><li>고객센터 검색이든 사내 문서 검색이든 수집, 파싱, 검색, 바뀐 곳 찾기를 매번 다시 만듭니다.</li>
      <li>에이전트는 세션이 끝나면 사라져서, 늘 지켜보고 지난 판을 들고 있지 못합니다.</li>
      <li>마루가 이 부품과 공통 기능을 대신 맡습니다.</li></ul>,
    stage: () => <div className="tk-static">{Problem}</div>,
  },
  {
    id: "does", short: "맡는 것", title: "마루가 대신해 주는 것",
    say: <ul><li>RAG에 드는 부품: 자료 모으기, 파싱, 조각과 임베딩, 근거 붙은 검색, 바뀐 곳 찾기.</li>
      <li>어느 서비스에나 드는 공통 기능: 승인함, 실행 기록, LLM 예산, 알림, 대시보드, MCP.</li>
      <li>서비스를 만드는 사람은 설정 한 장만 적습니다.</li></ul>,
    stage: () => <div className="tk-static">{Does}</div>,
  },
  {
    id: "register", short: "앱 등록", title: "앱 등록은 네 단계입니다",
    say: <ul><li>자료를 넣고, 설정 한 장을 쓰고, 미리 돌려 보고, 승인해서 켭니다.</li>
      <li>설정은 에이전트가 대신 써도 됩니다. 켜는 건 사람입니다.</li></ul>,
    choices: STEP_NAMES,
    stage: (n) => <div className="tk-static top"><Register n={n} /></div>,
  },
  {
    id: "use", short: "앱 쓰기", title: "켠 앱을 실제로 써 봅니다",
    say: <ul><li>바람마켓 고객센터(가상)는 서버가 없는 정적 웹사이트입니다. 검색창 하나만 짜고 나머지는 마루를 부릅니다.</li>
      <li>고객이 물으면 근거와 함께 답이 옵니다. 오른쪽은 그 답 뒤에서 마루가 한 일입니다.</li></ul>,
    choices: SEARCH_Q,
    stage: (n) => <div className="tb-use"><LiveSearch q={SEARCH_Q[n]} />{Behind}</div>,
  },
  {
    id: "change", short: "바뀜", title: "약관이 바뀌면 바뀐 곳만 다시 읽습니다",
    say: <ul><li>바람마켓이 약관 2판을 올립니다. 반품 기한이 늘고, 적립금 기한이 줄고, 조항이 하나 늡니다.</li>
      <li>마루는 조항마다 전후를 맞춰 바뀐 3개만 다시 읽습니다. 나머지 10개는 손대지 않습니다.</li></ul>,
    choices: ["1판", "2판 올리기"],
    stage: (n) => <div className="tk-static top"><Terms after={n === 1} /></div>,
  },
  {
    id: "manage", short: "관리", title: "켠 앱은 콘솔에서 관리합니다",
    say: <ul><li>앱마다 보고 싶은 블록을 골라 대시보드로 봅니다.</li>
      <li>수집이 멈추거나 예산이 차면 먼저 알려 주고, 에이전트가 한 일은 승인함과 기록에 남습니다.</li></ul>,
    choices: MANAGE,
    stage: (n) => <div className="tk-static top"><Manage n={n} /></div>,
  },
  {
    id: "runner", short: "러너", title: "민감한 문서는 노트북 밖으로 나가지 않습니다",
    say: <ul><li>가상 회사 가람테크의 계약서와 규정을 회사 노트북의 러너가 지킵니다.</li>
      <li>색인, 뜻으로 찾기, 판 비교가 모두 노트북 안에서 일어납니다.</li>
      <li>마루 서버에는 개수만 갑니다. 본문은 모릅니다.</li></ul>,
    choices: ["A사 계약 해지 조건", "부품 불량이면", "사무실 일찍 빼면", "택배 중 파손", "계약서 2판 비교"],
    stage: (n) => <Runner n={n} />,
  },
  {
    id: "wrap", short: "정리", title: "부품은 마루가, 서비스는 설정 한 장",
    say: <ul><li>지금 되는 것과 다음에 할 것, 하지 않는 일을 나눠 둡니다.</li>
      <li>민감한 자료를 마루에 맡기는 길과 개인정보 단계는 다음 일입니다.</li></ul>,
    stage: () => <div className="tk-static">{Wrap}</div>,
  },
];
