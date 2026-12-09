// 발표 장면(설계 5장 순서). 숫자는 docs/research/findings.md와 소개 페이지에 적은 잰 값만 쓴다.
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

const Numbers = (
  <div className="tk-numbers">
    <div><b>72%</b><p>토큰 덜 씀. 바뀐 곳만 다시 읽기, 전체 재추출 대비(재현율 0.91 대 0.97)</p></div>
    <div><b>0.63 → 0.83</b><p>바꿔 말한 질문의 recall@5. 키워드만 → 러너 bge-m3 섞기(서버 e5-small은 0.73)</p></div>
    <div><b>0개</b><p>개인정보를 가렸다 되돌린 조각 84.7만 개 중 원문과 다른 것</p></div>
    <div><b>22 / 22</b><p>기록된 입력으로 다시 흘린 수집 실행이 같은 출력</p></div>
    <div><b>68%</b><p>도구 게이트웨이가 효과마다 묻는 방식보다 덜 물은 승인(과제 20개 파일럿)</p></div>
    <div><b>94%</b><p>첨부를 읽음(119개 중 112개, 격리 파서)</p></div>
    <ul className="tk-dont">
      <li><b>남의 앱 서버를 돌리지 않습니다</b>화면과 서버는 앱 주인이 둡니다.</li>
      <li><b>원문을 밖으로 보내지 않습니다</b>민감 등급은 밖의 모델로 보내지 않습니다.</li>
      <li><b>사람 확인 없이 켜지 않습니다</b>에이전트의 켜기는 승인함에서 멈춥니다.</li>
    </ul>
  </div>
);

export const SCENES: Scene[] = [
  {
    id: "problem", short: "문제", title: "서비스마다 RAG 배관을 새로 깝니다",
    say: <ul><li>서비스가 셋이면 수집, 파싱, 검색, 바뀐 곳 찾기, 개인정보를 세 번 만듭니다.</li>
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
    say: <ol><li>에이전트가 MCP로 설정 한 장을 씁니다.</li><li>지난 기록으로 미리 돌려 알림이 어떻게 달라지는지 봅니다(토큰 0).</li>
      <li>켜기는 승인함에서 멈추고, 앱 주인이 승인합니다.</li></ol>,
    views: [
      { label: "승인함", src: "/console/approvals", backend: true, shot: "/talk/shots/approvals.png" },
      { label: "앱 화면", src: "/console/app?app=shop-help", backend: true, shot: "/talk/shots/app-shop.png" },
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
    id: "dashboard", short: "대시보드", title: "앱마다 고른 블록이 한 화면에",
    say: <ul><li>앱 주인은 블록과 순서만 고릅니다. 쿼리는 적지 않습니다.</li>
      <li>그 앱의 소유자와 관리자만 자기 링크로 봅니다.</li></ul>,
    views: [{ label: "바람마켓 대시보드", src: "/dashboard#app=shop-help", backend: true, shot: "/talk/shots/dashboard.png" }],
  },
  {
    id: "numbers", short: "숫자", title: "잰 숫자와 하지 않는 일",
    say: <ul><li>숫자는 모두 직접 잰 결과입니다. 잰 방법과 한계는 연구 기록에 있습니다.</li>
      <li>경계를 먼저 정해 두면 무엇을 맡길지 고르기 쉽습니다.</li></ul>,
    views: [{ label: "숫자", body: Numbers }],
  },
];
