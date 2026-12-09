// 발표 장면(설계 5장 순서, 2026-12-09에 8장으로 다시 짬: 표지 → 문제 → 콘솔 → 만들기 → 찾기 → 바뀜 → 러너 → 마무리).
// 실제 화면(src)은 같은 사이트 주소다. 캡처본(shot)은 발표 전에 떠서 public/talk/shots/에 둔다.
import type { ReactNode } from "react";

// backend: 백엔드를 불러야 뜨는 화면(닿지 않으면 캡처본). sandbox: 떠 온 정적 화면(스크립트 없이 연다).
// shotNote: 캡처본을 보일 때 위에 적는 말
export type View = {
  label: string; src?: string; shot?: string; flag?: string; body?: ReactNode; backend?: boolean; sandbox?: boolean;
  shotNote?: string;
};
export type Scene = { id: string; short: string; title: string; say: ReactNode; views: View[] };

const SHOP_Q = "/shop?q=" + encodeURIComponent("반품 언제까지 돼요");

const Problem = (
  <div className="tk-problem">
    <div className="tk-pipes">
      {["쇼핑몰 고객센터", "사내 문서 도우미", "지원사업 알림"].map((s) => (
        <div key={s} className="tk-pipe">
          <b>{s}</b>
          {["수집", "파싱", "조각 나누기", "임베딩", "검색", "바뀐 곳 찾기", "개인정보"].map((p) => <span key={p}>{p}</span>)}
        </div>
      ))}
    </div>
    <p className="tk-arrow" aria-hidden="true">↓</p>
    <div className="tk-one">
      <b>마루</b>
      <span>자료 넣기</span><span>찾기</span><span>바뀐 곳만</span><span>개인정보</span>
      <em>앱은 설정 한 장</em>
    </div>
  </div>
);

const Cover = (
  <div className="tk-cover">
    <p className="tk-cover-name">마루</p>
    <p className="tk-cover-line">RAG와 에이전트에 드는 일을 맡는 플랫폼</p>
    <p className="tk-cover-sub">수집, 파싱, 검색, 바뀐 곳 찾기, 승인, 실행 기록을 마루가 맡고, 서비스는 설정 한 장만 적습니다.</p>
    <ul className="tk-cover-apps" aria-label="오늘 보일 예시 서비스">
      <li><b>바람마켓 고객센터</b>남의 웹사이트가 마루로 찾기(가상)</li>
      <li><b>가람테크 사내 문서</b>민감한 문서는 노트북 안에서(가상)</li>
      <li><b>NoticeDelta</b>공공 지원사업 공고 지켜보기</li>
    </ul>
  </div>
);

// 실제 앱 정의(demo-data/shop/shop-help.app.json)에서 줄인 것. 키 이름과 값은 그대로다.
const DEF = `{
  "id": "shop-help",
  "title": "(가상) 바람마켓 고객센터",
  "sensitivity": "public",
  "sources": [
    { "id": "shop_help",  "read": ["category", "title", "body"] },
    { "id": "shop_terms", "read": ["title", "body"] }
  ],
  "engine": {
    "kind": "change_impact@1",
    "fields": { "policy": {
      "guide": "고객에게 알릴 정책 내용(반품 기한, 배송비, 적립금 유효기간 등). 한 문장"
    } }
  },
  "alerts": { "rules": [{ "on": "field_changed", "fields": ["policy"] }] },
  "budget": { "llm_usd_per_month": 5.0 },
  "search": {
    "public": { "origins": ["https://maru.pusan.dev"], "per_minute": 30 }
  }
}`;

export const Make = (
  <div className="tk-make">
    <ol className="tk-flow">
      <li><b>에이전트가 씁니다</b>Claude 같은 에이전트가 MCP로 붙어 앱 정의 한 장을 씁니다.</li>
      <li><b>미리 돌려 봅니다</b>지난 기록으로 돌려 무엇이 잡히고 어떤 알림이 나갈지 봅니다. 모델을 부르지 않습니다.</li>
      <li><b>사람이 켭니다</b>켜기는 승인함에서 멈춥니다. 앱 주인이 보고 승인해야 돕니다.</li>
    </ol>
    <figure className="tk-def">
      <figcaption>바람마켓의 실제 앱 정의(줄임)</figcaption>
      <pre><code>{DEF}</code></pre>
    </figure>
  </div>
);

export const Wrap = (
  <div className="tk-wrap">
    <section>
      <h2>지금 되는 것</h2>
      <ul>
        <li>공공 문서와 올린 파일 수집, HWP·PDF 파싱, 판 기록</li>
        <li>낱말과 뜻을 섞은 검색, 근거 붙이기, 웹사이트용 공개 검색</li>
        <li>바뀐 조각만 다시 읽기, 승인함, 실행 기록, 앱마다 예산</li>
        <li>노트북 러너: 기관 안에서 색인·검색, 마루에는 개수와 지문만</li>
      </ul>
    </section>
    <section>
      <h2>다음에 할 것</h2>
      <ul>
        <li>마루에 맡기기: 앱마다 격리하고 원문은 버리고 조각만 둡니다</li>
        <li>개인정보 단계: 출처마다 가리기·담아 두기를 고르고, 켜면 암호화와 조회 기록이 붙습니다</li>
        <li>저장소 연결: 구글 드라이브처럼 문서가 바뀌면 알려 주는 입구</li>
      </ul>
    </section>
    <ul className="tk-dont">
      <li><b>남의 앱 서버를 돌리지 않습니다</b>화면과 서버는 앱 주인이 둡니다.</li>
      <li><b>민감한 원문을 밖으로 보내지 않습니다</b>민감 등급은 밖의 모델로 보내지 않습니다.</li>
      <li><b>사람 확인 없이 켜지 않습니다</b>에이전트의 켜기는 승인함에서 멈춥니다.</li>
    </ul>
  </div>
);

