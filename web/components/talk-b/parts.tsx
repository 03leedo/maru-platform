// 발표 B판의 그림 장면들: 마루가 맡는 것, 앱 등록, 대시보드·관리. 숫자는 2026-12-09 운영 콘솔에서 본 값이다.
import type { ReactNode } from "react";

export const Does = (
  <div className="tb-does">
    <section className="rag">
      <h2>RAG 부품</h2>
      <ul>
        <li><b>자료 모으기와 판 기록</b>웹·RSS·파일을 정해 둔 주기로 모으고 판마다 남깁니다</li>
        <li><b>파싱</b>HWP·HWPX·PDF를 문단과 표 칸까지 읽습니다</li>
        <li><b>조각과 임베딩</b>문서를 조각으로 나누고 벡터를 만듭니다</li>
        <li><b>근거 붙은 검색</b>낱말과 뜻을 섞어 찾고, 답마다 출처를 붙입니다</li>
        <li><b>바뀐 곳 찾기</b>새 판이 오면 바뀐 조각만 다시 읽습니다</li>
      </ul>
    </section>
    <section className="common">
      <h2>공통 기능</h2>
      <ul>
        <li><b>승인함</b>에이전트가 켜기·보내기를 하려면 사람이 승인합니다</li>
        <li><b>실행 기록</b>누가 언제 무엇을 했는지 남고 다시 돌려 봅니다</li>
        <li><b>LLM 예산</b>앱마다 한도를 두고 넘으면 멈춥니다</li>
        <li><b>알림과 대시보드</b>바뀐 사람에게 알리고, 앱마다 화면을 고릅니다</li>
        <li><b>MCP와 공개 API</b>에이전트도, 남의 웹사이트도 붙어 씁니다</li>
      </ul>
    </section>
    <p className="tb-does-you"><b>만드는 사람이 할 일</b>앱 정의 한 장(필요하면 가벼운 화면)</p>
  </div>
);

const STEPS: { title: string; say: string; body: ReactNode }[] = [
  {
    title: "자료 넣기", say: "읽을 자료를 출처로 등록합니다. 파일을 올리거나 웹·RSS 주소를 적습니다.",
    body: (
      <div className="tb-mock">
        <p className="tb-mock-h">출처</p>
        <ul className="tb-mock-rows">
          <li><b>(가상) 바람마켓 자주 묻는 질문</b><span>파일 올리기 · 하루 한 번 훑기</span><em>정상</em></li>
          <li><b>(가상) 바람마켓 이용약관</b><span>파일 올리기 · 판마다 기록</span><em>정상</em></li>
        </ul>
        <p className="tb-mock-note">올린 뒤에는 마루가 파싱하고, 조각으로 나누고, 임베딩까지 합니다.</p>
      </div>
    ),
  },
  {
    title: "설정 한 장", say: "어느 출처의 무엇을 읽을지, 무엇을 지켜볼지, 누가 검색해도 되는지를 적습니다. 에이전트가 MCP로 대신 쓸 수 있습니다.",
    body: (
      <pre className="tb-code"><code>{`{
  "id": "shop-help",
  "sources": [{ "id": "shop_help", "read": ["title", "body"] },
              { "id": "shop_terms", "read": ["title", "body"] }],
  "engine": { "fields": { "policy": { "guide": "반품 기한, 배송비…" } } },
  "alerts": { "rules": [{ "on": "field_changed" }] },
  "budget": { "llm_usd_per_month": 5.0 },
  "search": { "public": { "origins": ["https://maru.pusan.dev"] } }
}`}</code></pre>
    ),
  },
  {
    title: "미리 돌려 보기", say: "켜기 전에 지난 자료로 돌려 봅니다. 무엇이 잡히고 어떤 알림이 나갈지 봅니다. 모델은 부르지 않습니다.",
    body: (
      <div className="tb-mock">
        <p className="tb-mock-h">미리 보기 · 지난 기록으로 (예시)</p>
        <dl className="tb-mock-nums"><div><dt>잡힌 항목</dt><dd>52</dd></div><div><dt>나갈 알림</dt><dd>0</dd></div><div><dt>쓴 토큰</dt><dd>0</dd></div></dl>
        <p className="tb-mock-note">설정을 바꾸면 무엇이 달라지는지 나란히 비교합니다.</p>
      </div>
    ),
  },
  {
    title: "승인해 켜기", say: "켜기는 승인함에서 멈춥니다. 앱 주인이 승인하면 앱이 돌고, 웹사이트가 부를 공개 검색 주소가 생깁니다.",
    body: (
      <div className="tb-mock">
        <p className="tb-mock-h">승인함 (예시)</p>
        <ul className="tb-mock-rows">
          <li><b>shop-help 판 1 켜기</b><span>에이전트가 요청 · 공개 자료만</span><em className="go">승인</em></li>
        </ul>
        <p className="tb-mock-note">켠 뒤: <code>/api/public/apps/shop-help/search?q=…</code></p>
      </div>
    ),
  },
];

