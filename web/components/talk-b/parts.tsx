// 발표 B판의 그림 장면들: 마루가 맡는 것, 앱 등록, 대시보드·관리. 숫자는 2026-12-09 운영 콘솔에서 본 값이다.
import type { ReactNode } from "react";

// 세팅 장 첫 버튼: 앱마다 고르는 것(앱 정의의 칸). 엔진은 지금 하나뿐이라 그렇게 적는다.
const MENU: [string, string, string][] = [
  ["자료", "sources", "출처와 읽을 칸 · 공공 API, RSS, 게시판, 파일, 러너 폴더"],
  ["뽑을 내용", "engine.fields", "필드 이름과 타입(날짜·금액·규칙·목록·글), 뽑는 안내"],
  ["대상", "subjects", "자격 규칙으로 판정 · 고른 항목만 지켜보기 · 모두"],
  ["알림", "alerts", "판정이 바뀔 때 · 필드가 바뀔 때, 누구에게, 멈춤 장치"],
  ["검색", "search", "낱말만, 또는 낱말+임베딩 · 웹사이트용 공개 검색"],
  ["에이전트 도구", "agent.tools", "플랫폼 도구 가운데 이 앱이 쓸 것만"],
  ["예산", "budget", "LLM 한 달 한도, 넘으면 뽑기를 멈춤"],
  ["민감 등급", "sensitivity", "공개 · 개인 · 민감(민감이면 바깥 API 모델과 공개 검색을 못 씀)"],
  ["대시보드", "dashboard", "블록 7종을 골라 순서와 너비"],
];

export const Menu = (
  <div className="tb-menu">
    <p className="tb-con-h">앱마다 고르기만 하는 공통 세팅</p>
    <ul>
      {MENU.map(([h, k, d]) => <li key={k}><b>{h}</b><code>{k}</code><span>{d}</span></li>)}
    </ul>
    <p className="tb-mock-note">엔진은 지금 변경 영향 엔진(<code>change_impact@1</code>) 하나이고, 다른 엔진을 끼울 자리를 열어 두었습니다.</p>
  </div>
);

