// 소개 홈. 백엔드 홈(templates/home.html)의 구성과 안 5b 생김새를 옮기고, 마루의 성격(2026-12-03)을 더했다.
import type { CSSProperties } from "react";
import { Icon } from "../components/Icon.tsx";

const API = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
const NAME = "마루";
const APP_NAME = "NoticeDelta";

function Avatar({ letter, color }: { letter: string; color: string }) {
  return <span className="ava" style={{ background: color }} aria-hidden="true">{letter}</span>;
}

export default function Home() {
  return (
    <div className="intro">
      <header className="site-head"><div className="wrap">
        <a className="wordmark" href="/"><span className="glyph" aria-hidden="true" />{NAME}</a>
        <nav aria-label="이 쪽의 차례">
          <a href="#how">하는 일</a><a href="#data">자료 두는 곳</a><a href="#dashboard">대시보드</a><a href="#apps">앱</a>
          <a className="btn" href={API ? "#console" : "/dashboard#demo"}>{API ? "콘솔 열기" : "데모 대시보드"}</a>
        </nav>
      </div></header>

      <section className="hero"><div className="wrap">
        <div className="hero-text">
          <h1>에이전트가 쓰는 RAG 부품,<br /><span>앱은 설정 한 장으로.</span></h1>
          <div>
            <p className="lead">{NAME}는 출처를 모아 수집하고, 정정 전후를 맞추고, 바뀐 것만 다시 읽어 알립니다.
              개인정보는 금고와 가리기로 지킵니다. 앱 주인은 Claude 같은 에이전트에게 말해 설정 한 장을 만들고,
              켜기는 사람이 승인합니다.</p>
            <p className="actions">
              <a className="btn" href="/dashboard#demo">데모 대시보드 보기</a>
              <a className="btn ghost" href="#how">하는 일 보기</a>
            </p>
          </div>
        </div>
        <div className="shot"><img src="/console-shot.png" alt="데모 콘솔 화면" width={1440} height={1000} /></div>
      </div></section>

      <section id="how" className="sec"><div className="wrap">
        <div className="sh">
          <h2>공고 하나가 바뀌면<br /><span>{NAME}는 이렇게 움직입니다.</span></h2>
          <p>수집과 원문 맞추기는 출처마다 한 번, 엔진과 알림은 앱마다 따로 돕니다. 숫자는 지금까지 잰 결과입니다.</p>
        </div>
        <ol className="bento">
          <li className="st" style={{ "--c": "#2B59C3", "--c-t": "#E7EEFC" } as CSSProperties}>
            <p className="step"><span className="schip"><Icon name="source" /></span>1. 출처</p>
            <h3>공공 출처를 모읍니다</h3>
            <p className="say">API, 게시판, 직접 올린 파일을 한 줄로 등록합니다.</p>
            <div className="ui-bit rows">
              <p>기업마당 지원사업 공고<span className="tag api">API</span></p>
              <p>K-Startup 사업공고<span className="tag api">API</span></p>
              <p>(가상) 부산 창업지원단 공고 목록<span className="tag file">올린 파일</span></p>
              <p>(예시) 대학 창업지원단 게시판<span className="tag board">게시판</span></p>
            </div>
          </li>
          <li className="st" style={{ "--c": "#1E7F4F", "--c-t": "#E3F4EA" } as CSSProperties}>
            <p className="step"><span className="schip"><Icon name="sync" /></span>2. 수집</p>
            <h3>6시간마다 읽습니다</h3>
            <p className="say">원문과 첨부까지 받아 두고, 멈추면 콘솔에 바로 보입니다.</p>
            <div className="ui-bit">
              <span className="strip" aria-hidden="true">
                {Array.from({ length: 28 }, (_, i) => <i key={i} className={`cell ${i === 18 ? "fail" : "ok"}`} />)}
              </span>
              <p className="ends"><span>7일 전</span><span>지금</span></p>
              <p className="proof"><b>94%</b>첨부를 읽음(119개 중 112개)</p>
            </div>
          </li>
          <li className="st" style={{ "--c": "#6A4BC4", "--c-t": "#EEE9FB" } as CSSProperties}>
            <p className="step"><span className="schip"><Icon name="match" /></span>3. 원문 맞추기</p>
            <h3>정정 전후를 잇습니다</h3>
            <p className="say">문단과 표 행 단위로 무엇이 바뀌었는지 찾습니다.</p>
            <div className="ui-bit pairs">
              <p className="cap">정정 공고(예시)</p>
              <p><span>접수 마감</span><span><s className="before">12월 5일</s><span className="arrow" aria-hidden="true">→</span><strong className="after">12월 12일</strong></span></p>
              <p><span>지원 금액</span><span>최대 1억 원(그대로)</span></p>
              <p><span>제출 서류</span><span><strong className="after">사업자등록증 추가</strong></span></p>
              <p className="proof"><b>0 / 375</b>바뀐 글 놓침(합성 정정 340건)</p>
            </div>
          </li>
          <li className="st" style={{ "--c": "#B26B00", "--c-t": "#FDF1DC" } as CSSProperties}>
            <p className="step"><span className="schip"><Icon name="engine" /></span>4. 엔진</p>
            <h3>바뀐 곳만 다시 읽습니다</h3>
            <p className="say">엔진은 하나를 깊게 다듬고, 앱은 부품을 켜고 끄며 씁니다.</p>
            <div className="ui-bit compare-bars">
              <p><span>전체 재추출</span><span className="track"><i style={{ width: "100%" }} /></span></p>
              <p><span>변경 영향</span><span className="track"><i className="lit" style={{ width: "28%" }} /></span></p>
              <p className="proof"><b>72%</b>토큰 덜 씀(전체 재추출 대비, 재현율 0.91 대 0.97)</p>
            </div>
          </li>
          <li className="st" style={{ "--c": "#C2386E", "--c-t": "#FCE8F0" } as CSSProperties}>
            <p className="step"><span className="schip"><Icon name="bell" /></span>5. 알림</p>
            <h3>바뀐 사람에게만 알립니다</h3>
            <p className="say">근거가 된 원문 조각을 함께 붙입니다.</p>
            <div className="ui-bit">
              <div className="note">
                <p className="cap"><span>{APP_NAME} 알림(예시)</span><span>3시간 전</span></p>
                <p className="msg">신청하신 공고의 접수 마감이 12월 12일로 늦춰졌습니다.</p>
                <p className="ev">정정 공고 2쪽, 「접수 기간」 표 1행</p>
              </div>
            </div>
          </li>
          <li className="st" style={{ "--c": "#0E8A82", "--c-t": "#E0F5F3" } as CSSProperties}>
            <p className="step"><span className="schip"><Icon name="lock" /></span>6. 구독자</p>
            <h3>내 정보는 금고에 둡니다</h3>
            <p className="say">값은 암호화해 두고, AI에 보내기 전에 가렸다가 되돌립니다.</p>
            <div className="ui-bit rows">
              <p className="cap">구독자 정보(예시)</p>
              <p>사업자 번호 <code>●●●-●●-●●●●●</code><span className="tag lock">암호화</span></p>
              <p>대표자 나이 <code>●●</code><span className="tag lock">암호화</span></p>
              <p>지역 <code>부산</code><span className="tag lock">판정에만</span></p>
            </div>
          </li>
        </ol>
      </div></section>

      <section id="data" className="sec"><div className="wrap">
        <div className="sh">
          <h2>자료는 민감할수록<br /><span>그 자리에 둡니다.</span></h2>
          <p>공공 출처는 {NAME}가 모아 두고, 앱이 가진 자료는 앱 쪽에서 돌립니다. 민감한 자료는 기관 밖으로 나가지 않습니다.</p>
        </div>
        <div className="lanes">
          <div className="lane">
            <h3>공공 카탈로그</h3>
            <p>여러 앱이 같이 읽는 공공 출처. 수집과 원문 맞추기를 출처마다 한 번만 합니다.</p>
            <p className="where">{NAME} 서버에서 돕니다</p>
          </div>
          <div className="lane">
            <h3>앱 러너 <span className="plan">계획</span></h3>
            <p>앱 주인의 자료는 앱 쪽 러너가 같은 엔진으로 처리합니다. 병원처럼 민감한 곳은 기관 안에 둡니다.</p>
            <p className="where">앱 쪽, 또는 기관 안에서 돕니다</p>
          </div>
          <div className="lane">
            <h3>맡기기 <span className="plan">계획</span></h3>
            <p>러너를 두기 어려우면 {NAME}에 맡깁니다. 앱마다 한도를 두고 서로 격리합니다.</p>
            <p className="where">{NAME} 서버, 앱마다 격리</p>
          </div>
        </div>
        <div className="levels" aria-label="개인정보 단계">
          <div><b><Icon name="eye" />가리기</b><p>AI에 보내기 전에 가렸다가 되돌립니다. 지금 모든 앱에 켜져 있습니다.</p></div>
          <div><b><Icon name="lock" />담아 두기 <span className="plan">계획</span></b><p>원문을 남기지 않고 필요한 값만 암호화해 둡니다.</p></div>
          <div><b><Icon name="alert" />항상 가림</b><p>민감 등급 자료는 끌 수 없습니다. 밖의 모델로 보내지 않습니다.</p></div>
        </div>
      </div></section>

      <section id="dashboard" className="sec"><div className="wrap">
        <div className="dash-pitch">
          <div>
            <div className="sh" style={{ display: "block", marginBottom: 0 }}>
              <h2>대시보드도<br /><span>앱 주인이 고릅니다.</span></h2>
            </div>
            <ul>
              <li>다가오는 마감, 최근 바뀐 항목, 알림 추이, 출처 상태 같은 블록 일곱 가지</li>
              <li>앱 주인이 블록과 순서만 정하고, 쿼리는 적지 않습니다</li>
              <li>그 앱의 소유자·관리자만 내 링크로 봅니다</li>
            </ul>
            <a className="btn" href="/dashboard#demo">데모 대시보드 보기</a>
          </div>
          <div className="mini" aria-hidden="true">
            <div className="tile info"><p className="lab"><span className="chip"><Icon name="match" /></span>7일 안에 바뀐 항목</p><p className="val">3</p></div>
            <div className="tile ok"><p className="lab"><span className="chip"><Icon name="eye" /></span>지켜보는 사람</p><p className="val">12</p></div>
            <div className="tile hold wide"><p className="lab"><span className="chip"><Icon name="clock" /></span>다가오는 마감</p>
              <p className="sub">(가상) 지역 창업 바우처 · D-5</p><p className="sub">(가상) 청년 창업 사관학교 · D-14</p></div>
          </div>
        </div>
      </div></section>

      <section id="apps" className="sec"><div className="wrap">
        <div className="sh"><h2>{NAME} 위에서 도는 앱</h2><p>앱은 같은 출처와 부품을 나눠 씁니다.</p></div>
        <ul className="app-tiles">
          <li>
            <p className="who"><Avatar letter="N" color="#2B59C3" /><b>{APP_NAME}</b><span className="pill ok">운영 중</span></p>
            <p>지원사업 정정 알림. 기업마당과 K-Startup을 읽고 자격, 마감, 금액이 바뀐 사람에게만 알립니다.</p>
            <p className="reads"><span className="tag api">기업마당</span><span className="tag api">K-Startup</span>
              {API && <a href={`${API}/grants`}>써 보기</a>}</p>
          </li>
          <li>
            <p className="who"><Avatar letter="마" color="#B26B00" /><b>(가상) 마감 지킴이</b><span className="pill">데모</span></p>
            <p>마감일만 지켜봅니다. 출처가 주는 접수 기간만 읽어 LLM을 부르지 않습니다.</p>
            <p className="reads"><span className="tag api">기업마당</span><span className="tag api">K-Startup</span></p>
          </li>
          <li>
            <p className="who"><Avatar letter="공" color="#0E8A82" /><b>(가상) 공고 지켜보기</b><span className="pill">데모</span></p>
            <p>고른 공고만 지켜보다 마감이 바뀌면 알립니다. 대시보드가 붙어 있습니다.</p>
            <p className="reads"><span className="tag api">K-Startup</span><a href="/dashboard#demo">대시보드</a></p>
          </li>
          <li className="new-app">
            <p className="who"><span className="ava plus" aria-hidden="true"><Icon name="plus" /></span><b>새 앱</b></p>
            <p>쓰는 AI 에이전트에게 말하면 설정을 만들고, 켜기는 내가 승인함에서 확인합니다.</p>
          </li>
        </ul>
      </div></section>

      <section id="dont" className="sec"><div className="wrap">
        <div className="sh"><h2>{NAME}가 하지 않는 일</h2><p>경계를 먼저 정해 두면 앱 주인이 무엇을 맡길지 고르기 쉽습니다.</p></div>
        <ul className="dont">
          <li><b>남의 앱 서버를 돌리지 않습니다</b><p>앱의 화면과 서버는 앱 주인이 둡니다. {NAME}는 부품과 읽기 API를 줍니다.</p></li>
          <li><b>원문을 밖으로 보내지 않습니다</b><p>민감 등급 자료는 밖의 모델로 보내지 않고, 가리기를 끌 수 없습니다.</p></li>
          <li><b>사람 확인 없이 켜지 않습니다</b><p>에이전트가 만든 설정은 지난 기록으로 미리 돌리고, 켜기는 사람이 승인합니다.</p></li>
        </ul>
      </div></section>

      <section id="parts" className="dark"><div className="wrap">
        <div className="sh">
          <h2>앱이 따로 만들지 않아도 되는 것<br /><span>공통 부품</span></h2>
          <p>모든 앱이 같은 기록기, 같은 금고, 같은 관문을 씁니다.</p>
        </div>
        <div className="parts">
          <div><h3>비행 기록기</h3><p>수집, 추출, 판정을 모두 기록해 같은 입력을 다시 흘릴 수 있습니다.</p>
            <p className="big">22 / 22</p><p className="cap">다시 흘린 실행 22개가 모두 같은 출력을 냈습니다.</p></div>
          <div><h3>개인정보 보호</h3><p>값은 금고에 암호화해 두고 용도별로만 엽니다. AI에 보내기 전에 가렸다가 되돌립니다.</p>
            <p className="big">0개</p><p className="cap">조각 84.7만 개를 되돌려 원문과 다른 것</p></div>
          <div><h3>도구 게이트웨이</h3><p>에이전트가 밖으로 보내는 일은 사람이 확인합니다.</p>
            <p className="big">68% 줄어듦</p><p className="cap">효과마다 묻는 방식보다 줄어든 승인 요청(직접 짠 과제 20개 파일럿). 내 정보가 샌 것은 0건이었습니다.</p></div>
        </div>
      </div></section>

      <section id="console" className="open"><div className="wrap">
        <div className="open-card">
          {API ? (
            <>
              <div><h2>콘솔 열기</h2><p>내 링크를 붙여 넣으면 내 앱의 콘솔로 갑니다. 내 링크가 없으면 <a href={`${API}/grants`}>지원사업 알림</a>에서 먼저 만듭니다.</p></div>
              <form method="post" action={`${API}/console`} className="link-form">
                <label className="sr" htmlFor="link">내 링크</label>
                <input id="link" name="link" type="text" autoComplete="off" placeholder="/p/로 시작하는 내 링크" required />
                <button type="submit">콘솔 열기</button>
              </form>
            </>
          ) : (
            <>
              <div><h2>데모 대시보드를 열어 보세요</h2><p>가상 앱 「공고 지켜보기」의 대시보드입니다. 콘솔은 서버를 띄운 뒤 열립니다.</p></div>
              <a className="btn" href="/dashboard#demo">데모 대시보드 열기</a>
            </>
          )}
        </div>
      </div></section>

      <footer className="site-foot"><div className="wrap">
        {API && <a href={`${API}/privacy`}>개인정보 처리 안내</a>}<span>베타 서비스</span>
      </div></footer>
    </div>
  );
}