export const SCENES: Scene[] = [
  {
    id: "cover", short: "마루", title: "마루를 소개합니다",
    say: <ul><li>RAG와 에이전트를 쓰는 서비스가 매번 다시 만드는 무거운 부품을 맡습니다.</li>
      <li>민감한 문서는 기관 밖으로 내보내지 않고도 쓰게 하는 것이 강점입니다(노트북 러너).</li></ul>,
    views: [{ label: "표지", body: Cover }],
  },
  {
    id: "problem", short: "문제", title: "서비스마다 같은 배관을 새로 깝니다",
    say: <ul><li>RAG를 쓰는 서비스가 셋이면 수집, 파싱, 검색, 바뀐 곳 찾기, 개인정보를 세 번 만듭니다.</li>
      <li>에이전트는 세션이 끝나면 사라져서, 늘 지켜보고 지난 판을 들고 있는 일은 못 합니다.</li>
      <li>마루는 이 배관을 부품으로 맡고, 앱은 설정 한 장만 적습니다.</li></ul>,
    views: [{ label: "그림", body: Problem }],
  },
  {
    id: "console", short: "콘솔", title: "성격이 다른 서비스 셋이 한 플랫폼에",
    say: <ul><li>공공 출처를 읽는 NoticeDelta, 남의 웹사이트인 바람마켓, 노트북의 사내 문서.</li>
      <li>같은 콘솔에서 출처 상태, 알림, 비용을 봅니다.</li></ul>,
    views: [{ label: "마루 콘솔", src: "/console", backend: true, shot: "/talk/shots/console.png" }],
  },
  {
    id: "make", short: "만들기", title: "에이전트가 설정 한 장을 쓰고, 사람이 켭니다",
    say: <ul><li>만드는 사람은 수집, 파싱, 검색을 짜지 않습니다. 앱 정의 한 장과 필요하면 가벼운 화면만 둡니다.</li>
      <li>에이전트가 써도 켜는 건 사람입니다.</li></ul>,
    views: [
      { label: "만드는 흐름", body: Make },
      { label: "그 앱의 콘솔 화면", src: "/console/app?app=shop-help", backend: true, shot: "/talk/shots/app-shop.png" },
    ],
  },
  {
    id: "search", short: "찾기", title: "남의 웹사이트가 마루로 찾습니다",
    say: <ul><li>바람마켓(가상)은 마루와 다른 회사 사이트처럼 만든 정적 페이지입니다.</li>
      <li>검색창이 공개 검색 API를 토큰 없이 부릅니다. 허락한 사이트에서만, 주소마다 1분 한도.</li>
      <li>낱말과 뜻을 섞어 찾고, 결과마다 근거 문서가 붙습니다.</li></ul>,
    views: [{ label: "바람마켓 고객센터", src: SHOP_Q, backend: true, shot: "/talk/shots/shop.png" }],
  },
  {
    id: "change", short: "바뀜", title: "약관이 바뀌면 바뀐 조각만 다시 읽습니다",
    say: <ul><li>콘솔에서 약관 2판을 올립니다.</li><li>마루는 조항 단위로 전후를 맞추고, 바뀐 조각만 다시 읽습니다.</li>
      <li>바람마켓 검색에도 새 조항이 나옵니다.</li></ul>,
    views: [
      { label: "앱 화면(콘솔)", src: "/console/app?app=shop-help", backend: true, shot: "/talk/shots/change.png" },
      { label: "바람마켓에서 다시 찾기", src: "/shop?q=" + encodeURIComponent("반품 배송비"), backend: true, shot: "/talk/shots/shop-after.png" },
    ],
  },
  {
    id: "runner", short: "러너", title: "민감한 문서는 노트북 밖으로 나가지 않습니다",
    say: <ul><li>가상 회사 가람테크의 계약서, 회의록, 인사 규정을 노트북의 러너가 지킵니다.</li>
      <li>색인, 임베딩(bge-m3), 판 비교, 검색이 모두 노트북 안에서 일어납니다.</li>
      <li>마루 콘솔에는 바뀐 개수와 지문만 보입니다. 서버는 본문을 모릅니다.</li></ul>,
    views: [
      // 떠 온 화면 위에는 capture.py가 "노트북에서 떠 온 화면" 띠를 붙인다
      { label: "노트북 화면", src: "/talk/runner/index.html", sandbox: true, shot: "/talk/shots/runner.png",
        shotNote: "노트북에서 떠 온 화면의 캡처본입니다." },
      { label: "마루 콘솔(실제)", src: "/console/app?app=company-docs", backend: true, shot: "/talk/shots/runner-console.png" },
    ],
  },
  {
    id: "wrap", short: "마무리", title: "부품은 마루가, 서비스는 설정 한 장",
    say: <ul><li>앱마다 보고 싶은 블록을 골라 대시보드로 봅니다.</li>
      <li>지금 되는 것과 다음에 할 것, 하지 않는 일을 나눠 둡니다.</li></ul>,
    views: [
      { label: "정리", body: Wrap },
      { label: "바람마켓 대시보드", src: "/dashboard#app=shop-help", backend: true, shot: "/talk/shots/dashboard.png" },
    ],
  },
];
