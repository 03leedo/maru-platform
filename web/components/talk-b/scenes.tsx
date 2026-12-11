// 발표 B판(설계 2026-12-08-talk-demo-design.md 5장 B판). 바람마켓 하나를 따라가고, 러너로 끝을 맺는다.
// 장마다 할 수 있는 동작은 무대 위 버튼(choices)뿐이다. 실제 화면은 눌리지 않게 막고, 버튼으로만 바꾼다.
// 콘솔 데이터는 슬라이드 안에 그린다(데모 링크 없이 어느 컴퓨터에서나 같다). 떠 온 값은 data.ts에 있다.
import type { ReactNode } from "react";
import { Behind, Register, RunnerHow, STEP_NAMES, Teams, Wrap3 } from "./parts.tsx";
import { APPROVALS_AFTER, APPROVALS_BEFORE, DASH_GUIDE, DASH_GUIDE2, GUIDE } from "./captures.ts";
import { ConsoleView, RealConsole, RealDashboard, ShopDrawn } from "./Drawn.tsx";
import { DATA } from "./data.ts";
import { LiveFrame } from "./Live.tsx";
import { DataSection, DetailsSection, DontSection } from "../home/Sections.tsx";

export type SceneB = {
  id: string; short: string; title: string; say: ReactNode;
  choices?: string[];             // 무대 위 버튼. 키보드 1, 2, 3…으로도 고른다
  stage: (choice: number) => ReactNode;
};

const Cover = (
  <div className="tk-cover">
    <p className="tk-cover-name">마루</p>
    <p className="tk-cover-line">에이전트 서비스의 공통 세팅을 맡는 플랫폼</p>
    <p className="tk-cover-sub">자료 연결, 검색, 사람 승인, 실행 기록, LLM 예산, 알림, 민감 자료 처리. 서비스마다 하는 이 세팅을 고르기만 하면 됩니다.</p>
    <ul className="tk-cover-apps two" aria-label="오늘 보일 예시">
      <li><b>바람마켓 고객센터</b>오늘 처음부터 끝까지 따라갈 서비스(가상 쇼핑몰)</li>
      <li><b>가람테크 사내 문서</b>민감한 문서는 사내 PC 안에서(가상 회사)</li>
    </ul>
  </div>
);

const Problem = (
  <div className="tk-problem">
    <div className="tk-pipes">
      {["고객센터 에이전트", "사내 문서 에이전트", "그다음 에이전트"].map((s) => (
        <div key={s} className="tk-pipe">
          <b>{s}</b>
          {["자료 연결", "검색(RAG)", "사람 승인", "실행 기록", "LLM 예산", "알림", "민감 자료"].map((p) => <span key={p}>{p}</span>)}
        </div>
      ))}
    </div>
    <p className="tk-arrow" aria-hidden="true">↓</p>
    <div className="tk-one">
      <b>마루</b>
      <span>고르기</span><span>설정 한 장</span><span>미리 보기</span><span>승인해 켜기</span>
      <em>공통 세팅은 마루가</em>
    </div>
    <div className="tb-vs">
      <p><b>직접 짜면</b>수집기, 파서, 조각·임베딩, 검색 API, 사이트 허락·한도, 판 비교, 알림, 승인 화면, 실행 기록, 예산을 짜고 서버에서 계속 돌림</p>
      <p className="m"><b>마루로 바람마켓</b>설정 103줄(JSON, 에이전트가 씀) + 사이트에서 마루를 부르는 코드 2줄</p>
      <p className="m"><b>공공데이터도</b>기업마당·K-스타트업은 출처 목록에서 고르기만(API 클라이언트를 짜지 않음)</p>
    </div>
  </div>
);

