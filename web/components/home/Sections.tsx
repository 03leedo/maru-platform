// 첫 페이지의 세 단락. 발표(talk/b)에도 같은 부품으로 그린다.
import { Icon } from "../Icon.tsx";

const NAME = "마루";

export function DataSection() {
  return (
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
  );
}

export function DetailsSection() {
  return (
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
  );
}

export function DontSection() {
  return (
    <section id="dont" className="sec"><div className="wrap">
      <div className="sh"><h2>{NAME}가 하지 않는 일</h2><p>경계를 먼저 정해 두면 앱 주인이 무엇을 맡길지 고르기 쉽습니다.</p></div>
      <ul className="dont">
        <li><b>남의 앱 서버를 돌리지 않습니다</b><p>앱의 화면과 서버는 앱 주인이 둡니다. {NAME}는 부품과 읽기 API를 줍니다.</p></li>
        <li><b>원문을 밖으로 보내지 않습니다</b><p>민감 등급 자료는 밖의 모델로 보내지 않고, 가리기를 끌 수 없습니다.</p></li>
        <li><b>사람 확인 없이 켜지 않습니다</b><p>에이전트가 만든 설정은 지난 기록으로 미리 돌리고, 켜기는 사람이 승인합니다.</p></li>
      </ul>
    </div></section>
  );
}