export const STEP_NAMES = STEPS.map((s) => s.title);

export function Register({ n }: { n: number }) {
  return (
    <div className="tb-register">
      <ol className="tb-steps">
        {STEPS.map((s, k) => (
          <li key={s.title} className={k === n ? "on" : k < n ? "done" : ""}><b>{s.title}</b>{k === n && <p>{s.say}</p>}</li>
        ))}
      </ol>
      <div className="tb-step-body">{STEPS[n].body}</div>
    </div>
  );
}

// 찾기 장 옆에 두는 띠: 이 답 하나 뒤에서 마루가 한 일
export const Behind = (
  <aside className="tb-behind">
    <p className="tb-behind-h">이 답 뒤에서 마루가 한 일</p>
    <ol>
      <li>올린 FAQ·약관을 파싱하고 조각으로 나눔</li>
      <li>조각마다 임베딩을 만들어 둠</li>
      <li>낱말과 뜻을 섞어 찾음</li>
      <li>답마다 어느 자료인지 근거를 붙임</li>
      <li>허락한 사이트만, 1분에 30번까지</li>
    </ol>
    <p className="tb-behind-you">바람마켓이 짠 것: <b>검색창 하나</b></p>
  </aside>
);

export const MANAGE = ["대시보드", "수집 상태", "예산", "승인함·기록"];

export function Manage({ n }: { n: number }) {
  if (n === 0) return (
    <div className="tb-mock wide">
      <p className="tb-mock-h">바람마켓 고객센터 대시보드 · 앱 주인이 고른 블록</p>
      <dl className="tb-mock-nums"><div><dt>열린 항목</dt><dd>52</dd></div><div><dt>7일 안에 바뀐 항목</dt><dd>52</dd></div></dl>
      <ul className="tb-mock-rows">
        <li><b>개인정보는 얼마나 보관하나요</b><span>문단 3개 바뀜</span></li>
        <li><b>휴대폰 번호를 바꿨어요</b><span>문단 3개 바뀜</span></li>
        <li><b>광고 문자를 그만 받고 싶어요</b><span>문단 3개 바뀜</span></li>
      </ul>
      <p className="tb-mock-note">블록과 순서만 고릅니다. 쿼리는 적지 않습니다.</p>
    </div>
  );
  if (n === 1) return (
    <div className="tb-mock wide">
      <p className="tb-mock-h">수집 상태 · 지난 7일</p>
      <ul className="tb-mock-rows">
        <li><b>(가상) 바람마켓 자주 묻는 질문</b><span className="tb-grid">{Array.from({ length: 16 }, (_, k) => <i key={k} className={k > 11 ? "ok" : ""} />)}</span><em>정상</em></li>
        <li><b>(가상) 바람마켓 이용약관</b><span className="tb-grid">{Array.from({ length: 16 }, (_, k) => <i key={k} className={k > 11 ? "ok" : ""} />)}</span><em>정상</em></li>
      </ul>
      <p className="tb-mock-warn">수집 사이가 가장 길게는 57.9시간 비었습니다 → 콘솔 "주의할 일"에 먼저 뜹니다.</p>
    </div>
  );
  if (n === 2) return (
    <div className="tb-mock wide">
      <p className="tb-mock-h">예산 · LLM 게이트웨이</p>
      <div className="tb-bar"><b>하루 한도</b><span><i style={{ width: "2%" }} /></span><em>오늘 0 / 20,000 토큰</em></div>
      <div className="tb-bar"><b>앱들 공동 몫</b><span><i style={{ width: "2%" }} /></span><em>오늘 0 / 60,000 토큰</em></div>
      <p className="tb-mock-note">한도를 넘으면 뽑기를 멈춥니다. 모든 LLM 호출이 이 문을 지나 앱마다 셉니다.</p>
    </div>
  );
  return (
    <div className="tb-mock wide">
      <p className="tb-mock-h">승인함과 실행 기록 (예시)</p>
      <ul className="tb-mock-rows">
        <li><b>shop-help 판 1 켜기</b><span>에이전트 요청 → 앱 주인 승인</span><em className="go">승인됨</em></li>
        <li><b>약관 2판 들어옴</b><span>조항 3개 다시 읽음 · 10개 그대로</span><em>기록</em></li>
        <li><b>공개 검색</b><span>허락한 사이트에서만 · 1분에 30번</span><em>기록</em></li>
      </ul>
      <p className="tb-mock-note">무엇이 언제 왜 일어났는지 남고, 같은 입력으로 다시 돌려 볼 수 있습니다.</p>
    </div>
  );
}