function Terms({ after }: { after: boolean }) {
  const t = GUIDE;
  const moved = t.rows.filter((r) => r.kind !== "same");
  return (
    <div className="tb-terms">
      <div className="tb-terms-head">
        <p><b>(가상) 바람마켓 상담원 지침</b> {after ? `1판 ${t.v1}줄 → 2판 ${t.v2}줄` : `1판 ${t.v1}줄`}</p>
        {after
          ? <p className="tb-badge">바뀐 줄 {moved.length}개만 다시 읽음 · 그대로 둔 줄 {t.rows.length - moved.length}개</p>
          : <p className="tb-badge quiet">2판을 올리면 줄마다 전후를 맞춥니다</p>}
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

const RUNNER_PAGES = ["q-1", "q-2", "q-4", "change-1"];

function Runner({ n }: { n: number }) {
  if (n >= RUNNER_PAGES.length) return <ConsoleView path="/console/app?app=company-docs#runners" focus="runners"><RealConsole page="app" app="company-docs" /></ConsoleView>;
  return (
    <div className="tb-runner">
      <figure className="tb-laptop">
        <figcaption>사내 PC의 러너 화면(발표 전에 떠 온 것) · 이 화면과 문서는 회사 밖으로 나가지 않습니다</figcaption>
        <LiveFrame src={`/talk/runner/${RUNNER_PAGES[n]}.html`} probe="/talk/runner/index.html" title="사내 PC의 러너 화면(떠 온 것)"
          fallback={<img className="tk-shot" src="/talk/shots/runner.png" alt="사내 PC의 러너 화면 캡처본" />} />
      </figure>
      <aside className="tb-server">
        <p className="tb-server-h">마루 서버가 받은 것</p>
        <dl>
          <div><dt>러너</dt><dd>가람테크 사내 PC · 방금 보고</dd></div>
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

const SEARCH = DATA.searches;
// 콘솔 장: 실제 콘솔 화면을 차례로 누르며 따라간다. hot은 다음에 누를 곳.
const CONSOLE: { label: string; view: () => ReactNode }[] = [
  { label: "승인함", view: () => <ConsoleView path="/console/approvals" html={APPROVALS_BEFORE} hot=".decide button:not(.ghost)" /> },
  { label: "승인 누름", view: () => <ConsoleView path="/console/approvals" html={APPROVALS_AFTER} hot='a[href="/console/apps"]' /> },
  { label: "내 앱", view: () => <ConsoleView path="/console/apps" hot=".app-grid > .app-card:nth-child(3)"><RealConsole page="apps" /></ConsoleView> },
  { label: "앱 화면", view: () => <ConsoleView path="/console/app?app=shop-guide" hot='.band a[href*="dashboard"]'><RealConsole page="app" app="shop-guide" /></ConsoleView> },
  { label: "대시보드", view: () => <ConsoleView path="/dashboard#app=shop-guide"><RealDashboard data={DASH_GUIDE} /></ConsoleView> },
  { label: "안전장치", view: () => <ConsoleView path="/#details"><div className="intro tb-home"><DetailsSection /><DontSection /></div></ConsoleView> },
];

export const SCENES_B: SceneB[] = [
  {
    id: "cover", short: "마루", title: "마루를 소개합니다",
    say: <ul><li>마루는 에이전트 서비스를 만들 때 매번 하는 공통 세팅을 맡는 플랫폼입니다.</li>
      <li>오늘은 에이전트에게 앱을 하나 만들게 하고, 그 앱이 실제 사이트에서 도는 것까지 따라갑니다.</li></ul>,
    stage: () => <div className="tk-static">{Cover}</div>,
  },
  {
    id: "problem", short: "문제", title: "에이전트 서비스마다 같은 세팅을 다시 합니다",
    say: <ul><li>에이전트 서비스를 만들면 자료 연결, 검색, 사람 승인, 실행 기록, 예산, 알림, 민감 자료 처리를 매번 다시 짭니다.</li>
      <li>RAG는 그 가운데 한 칸입니다.</li>
      <li>마루가 이 칸들을 맡으면, 만드는 사람은 에이전트의 핵심 기능만 설계하면 됩니다.</li></ul>,
    stage: () => <div className="tk-static">{Problem}</div>,
  },
  {
    id: "agent", short: "앱 만들기", title: "에이전트에게 말하면 앱이 생깁니다",
    say: <ul><li>어젯밤 운영 마루에 에이전트를 붙여 실제로 앱을 하나 만들었습니다.</li>
      <li>에이전트는 MCP 도구로 자료를 읽고, 설정을 쓰고, 검사합니다.</li>
      <li>출처 등록과 앱 켜기는 에이전트가 요청만 하고, 사람이 승인합니다.</li></ul>,
    choices: STEP_NAMES,
    stage: (n) => <div className="tk-static top"><Register n={n} /></div>,
  },
  {
    id: "console", short: "콘솔", title: "사람은 콘솔에서 확인하고 승인합니다",
    say: <ul><li>에이전트가 올린 요청은 앱 주인의 승인함에 카드로 옵니다.</li>
      <li>무엇을, 어느 앱에, 어떤 에이전트가 요청했는지, 그 에이전트가 무슨 글을 봤는지가 나옵니다.</li>
      <li>승인해도 보류 시간 동안은 취소할 수 있고, 취소한 것도 기록에 남습니다.</li>
      <li>보류가 끝나면 앱이 켜지고, 앱 화면과 대시보드가 바로 생깁니다.</li></ul>,
    choices: CONSOLE.map((c) => c.label),
    stage: (n) => CONSOLE[n].view(),
  },
  {
    id: "use", short: "실제 사이트", title: "사이트는 화면과 자료만 준비했습니다",
    say: <ul><li>바람마켓 고객센터(가상)는 서버 없는 정적 웹사이트입니다. 화면과 FAQ·약관 자료만 준비했습니다.</li>
      <li>앱은 에이전트가 만들었고, 검색·근거·사이트 허락·한도는 마루가 붙였습니다.</li>
      <li>사이트가 짠 코드는 마루를 부르는 한 줄입니다.</li></ul>,
    choices: ["첫 화면", ...SEARCH.map((s) => s.q)],
    stage: (n) => (
      <div className="tb-use">
        <ShopDrawn q={n ? SEARCH[n - 1].q : ""} hits={n ? SEARCH[n - 1].hits : null} />
        {Behind}
      </div>
    ),
  },
  {
    id: "change", short: "바뀜", title: "지침이 바뀌면 무엇이 바뀌었는지 남깁니다",
    say: <ul><li>RAG는 새 판으로 답을 바꿔, LLM이 늘 최신 자료로 답하게 합니다. 무엇이 바뀌었는지는 몰라도 됩니다.</li>
      <li>사람은 다릅니다. 상담원은 "반품 7일이 14일로 바뀌었다"를 알아야 옛 기준으로 안내하지 않습니다.</li>
      <li>마루는 한 번 수집해서 둘 다 합니다. 오늘 새벽 운영 마루에 2판을 실제로 올린 결과입니다.</li></ul>,
    choices: ["1판", "2판 올리기", "콘솔에 남은 바뀜", "팀에서 쓰면"],
    stage: (n) => n === 2
      ? <ConsoleView path="/dashboard#app=shop-guide" hot=".changes li:nth-child(-n+3), table tbody tr:nth-child(-n+3)"><RealDashboard data={DASH_GUIDE2} /></ConsoleView>
      : <div className="tk-static top">{n === 3 ? Teams : <Terms after={n === 1} />}</div>,
  },
  {
    id: "runner", short: "러너", title: "민감한 문서는 회사 밖으로 나가지 않습니다",
    say: <ul><li>가상 회사 가람테크의 계약서와 규정을 사내 PC의 러너가 지킵니다.</li>
      <li>색인, 뜻으로 찾기, 판 비교가 모두 사내 PC 안에서 일어납니다. 마루 서버에는 개수만 갑니다.</li>
      <li>러너는 콘솔에서 등록하고 상태를 봅니다.</li></ul>,
    choices: ["자료 두는 곳", "어떻게 도나", "A사 계약 해지 조건", "부품 불량이면", "택배 중 파손", "계약서 2판 비교", "러너 관리"],
    stage: (n) => n === 0 ? <ConsoleView path="/#data"><div className="intro tb-home"><DataSection /></div></ConsoleView>
      : n === 1 ? <div className="tk-static top">{RunnerHow}</div> : <Runner n={n - 2} />,
  },
  {
    id: "wrap", short: "정리", title: "공통 바닥은 마루가, 핵심은 만드는 사람이",
    say: <ul><li>마루가 세부 기능을 맡으니, 만드는 사람은 에이전트의 핵심 기능만 설계하면 됩니다.</li>
      <li>아래는 다음에 넓힐 곳입니다.</li></ul>,
    stage: () => <div className="tk-static">{Wrap3}</div>,
  },
];