const STEPS: { title: string; say: string; body: ReactNode }[] = [
  { title: "고르기", say: "앱마다 공통 세팅을 메뉴에서 고르기만 합니다. 코드는 쓰지 않습니다.", body: Menu },
  {
    title: "설정 한 장", say: "고른 것이 설정 한 장이 됩니다. Claude 같은 에이전트가 MCP(save_app)로 대신 씁니다.",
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
        <p className="tb-mock-h">검사 → 미리 보기 (지난 기록으로)</p>
        <ul className="tb-mock-rows">
          <li><b>검사</b><span>출처 2개 있음 · 필드 policy 뽑을 수 있음 · 공개 검색 허락 주소 1개</span><em>문제 0</em></li>
        </ul>
        <dl className="tb-mock-nums"><div><dt>잡힌 항목</dt><dd>52</dd></div><div><dt>나갈 알림</dt><dd>0</dd></div><div><dt>쓴 LLM 토큰</dt><dd>0</dd></div></dl>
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

// 앱 쓰기 장 옆 띠: 바람마켓이 실제로 짠 것(web/public/shop/shop.js)
export const Behind = (
  <aside className="tb-behind">
    <p className="tb-behind-h">바람마켓이 짠 것은 이것뿐입니다</p>
    <pre className="tb-code small"><code>{`fetch(api + "/api/public/apps/shop-help"
  + "/search?q=" + q)`}</code></pre>
    <p className="tb-behind-h">나머지는 마루가</p>
    <ul>
      <li>FAQ·약관을 조각으로 나누고 임베딩</li>
      <li>낱말과 뜻을 섞어 찾고 근거를 붙임</li>
      <li>허락한 사이트만, 1분에 30번까지</li>
      <li>약관이 바뀌면 다음 질문부터 새 조항으로</li>
    </ul>
  </aside>
);

export const MANAGE = ["대시보드", "수집 상태", "예산", "승인함·기록", "러너 관리", "실제 대시보드 화면"];
const NAV = ["대시보드", "출처", "예산", "승인함", "러너"];

function Body({ n }: { n: number }) {
  if (n === 0) return (
    <>
      <p className="tb-con-h">바람마켓 고객센터 · 이번 주 볼 것 <small className="tb-ex">약관 2판을 올린 뒤의 모습(예시)</small></p>
      <div className="tb-con-grid">
        <div className="tb-con-metric"><dt>열린 항목</dt><dd>52</dd></div>
        <div className="tb-con-metric"><dt>7일 안에 바뀐 항목</dt><dd>2</dd></div>
        <div className="tb-con-metric"><dt>7일 알림</dt><dd>2</dd></div>
        <div className="tb-con-metric"><dt>지켜보는 사람</dt><dd>3</dd></div>
      </div>
      <div className="tb-mock">
        <p className="tb-mock-h">바뀐 것 · 7일</p>
        <ul className="tb-mock-rows">
          <li><b>제5조 청약 철회</b><span>7일 → 14일</span><em>고침</em></li>
          <li><b>제8조 적립금</b><span>1년 → 6개월</span><em>고침</em></li>
          <li><b>제13조 개인정보 국외 이전</b><span>새 조항</span><em>더함</em></li>
        </ul>
      </div>
      <p className="tb-mock-note">블록(숫자·바뀐 것·마감·항목 표·알림 추이·수집 상태·검색)을 골라 순서와 너비를 정합니다. 에이전트에게 말로 시켜도 됩니다.</p>
    </>
  );
  if (n === 1) return (
    <>
      <p className="tb-con-h">출처 · 지난 7일 수집</p>
      <div className="tb-mock">
        <ul className="tb-mock-rows">
          <li><b>(가상) 바람마켓 자주 묻는 질문</b><span className="tb-grid">{Array.from({ length: 16 }, (_, k) => <i key={k} className={k > 11 ? "ok" : ""} />)}</span><em>정상</em></li>
          <li><b>(가상) 바람마켓 이용약관</b><span className="tb-grid">{Array.from({ length: 16 }, (_, k) => <i key={k} className={k > 11 ? "ok" : ""} />)}</span><em>정상</em></li>
        </ul>
        <p className="tb-mock-warn">주의할 일: 수집 사이가 가장 길게 57.9시간 비었습니다.</p>
      </div>
      <p className="tb-mock-note">수집이 멈추거나 출처 형식이 바뀌면 콘솔 첫 화면 "주의할 일"에 먼저 뜹니다.</p>
    </>
  );
  if (n === 2) return (
    <>
      <p className="tb-con-h">예산 · LLM 게이트웨이</p>
      <div className="tb-mock">
        <div className="tb-bar"><b>한 달 한도</b><span><i style={{ width: "0%" }} /></span><em>앱 정의 budget: $5.00</em></div>
        <div className="tb-bar"><b>오늘 토큰</b><span><i style={{ width: "2%" }} /></span><em>0 / 20,000</em></div>
        <p className="tb-mock-note">넘으면: 뽑기를 멈춤(pause_extraction). 검색은 계속 됩니다.</p>
      </div>
      <p className="tb-mock-note">모든 LLM 호출이 한 문을 지나 앱마다 셉니다. 바뀐 조항만 다시 읽으니 쓰는 돈도 적습니다.</p>
    </>
  );
  if (n === 3) return (
    <>
      <p className="tb-con-h">승인함과 실행 기록</p>
      <div className="tb-mock">
        <ul className="tb-mock-rows">
          <li><b>shop-help 판 1 켜기</b><span>에이전트 요청 → 앱 주인 승인</span><em className="go">승인됨</em></li>
          <li><b>약관 2판 들어옴</b><span>조항 3개 다시 읽음 · 10개 그대로</span><em>기록</em></li>
          <li><b>알림 2건 → 알림함</b><span>policy 바뀜 · 확신 0.7 넘음</span><em>기록</em></li>
        </ul>
      </div>
      <p className="tb-mock-note">무엇이 언제 왜 일어났는지 남고, 같은 입력으로 다시 돌려 볼 수 있습니다. (예시 행)</p>
    </>
  );
  return (
    <>
      <p className="tb-con-h">러너 · 가람테크 사내 문서</p>
      <div className="tb-mock">
        <ul className="tb-mock-rows">
          <li><b>가람테크 사내 PC</b><span>방금 보고 · 문서 24개 · 조각 105개 · 판 2(더함 1, 고침 2)</span><em>도는 중</em></li>
        </ul>
        <div className="tb-run">
          <div><b>1. 러너 등록</b><p>이름을 적으면 러너 토큰이 한 번만 보입니다. 끊을 때는 "끊기".</p></div>
          <div><b>2. 사내 PC에서 켜기</b><pre className="tb-code small"><code>{`runner.py watch 문서폴더 --every 60`}</code></pre></div>
          <div><b>3. 여기서 보기</b><p>개수와 해시만 옵니다. 본문·파일 이름·질문은 오지 않습니다.</p></div>
        </div>
      </div>
    </>
  );
}

export function Manage({ n }: { n: number }) {
  return (
    <div className="tb-con">
      <nav className="tb-con-nav">
        <p>마루 콘솔</p>
        {NAV.map((s, k) => <span key={s} className={k === n ? "on" : ""}>{s}</span>)}
      </nav>
      <div className="tb-con-body"><Body n={n} /></div>
    </div>
  );
}

// 바뀜 장의 네 번째 버튼: 팀에서 쓰면
export const Teams = (
  <div className="tb-teams">
    <p className="tb-con-h">지침이 바뀌면 그 팀이 바로 압니다</p>
    <div className="tb-teams-grid">
      {[["고객센터 상담팀", "반품·적립금 정책이 바뀌면", "상담원이 옛 정책으로 안내하는 일을 막습니다. 근거 조항이 같이 옵니다."],
        ["기관의 실무 팀", "상위 기관 지침·공문이 개정되면", "어느 문단이 어떻게 바뀌었는지 전후로 받아, 다시 다 읽지 않아도 됩니다."],
        ["사내 규정을 지키는 팀", "출장비·계약 규정이 바뀌면", "민감 규정은 러너가 사내에서 비교하고, 바뀐 조항만 알립니다."]].map(([who, when, why]) => (
        <section key={who}><b>{who}</b><p className="tb-teams-when">{when}</p><p>{why}</p></section>
      ))}
    </div>
    <ul className="tb-alert-why">
      <li><b>지금 되는 것</b>지켜보는 사람의 마루 알림함, 근거와 전후</li>
      <li><b>다음</b>이메일·메신저·웹훅으로 팀 채널에 바로</li>
      <li><b>다음</b>드라이브·노션이 바뀌면 바로 알아채기</li>
    </ul>
  </div>
);

// 바뀜 장의 세 번째 버튼: 알림함
export const Alerts = (
  <div className="tb-alerts">
    <p className="tb-con-h">지켜보는 사람의 알림함</p>
    {[["제8조 적립금", "적립금은 쌓인 날부터 1년 동안 쓸 수 있고", "적립금은 쌓인 날부터 6개월 동안 쓸 수 있고"],
      ["제5조 청약 철회", "상품을 받은 날부터 7일 안에", "상품을 받은 날부터 14일 안에"]].map(([h, a, b]) => (
      <article key={h} className="tb-alert">
        <p className="tb-alert-h"><b>바람마켓 정책이 바뀌었습니다</b><span>근거 · 이용약관 {h}</span></p>
        <p><del>{a}</del><ins>{b}</ins></p>
      </article>
    ))}
    <ul className="tb-alert-why">
      <li><b>누구에게</b>이 정책을 지켜보는 사람에게만(앱 정의의 <code>alerts</code>)</li>
      <li><b>멈춤 장치</b>20명 넘게 한꺼번에 가거나 확신이 0.7보다 낮으면 사람이 먼저 봅니다</li>
      <li><b>검색</b>다음 질문부터 새 조항으로 답합니다</li>
    </ul>
  </div>
);

export const Wrap3 = (
  <div className="tb-wrap3">
    {[["공통 세팅은 고르기만", "자료·검색·알림·승인·기록·예산을 고르면 설정 한 장이 됩니다. 에이전트가 써도 켜는 건 사람입니다.", "세팅 · 앱 쓰기"],
      ["바뀌면 알려 준다", "새 판에서 무엇이 어떻게 바뀌었는지 전후를 맞춰, 지켜보는 사람에게만 근거와 함께 알립니다.", "바뀜"],
      ["민감한 문서는 안에서", "러너가 사내 PC 안에서 색인하고 찾습니다. 마루는 개수만 압니다.", "러너 · 관리"]].map(([h, p, s]) => (
      <section key={h}><h2>{h}</h2><p>{p}</p><small>보인 곳: {s}</small></section>
    ))}
    <p className="tb-wrap3-next"><b>다음</b>드라이브·노션 연결(바뀌면 바로), 이메일·웹훅 알림, 민감한 자료 맡기기, 엔진 더 붙이기</p>
  </div>
);
