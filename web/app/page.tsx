// 소개 홈. 구성은 docs/superpowers/specs/2026-12-08-talk-demo-design.md 4장. 생김새는 안 5b(콘솔과 같은 결).
// 여기 적은 기능은 모두 지금 도는 것이다. 아직 없는 것은 「계획」 표시를 붙인다.
import type { CSSProperties } from "react";
import { Icon } from "../components/Icon.tsx";

const API = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
const NAME = "마루";
const APP_NAME = "NoticeDelta";

function Avatar({ letter, color }: { letter: string; color: string }) {
  return <span className="ava" style={{ background: color }} aria-hidden="true">{letter}</span>;
}

const tone = (c: string, t: string) => ({ "--c": c, "--c-t": t }) as CSSProperties;

export default function Home() {
  return (
    <div className="intro">
      <header className="site-head"><div className="wrap">
        <a className="wordmark" href="/"><span className="glyph" aria-hidden="true" />{NAME}</a>
        <nav aria-label="이 쪽의 차례">
          <a href="#does">맡는 일</a><a href="#make">만드는 법</a><a href="#screens">화면</a>
          <a href="#data">자료 두는 곳</a><a href="#examples">예시 서비스</a>
          <a className="btn" href={API ? "#console" : "/dashboard#demo"}>{API ? "콘솔 열기" : "데모 대시보드"}</a>
        </nav>
      </div></header>

      <section className="hero"><div className="wrap">
        <div className="hero-text">
          <h1>어떤 서비스든,<br /><span>RAG와 에이전트에 드는 일은 {NAME}가 맡습니다.</span></h1>
          <div>
            <p className="lead">앱이든 웹사이트든 자료를 넣고, 근거와 함께 찾고, 바뀐 곳만 다시 읽고, 개인정보를 지키는 일을
              부품으로 가져다 씁니다. 설정 한 장은 에이전트가 만들고, 켜기는 사람이 승인합니다.</p>
            <p className="actions">
              <a className="btn" href="#examples">예시 서비스 보기</a>
              <a className="btn ghost" href="/shop/">쇼핑몰 예시 열기</a>
            </p>
          </div>
        </div>
        <div className="shot"><img src="/console-shot.png" alt="데모 콘솔 화면" width={1440} height={1000} /></div>
      </div></section>

      <section id="does" className="sec"><div className="wrap">
        <div className="sh">
          <h2>서비스마다 새로 깔던 배관,<br /><span>{NAME}가 맡는 네 가지</span></h2>
          <p>출처를 모으는 일부터 개인정보까지, 앱이 따로 만들지 않아도 됩니다. 숫자는 지금까지 직접 잰 결과입니다.</p>
        </div>
        <ol className="bento four">
          <li className="st" style={tone("#2B59C3", "#E7EEFC")}>
            <p className="step"><span className="schip"><Icon name="source" /></span>자료 넣기</p>
            <h3>모으고 읽습니다</h3>
            <p className="say">API, 게시판, 올린 파일을 한 줄로 등록합니다. 첨부는 네트워크 없는 격리 파서가 읽습니다.</p>
            <div className="ui-bit rows">
              <p>기업마당 지원사업 공고<span className="tag api">API</span></p>
              <p>K-Startup 사업공고<span className="tag api">API</span></p>
              <p>(가상) 바람마켓 FAQ<span className="tag file">올린 파일</span></p>
              <p className="proof"><b>94%</b>첨부를 읽음(119개 중 112개)</p>
            </div>
          </li>
          <li className="st" style={tone("#1E7F4F", "#E3F4EA")}>
            <p className="step"><span className="schip"><Icon name="match" /></span>찾기</p>
            <h3>근거와 함께 찾습니다</h3>
            <p className="say">낱말로 찾기와 뜻으로 찾기(임베딩)를 섞어, 바꿔 말한 질문도 잡습니다. 결과마다 원문 위치가 붙습니다.</p>
            <div className="ui-bit">
              <p className="cap"><span>질문</span><span>근거</span></p>
              <p className="ask-line">돈 언제 돌려받아요?</p>
              <p className="hit-line"><b>환불은 언제 되나요</b><span>자주 묻는 질문</span></p>
              <p className="proof"><b>0.63 → 0.73</b>바꿔 말한 질문 30개, 상위 5개 안에 정답(서버 모델)</p>
            </div>
          </li>
          <li className="st" style={tone("#B26B00", "#FDF1DC")}>
            <p className="step"><span className="schip"><Icon name="engine" /></span>바뀐 곳만</p>
            <h3>바뀐 곳만 다시 읽습니다</h3>
            <p className="say">정정 전후를 문단과 표 행 단위로 맞추고, 바뀐 조각만 AI에 다시 보냅니다.</p>
            <div className="ui-bit compare-bars">
              <p><span>전체 재추출</span><span className="track"><i style={{ width: "100%" }} /></span></p>
              <p><span>바뀐 곳만</span><span className="track"><i className="lit" style={{ width: "28%" }} /></span></p>
              <p className="proof"><b>72%</b>토큰 덜 씀(재현율 0.91 대 0.97)</p>
            </div>
          </li>
          <li className="st" style={tone("#0E8A82", "#E0F5F3")}>
            <p className="step"><span className="schip"><Icon name="lock" /></span>개인정보</p>
            <h3>가리고, 잠그고, 두고 씁니다</h3>
            <p className="say">AI에 보내기 전에 가렸다가 되돌리고, 값은 금고에 암호화합니다. 민감한 자료는 러너가 그 자리에서 돌립니다.</p>
            <div className="ui-bit rows">
              <p>사업자 번호 <code>●●●-●●-●●●●●</code><span className="tag lock">금고</span></p>
              <p>사내 계약서<span className="tag lock">러너 안에서만</span></p>
              <p className="proof"><b>0개</b>조각 84.7만 개를 되돌려 원문과 다른 것</p>
            </div>
          </li>
        </ol>
      </div></section>

      <section id="make" className="sec"><div className="wrap">
        <div className="sh">
          <h2>에이전트가 만들고, 전부 기록되고,<br /><span>사람이 켭니다.</span></h2>
          <p>앱 주인은 Claude 같은 에이전트에게 말로 부탁합니다. 에이전트는 MCP로 설정을 쓰고, 켜기 전에 지난 기록으로 미리 돌려 봅니다.</p>
        </div>
        <ol className="flow">
          <li>
            <p className="n">1</p>
            <h3>설정 한 장</h3>
            <p>출처, 읽을 칸, 알림, 검색, 대시보드를 한 장에 적습니다.</p>
            <pre className="spec-bit">{`{ "id": "shop-help",
  "sources": [{ "id": "shop_help",
                "read": ["title", "body"] }],
  "search": { "public": {
    "origins": ["https://maru.pusan.dev"],
    "per_minute": 30 } } }`}</pre>
          </li>
          <li>
            <p className="n">2</p>
            <h3>지난 기록으로 미리보기</h3>
            <p>기록된 정정을 새 설정으로 다시 흘려, 알림이 어떻게 달라지는지 봅니다. 보내지는 않습니다.</p>
            <p className="eg">예시</p>
            <div className="outcome mini-out">
              <p className="info"><b>+4</b>생기는 알림</p>
              <p className="block"><b>−1</b>사라지는 알림</p>
            </div>
          </li>
          <li>
            <p className="n">3</p>
            <h3>승인함에서 켜기</h3>
            <p>에이전트가 켜기를 요청하면 승인함에 붙잡힙니다. 앱 주인이 미리보기를 보고 승인해야 켜집니다.</p>
            <p className="approve"><span className="pill hold">승인 기다림</span><span>shop-help 1판</span></p>
          </li>
          <li>
            <p className="n">4</p>
            <h3>기록과 다시 흘리기</h3>
            <p>수집, 추출, 판정, 에이전트 작업을 모두 남겨 같은 입력으로 다시 돌립니다.</p>
            <p className="big-num"><b>22 / 22</b>다시 흘린 실행이 같은 출력</p>
          </li>
        </ol>
      </div></section>

      <section id="screens" className="sec"><div className="wrap">
        <div className="sh">
          <h2>화면은<br /><span>둘 중 하나로 만듭니다.</span></h2>
          <p>{NAME}가 주는 블록을 골라 대시보드를 바로 쓰거나, {NAME} API를 불러 내 사이트에 직접 붙입니다.</p>
        </div>
        <div className="ways">
          <div className="way">
            <h3>블록을 골라 대시보드</h3>
            <p>다가오는 마감, 최근 바뀐 항목, 알림 추이, 검색, 출처 상태 같은 블록을 고르고 순서만 정합니다. 쿼리는 적지 않습니다.</p>
            <div className="mini" aria-hidden="true">
              <div className="tile info"><p className="lab"><span className="chip"><Icon name="match" /></span>7일 안에 바뀐 항목</p><p className="val">3</p></div>
              <div className="tile ok"><p className="lab"><span className="chip"><Icon name="eye" /></span>지켜보는 사람</p><p className="val">12</p></div>
              <div className="tile hold wide"><p className="lab"><span className="chip"><Icon name="clock" /></span>다가오는 마감</p>
                <p className="sub">(가상) 지역 창업 바우처 · D-5</p></div>
            </div>
            <a className="btn" href="/dashboard#demo">데모 대시보드 보기</a>
          </div>
          <div className="way site">
            <h3>{NAME} API로 직접 만든 웹</h3>
            <p>가상 쇼핑몰 바람마켓의 고객센터는 {NAME}와 다른 회사 사이트처럼 만들었습니다. 검색창이 {NAME}의 공개 검색을 부릅니다.
              허락한 사이트에서만, 주소마다 1분 한도 안에서 부를 수 있습니다.</p>
            <div className="browser" aria-hidden="true">
              <p className="addr"><i /><i /><i /><span>바람마켓 고객센터 (가상)</span></p>
              <div className="page">
                <p className="q">반품 언제까지 돼요</p>
                <p className="r"><b>반품은 언제까지 할 수 있나요</b>상품을 받은 날부터 7일 안에 접수할 수 있습니다.</p>
                <p className="r"><b>제5조 청약 철회</b>받은 날부터 7일 안에 청약을 철회할 수 있습니다.</p>
              </div>
            </div>
            <p className="call"><code>GET /api/public/apps/shop-help/search?q=…</code></p>
            <a className="btn" href="/shop/">바람마켓 열기</a>
          </div>
        </div>
      </div></section>

      <section id="data" className="sec"><div className="wrap">
        <div className="sh">
          <h2>자료는 민감할수록<br /><span>그 자리에 둡니다.</span></h2>
          <p>공공 출처는 {NAME}가 모아 두고 여러 앱이 같이 읽습니다. 민감한 자료는 러너가 그 기계 안에서 처리하고, {NAME}에는 개수와 지문만 보냅니다.</p>
        </div>
        <div className="lanes">
          <div className="lane">
            <h3>공공 카탈로그</h3>
            <p>여러 앱이 같이 읽는 공공 출처. 수집과 원문 맞추기를 출처마다 한 번만 합니다.</p>
            <p className="where">{NAME} 서버에서 돕니다</p>
          </div>
          <div className="lane runner">
            <h3>러너</h3>
            <p>노트북이나 기관 서버의 폴더를 지켜보며 색인, 임베딩, 판 비교, 검색을 모두 그 안에서 합니다.
              문서도 벡터도 밖으로 나가지 않습니다.</p>
            <p className="report"><span>{NAME} 콘솔에 보이는 것(예시)</span><b>문서 1건, 3조각 바뀜</b><code>지문 9f2c…e41a</code></p>
            <p className="where">그 기계 안에서 돕니다</p>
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

      <section id="examples" className="sec"><div className="wrap">
        <div className="sh"><h2>{NAME} 위에서 도는<br /><span>예시 서비스 셋</span></h2>
          <p>공공 출처, 남의 웹사이트, 사내 민감 자료. 성격이 다른 서비스가 같은 부품을 나눠 씁니다.</p></div>
        <ul className="app-tiles three">
          <li>
            <p className="who"><Avatar letter="N" color="#2B59C3" /><b>{APP_NAME}</b><span className="pill ok">운영 중</span></p>
            <p>지원사업 정정 알림. 기업마당과 K-Startup을 읽고 자격, 마감, 금액이 바뀐 사람에게만 근거와 함께 알립니다.</p>
            <p className="reads"><span className="tag api">공공 카탈로그</span><a href="/grants">써 보기</a></p>
          </li>
          <li>
            <p className="who"><Avatar letter="바" color="#2F7A86" /><b>(가상) 바람마켓 고객센터</b><span className="pill">데모</span></p>
            <p>FAQ와 이용약관을 올린 파일로 넣고, 쇼핑몰 사이트가 공개 검색으로 답을 찾습니다. 약관을 고치면 바뀐 조항만 다시 읽습니다.</p>
            <p className="reads"><span className="tag file">올린 파일</span><span className="tag api">공개 검색</span><a href="/shop/">열기</a></p>
          </li>
          <li>
            <p className="who"><Avatar letter="가" color="#6A4BC4" /><b>(가상) 가람테크 사내 문서 도우미</b><span className="pill">데모</span></p>
            <p>계약서, 회의록, 인사 규정을 노트북의 러너가 지킵니다. 개정판을 넣으면 바뀐 조항을 노트북 안에서 보여 줍니다.</p>
            <p className="reads"><span className="tag lock">러너</span></p>
          </li>
        </ul>
      </div></section>

      <section id="details" className="sec"><div className="wrap">
        <div className="sh"><h2>보이지 않는 곳에서<br /><span>챙기는 것</span></h2>
          <p>운영하다 겪은 일을 부품에 넣어 두었습니다. 앱 주인은 켜고 끄기만 합니다.</p></div>
        <ul className="details">
          <li><Icon name="token" /><b>앱마다 LLM 한도</b><p>앱마다 쓸 몫을 정하고, 넘으면 추출을 멈춥니다. 전체 하루 한도가 그 위에 있습니다.</p></li>
          <li><Icon name="alert" /><b>형식이 바뀌면 붙잡아 두기</b><p>출처가 형식을 바꾸면 정정으로 넘기지 않고, 사람이 정할 때까지 붙잡아 둡니다.</p></li>
          <li><Icon name="lock" /><b>격리 파서</b><p>PDF, HWP 같은 첨부는 네트워크 없는 컨테이너 안에서 읽습니다.</p></li>
          <li><Icon name="apps" /><b>원격 MCP</b><p>에이전트가 주소 하나로 붙어 찾기, 설정 쓰기, 미리보기를 씁니다.</p></li>
          <li><Icon name="key" /><b>도구 게이트웨이</b><p>에이전트가 밖으로 보내는 일은 사람이 확인합니다. 승인 요청은 68% 줄었습니다(직접 짠 과제 20개 파일럿).</p></li>
          <li><Icon name="bell" /><b>근거 붙은 알림</b><p>바뀐 사람에게만, 근거가 된 원문 조각을 붙여 알립니다.</p></li>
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

      <section id="console" className="open"><div className="wrap">
        <div className="open-card">
          {API ? (
            <>
              <div><h2>콘솔 열기</h2><p>내 링크로 내 앱의 콘솔을 엽니다. 링크는 이 탭에만 두고 주소에는 싣지 않습니다. 내 링크가 없으면 <a href="/grants">지원사업 알림</a>에서 먼저 만듭니다.</p></div>
              <a className="btn" href="/console">콘솔 열기</a>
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
        <a href="/privacy">개인정보 처리 안내</a><span>베타 서비스</span>
      </div></footer>
    </div>
  );
}
