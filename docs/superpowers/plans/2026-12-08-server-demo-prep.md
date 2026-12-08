# 서버 데모 준비 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 실제 서버(maru-api.pusan.dev)에 발표용 예시 서비스(쇼핑몰 고객센터, 사내 문서 도우미)와 데모 소유자를 넣는다. 한 번 돌리는 스크립트로, 다시 돌려도 같다.

**Architecture:** `noticedelta.talk_demo.seed_talk(session, …)`가 쇼핑몰 출처 둘(`file_drop`, json)을 등록하고 FAQ와 약관 1판을 올리고, 앱 `shop-help`(공개 검색)와 `company-docs`(민감, 러너 보고용)를 넣고 켠다. 소유자는 새 사람(토큰은 한 번만 보여 준다). 올린 판은 기존 수집 타이머가 조각으로 만들고 `embed_apps.py`가 벡터를 채운다. 약관 2판은 발표 중 콘솔에서 직접 올린다(개정 장면).

**Tech Stack:** SQLAlchemy, 기존 `user_sources`·`app_registry`·`people`.

**Spec:** `docs/superpowers/specs/2026-12-08-talk-demo-design.md` (6장의 4 나머지와 5)

## Global Constraints
- 데모 자료는 모두 지어낸 것. 제목에 "(가상)".
- 토큰 원문은 스크립트가 터미널에 한 번 찍을 뿐 파일·로그·DB에 남기지 않는다(DB에는 해시만).
- 운영 DB는 사용자가 VM에서 sudo로 돌린다. 내가 운영 DB를 직접 열지 않는다.
- 유료 모델 없음. 서버 임베딩은 e5-small.

## Review Focus
- 두 번 돌리면: 출처·판·앱·사람이 늘지 않고 토큰을 다시 찍지 않는다.
- 이미 다른 사람이 같은 출처 id를 가졌으면: 덮지 않고 멈춘다.
- 앱 정의가 검증을 못 지나면: 아무것도 커밋하지 않는다.

---

### Task 1: seed_talk
**Files:** Create `src/noticedelta/talk_demo.py`, `scripts/seed_talk.py`, `demo-data/company-docs.app.json`. Test `tests/test_talk_demo.py`. `tests/test_layers.py`에 `talk_demo`를 앱 층으로.

**Interfaces:** `seed_talk(session, *, root: Path, now: datetime, owner_token: str | None = None) -> dict` → `{"owner": person_id, "token": str | None, "sources": {id: drops}, "apps": [id@version]}`. `token`은 사람을 새로 만들 때만. 다시 돌릴 때는 `TALK_OWNER_TOKEN`으로 소유자를 밝힌다.

- [ ] 실패하는 테스트: 처음 돌리면 토큰이 나오고 출처 둘·판 둘·켠 앱 둘. 두 번째는 토큰 None, 개수 그대로. 남의 출처면 `SourceTaken`. 남의 앱·거둔 출처·틀린 토큰도 멈춘다.
- [ ] 구현, 통과, 커밋.

### Task 2: 서버에서 돌리기 (사용자)
- [ ] 머지 → 자동 배포. VM 메모리(`free -m`)와 `noticedelta-collect` 로그에서 embed 단계 확인.
- [ ] 사용자가 터미널 탭에서 `ssh -t maru-platform "sudo …seed_talk.py"`. 토큰은 사용자만 본다.
- [ ] 수집 타이머가 돈 뒤 `https://maru.pusan.dev/shop/`에서 검색이 되는지 본다.
- [ ] `docs/deploy.md`의 저장소 주소를 `03leedo/maru-platform`으로.
