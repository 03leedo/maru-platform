# 서버 하이브리드 검색과 공개 검색, 가상 쇼핑몰 고객센터 Implementation Plan (계획 2: 설계 6장의 4)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 앱 정의에서 임베딩과 공개 검색을 켤 수 있게 하고, 서버가 그 앱의 출처 조각을 키워드+임베딩(RRF)으로 찾으며, 토큰 없는 정적 웹사이트(가상 쇼핑몰 고객센터)가 그 검색을 부른다.

**Architecture:** `AppDefinition`에 선택 칸 `search`(임베딩 모델, 공개 검색의 허용 출처·한도)를 더한다. 조각 벡터는 `segment_vector` 표(모델별 float32)에 두고, 앱의 출처 조각만 훑어 견준다(앱 자료는 작다; NoticeDelta는 켜지 않는다). 공개 검색은 켠 판의 정의만 보고, Origin이 맞아야 CORS를 주며 주소마다 1분 한도를 건다. 정적 사이트는 `web/public/shop/`(Vercel)에 둔다.

**Tech Stack:** SQLAlchemy + Alembic(PostgreSQL·SQLite), FastAPI, 계획 1의 `noticedelta.embedding`, fastembed(서버는 `multilingual-e5-small`), 정적 HTML/JS.

**Spec:** `docs/superpowers/specs/2026-12-08-talk-demo-design.md` (3.2, 3.4, 6장의 4)

## Global Constraints

- 답과 화면 글은 한국어. 가상 자료만: 쇼핑몰 이름은 "바람마켓(가상)", 실제 회사·상품·다른 회사 약관 글 금지.
- 공개 검색은 **앱 관리자(주인·관리자)가 앱 정의에서 켠다**(운영자 검토 없음, 사용자 결정 2026-12-08). 켠 판에만 적용되고, `sensitive` 앱은 켤 수 없다. 공개되는 것은 그 앱 출처의 조각 글뿐이다(구독자·판정·알림·사람 정보는 어떤 경우에도 나오지 않는다). `sensitive` 앱은 API 임베딩 모델을 고를 수 없다(계획 1 `embedding.get(..., sensitive=True)`).
- API 임베딩 모델은 가짜(mock)다. 유료 API를 진짜로 켜지 않는다.
- `search`가 없는 앱(지금 앱 전부)의 내용 해시·동작은 그대로다. NoticeDelta(grant-alerts)는 임베딩을 켜지 않는다.
- 공개 검색 응답에는 내부 id(사람·토큰·조각 id)를 싣지 않는다. 본문은 지금처럼 `guard()`로 가린 뒤 자른다.
- 플랫폼 이름은 파이썬 문자열에 직접 쓰지 않는다(`web.brand`).
- 새 모듈은 `tests/test_layers.py` 표에 층을 적는다. `docs/app-schema.json`은 규격을 고치면 다시 쓴다(`test_published_schema_file_is_current`).
- 테스트는 모델을 내려받지 않는다(가짜 임베더). 테스트·린트 명령은 계획 1과 같다.
- 운영 DB(`data/dev.db`)를 머지 전 브랜치로 열지 않는다(마이그레이션이 돈다).

## Review Focus

1. 프록시 뒤라 모든 요청이 같은 주소로 보이면 주소별 한도가 곧 전체 한도가 된다 → 주소 한도와 따로 앱마다 전체 한도(분당 600)를 두고, 넘으면 429(Task 3 `test_public_search_global_cap`).
2. Origin 머리글이 없거나(서버끼리 부름, curl) 목록에 없는 사이트 → 403, CORS 머리글 없음(Task 3 `test_public_search_requires_listed_origin`).
3. 공개 검색을 끈 새 판을 미리보기로만 올린 상태 → 켠 판 기준으로 답한다(미리보기 판으로 공개를 켤 수 없다)(Task 3 `test_public_search_uses_enabled_version`).
4. 임베딩을 켰지만 서버에 fastembed가 없거나 벡터를 아직 안 만든 앱 → 키워드로만 답하고 `"vectors": false`를 싣는다(Task 2 `test_hybrid_chunks_without_vectors`).
5. FAQ처럼 접수 기간이 없는 항목이 "열림" 거르기에 빠진다 → `search`를 켠 앱의 검색은 열림을 거르지 않는다(Task 2 `test_hybrid_chunks_ignores_open_filter`).

---

## File Structure

- Modify `src/noticedelta/appspec.py` — `SearchSpec`, `PublicSearch`, `AppDefinition.search`, 검증 규칙. `docs/app-schema.json` 다시 쓰기, `docs/app-spec.md`에 칸 설명.
- Modify `src/noticedelta/db/models.py` + Create `src/noticedelta/migrations/versions/0026_segment_vector.py` — `segment_vector`.
- Create `src/noticedelta/vector_index.py` (공통) — 출처 조각 임베딩과 가까운 조각 찾기.
- Create `src/noticedelta/app_search.py` (엔진) — `hybrid_chunks`: 키워드 갈래 + 벡터 갈래 + RRF, `search_chunks`와 같은 모양의 결과.
- Create `scripts/embed_apps.py` — 켠 앱마다 벡터 채우기. Modify `deploy/systemd/noticedelta-collect.service`(수집 뒤 한 번), `deploy/setup.sh`·`deploy/autodeploy.sh`(`--extra embed`), `docs/deploy.md`.
- Modify `src/noticedelta/web/dashboard_api.py` — 앱 검색이 `search.embedding`이 있으면 `hybrid_chunks`; 공개 검색 길.
- Create `demo-data/shop/` — FAQ·배송·환불(JSON 한 장), 이용약관 1판·2판(JSON), 앱 정의 `shop-help.app.json`.
- Create `web/public/shop/index.html`, `shop.css`, `shop.js` — 가상 쇼핑몰 고객센터.

---

### Task 1: 앱 정의의 `search` 칸

**Files:** Modify `src/noticedelta/appspec.py`, `docs/app-schema.json`, `docs/app-spec.md`. Test: `tests/test_appspec.py`.

**Interfaces:**
- Produces:
  - `class PublicSearch(_Strict)`: `origins: list[str]` (1~5개, 각각 `^https://[a-z0-9.-]+(:\d+)?$` 또는 `^http://(localhost|127\.0\.0\.1)(:\d+)?$`), `per_minute: int = 30` (1~120).
  - `class SearchSpec(_Strict)`: `embedding: str | None = None` (`embedding.MODELS`의 id), `public: PublicSearch | None = None`.
  - `AppDefinition.search: SearchSpec | None = None` (없으면 해시가 그대로 — `agent`, `dashboard`와 같은 방식).
  - 검증 문제(기존 problems 목록 방식, 길 이름은 `search.…`):
    - `search.public`: `sensitivity`가 `sensitive`이면 "민감 등급 앱은 공개 검색을 켤 수 없다" (public·personal은 된다)
    - `search.embedding`: 모르는 모델이면 "고를 수 없는 임베딩 모델"; `sensitive` 앱이 바깥 API 모델이면 "sensitive 앱은 외부 모델로 보내지 않는다"

- [ ] **Step 1: Write the failing tests** (grant-alerts 정의를 복사해 고치는 기존 `problems` 도우미를 쓴다): `test_search_absent_keeps_hash`(search 없는 정의 해시 == 기존 해시), `test_public_search_refused_for_sensitive_app`(sensitive + public → 문제), `test_public_search_allowed_for_personal_app`(grant-alerts에 public만 더해도 통과, 임베딩 없이), `test_public_search_origin_shape`(`"http://evil.test"` → 문제, `"https://maru.pusan.dev"` 통과), `test_sensitive_app_refuses_api_embedding`, `test_unknown_embedding_model`, `test_public_app_with_local_embedding_ok`.
- [ ] **Step 2: Run** `uv run python -m pytest tests/test_appspec.py -q` — Expected: 새 테스트 FAIL.
- [ ] **Step 3: Implement**, 그리고 `docs/app-schema.json`을 `AppDefinition.model_json_schema(by_alias=True)`로 다시 쓰고 `docs/app-spec.md`에 `search` 절(칸, 규칙, 예)을 더한다.
- [ ] **Step 4: Run** `tests/test_appspec.py` 전부 — Expected: PASS(스키마 파일 테스트 포함).
- [ ] **Step 5: Commit** `feat: 앱 정의 search 칸 — 임베딩 모델과 공개 검색(앱 관리자가 켬, 민감 등급 제외, 허용 출처·분당 한도)`

---

### Task 2: 서버 조각 벡터와 `hybrid_chunks`

**Files:** Modify `src/noticedelta/db/models.py`; Create `src/noticedelta/migrations/versions/0026_segment_vector.py`, `src/noticedelta/vector_index.py`, `src/noticedelta/app_search.py`, `scripts/embed_apps.py`; Modify `tests/test_layers.py` (`vector_index` 공통, `app_search` 엔진), `tests/test_migrations.py`. Test: `tests/test_vector_index.py`, `tests/test_app_search.py`.

**Interfaces:**
- Consumes: 계획 1 `embedding.Embedder`, `embedding.get`; `item_tools`의 지금 판 조인(`Item.current_version_no == ItemVersion.version_no`), `_like`, `_around`, `guard`, `NEUTRALIZED`, `source_attribution`.
- Produces:
  - 모델 `SegmentVector`: `segment_id: str` (FK `segment.id`, PK 일부), `model: str` (PK 일부, String(80)), `v: bytes` (LargeBinary). 마이그레이션 `0026`이 표를 만든다.
  - `vector_index.current_segments(session, source_ids: Sequence[str]) -> Select` — 그 출처들의 지금 판 조각(`SegmentRow`)을 고르는 질의(아래 둘이 함께 쓴다).
  - `vector_index.embed_sources(session, source_ids, embedder, *, batch: int = 32) -> int` — 벡터가 없는 지금 판 조각만 `kind="passage"`로 넣고 수를 돌려준다(commit은 부르는 쪽).
  - `vector_index.nearest(session, source_ids, embedder, query, *, limit) -> list[tuple[str, float]]` — 벡터가 없으면 질문을 임베딩하지 않고 `[]`.
  - `app_search.hybrid_chunks(session, source_ids, query, *, embedder: Embedder | None, limit: int = 10, k: int = 60, pool: int = 50) -> dict` — `{"hits": [...], "attribution": [...], "vectors": bool}`. hit 모양은 `search_chunks`와 같다(item_id, title, version, segment_id, kind, where, locator, text(가린 뒤 자름), url, source). 키워드 갈래는 낱말 하나라도 든 조각(`or_` of ILIKE, 낱말 수로 순위), 벡터 갈래는 `nearest`. **열림 거르기를 하지 않는다.**
  - `scripts/embed_apps.py main(argv) -> int` — 켠 판의 정의 가운데 `search.embedding`이 있는 앱마다 `embed_sources`(그 앱의 sources). 모델은 `embedding.get(id, sensitive=app.sensitivity == "sensitive")`. fastembed가 없으면 한 줄 알리고 0으로 끝낸다(수집을 막지 않는다).

- [ ] **Step 1: Write the failing tests** (기존 `tests/test_item_tools.py`의 DB 채우기 도우미를 쓴다; 가짜 임베더는 계획 1 `test_runner_hybrid.FakeEmbedder`와 같은 낱말→축 방식으로 이 파일에 둔다):
  - `test_embed_sources_only_current_versions_and_incremental`: 판 1 조각 임베딩 → 판 2를 넣으면 다음 `embed_sources`는 판 2 조각 수만, 두 번째 호출은 0.
  - `test_nearest_scoped_to_sources`: 다른 출처의 조각은 나오지 않는다.
  - `test_hybrid_chunks_finds_paraphrase`: "반품 기한" 질문에 "교환·환불은 받은 날부터 7일 안에" 조각이 1위, `vectors is True`.
  - `test_hybrid_chunks_without_vectors`: `embedder=None` 또는 벡터 0개 → 키워드 결과, `vectors is False`.
  - `test_hybrid_chunks_ignores_open_filter`: 상태가 열림이 아닌 항목의 조각도 나온다.
  - `test_hybrid_chunks_masks_injection`: 조각 글의 지시문은 `search_chunks`처럼 가려진다.
  - `test_embed_apps_skips_without_fastembed`(find_spec을 None으로) → 0, 알림 한 줄.
  - `tests/test_migrations.py`에 0026 업·다운.
- [ ] **Step 2: Run** — Expected: FAIL (모듈 없음).
- [ ] **Step 3: Implement.** 벡터는 `array("f")` 바이트, 코사인은 길이 1 벡터의 내적(앱 출처 조각만 훑는다).
- [ ] **Step 4: Run** 새 테스트, `tests/test_item_tools.py`, `tests/test_migrations.py`, `tests/test_layers.py` — Expected: PASS.
- [ ] **Step 5: 수집 뒤 벡터 채우기**: `noticedelta-collect.service`에 `ExecStart=-/opt/noticedelta/.venv/bin/python scripts/embed_apps.py`(실패해도 수집은 성공)를 worker 다음에, `setup.sh`·`autodeploy.sh`의 `uv sync`에 `--extra embed`. `tests/test_autodeploy.py`의 uv 가짜가 인자를 보지 않는지 확인하고 돌린다. `docs/deploy.md`에 "임베딩 모델은 처음 한 번 받는다(약 0.5 GB), 메모리 확인" 한 줄.
- [ ] **Step 6: Commit** `feat: 서버 조각 벡터와 앱 하이브리드 검색 — 앱 출처만 훑기, 수집 뒤 벡터 채우기`

---

### Task 3: 앱 검색에 하이브리드, 공개 검색 길

**Files:** Modify `src/noticedelta/web/dashboard_api.py`. Test: `tests/test_dashboard_api.py`, Create `tests/test_public_search.py`.

**Interfaces:**
- Consumes: Task 1 `AppDefinition.search`, Task 2 `hybrid_chunks`, 기존 `_version`, `Limiter`, `Guard.address`, `merge_hits`.
- Produces:
  - `attach(...)`에 인자 `embedders: Callable[[str, bool], Embedder | None] | None = None` — (모델 id, sensitive) → 임베더. 기본은 모델마다 하나를 만들어 캐시하고, fastembed가 없으면 `None`. 테스트는 가짜를 준다.
  - `GET /api/apps/{app}/search`: 정의에 `search.embedding`이 있으면 `hybrid_chunks(session, [u.id for u in sources], q, embedder=…, limit=SEARCH_LIMIT)`, 없으면 지금 그대로.
  - `GET /api/public/apps/{app}/search?q=` — 토큰을 보지 않는다. 순서: q 없음/200자 넘음 → 400; 켠 판이 없거나 `search.public` 없음 → 404; `Origin`이 `public.origins`에 없음 → 403(CORS 머리글 없음); 주소 한도(`per_minute`) 또는 앱 전체 한도(`PUBLIC_APP_RATE = 600`/분) 넘음 → 429; 그 밖 200. 응답 `{"hits": [{"title","where","text","url","source"}], "vectors": bool}` (조각·항목 id를 빼고), 머리글 `Access-Control-Allow-Origin: <그 Origin>`, `Vary: Origin`, `cache-control: no-store`. 켠 판만 본다(`version` 인자 없음).

- [ ] **Step 1: Write the failing tests**:
  - `test_app_search_uses_hybrid_when_embedding_on`(가짜 임베더, 바꿔 말한 질문이 찾힘) / `test_app_search_unchanged_without_search_spec`(기존 응답 그대로).
  - `test_public_search_ok_with_listed_origin`: 200, `access-control-allow-origin` == 그 Origin, 응답에 `segment_id`·`item_id` 없음.
  - `test_public_search_requires_listed_origin`: Origin 없음 403, 다른 Origin 403, CORS 머리글 없음.
  - `test_public_search_off_or_not_public`: `search.public` 없는 앱 404, 없는 앱 404.
  - `test_public_search_uses_enabled_version`: 켠 판에 public 없음 + 미리보기 판에 public 있음 → 404.
  - `test_public_search_rate_per_address` (`per_minute=2` → 세 번째 429), `test_public_search_global_cap`(`PUBLIC_APP_RATE`를 3으로 바꿔 주소를 달리해도 네 번째 429).
  - `test_public_search_query_limits`: 빈 q 400, 201자 400.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/test_public_search.py tests/test_dashboard_api.py` 그리고 전체 — Expected: PASS.
- [ ] **Step 5: 켤 때 경고**: 앱 정의를 미리 돌려 보는 응답(콘솔이 판을 저장·켜기 전에 보는 것, `app_tools`의 검증/미리보기 결과)에 `search.public`이 새로 켜지면 경고 한 줄 "이 출처 N개(…)의 글을 허용한 사이트에서 누구나 검색할 수 있게 됩니다"를 싣는다. 테스트 `test_enabling_public_search_warns`. 
- [ ] **Step 6: Commit** `feat: 공개 검색 — 토큰 없이, 허용한 사이트에서만, 주소·앱 한도, 켤 때 경고`

---

### Task 4: 가상 쇼핑몰 자료와 고객센터 사이트

**Files:** Create `demo-data/shop/help.json`, `demo-data/shop/terms-v1.json`, `demo-data/shop/terms-v2.json`, `demo-data/shop/shop-help.app.json`, `web/public/shop/index.html`, `web/public/shop/shop.css`, `web/public/shop/shop.js`. Test: `tests/test_shop_demo.py`.

**Interfaces:**
- Consumes: Task 1 규격(앱 정의 검증), Task 3 공개 검색 응답 모양.
- 자료:
  - `help.json`: 객체 배열 40개, 칸 `id`(`faq-001`…), `category`(주문·배송·교환반품·결제·회원), `title`(질문), `body`(답, 2~4문장). 바람마켓(가상)의 배송비·출고 시각·반품 기한(받은 날부터 7일)·환불 시기 등 지어낸 값.
  - `terms-v1.json`/`terms-v2.json`: 조항 배열(칸 `id`=`art-01`…, `title`, `body`) 12조. 2판은 3곳이 바뀐다: 반품 기한 7일→14일, 적립금 유효기간 1년→6개월, 새 조항 1개(개인정보 국외 이전 없음 고지). 데모의 "약관 개정 → 바뀐 조각만" 장면.
  - `shop-help.app.json`: `sensitivity: public`, 출처 둘(`shop_help`, `shop_terms`, read는 `title`·`body`), `search: {embedding: "intfloat/multilingual-e5-small", public: {origins: ["https://maru.pusan.dev", "http://localhost:3000"], per_minute: 30}}`. engine·subjects·alerts는 검증을 통과하는 가장 작은 모양(알림은 약관 `body` 바뀜 하나).
- 사이트(`web/public/shop/`): 마루와 다른 회사 사이트처럼 보인다(자기 로고 글자 "바람마켓", 다른 색). 검색창 하나, 자주 찾는 질문 칩 4개, 결과 목록(질문 제목, 근거 글, "출처: 고객센터 FAQ · 몇째 항목"). 아래에 작게 "이 검색은 마루 공개 검색 API로 돌아갑니다(가상 쇼핑몰)". API 주소는 `index.html`의 `data-api`(기본 `https://maru-api.pusan.dev`), 앱 id `shop-help`. 실패·429·빈 결과마다 한 줄 안내. 결과 글은 `textContent`로만 넣는다(HTML로 넣지 않는다).

- [ ] **Step 1: Write the failing tests** `tests/test_shop_demo.py`: `test_shop_app_definition_validates`(`AppDefinition.model_validate` + 문제 없음), `test_help_rows_are_fileDrop_ready`(`file_drop.parse` + `propose`가 `id`를 id 칸으로 고른다, 40줄), `test_terms_v2_changes_three_articles`, `test_site_never_uses_innerhtml_for_results`(`shop.js`에 `innerHTML`이 없다).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Write** 자료, 앱 정의, 사이트.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: 손으로 확인**: 로컬 API(`scripts/web.py --demo`, 데모 DB는 scratchpad)에 두 출처를 올리고 앱 정의를 넣어 켠 뒤(콘솔 API 또는 `app_registry`), 가짜가 아닌 e5-small로 `scripts/embed_apps.py`를 돌리고, `web`의 `npm run dev`로 띄운 `/shop/`(`data-api`를 `http://localhost:8010`으로 바꾼 로컬 사본)에서 "반품 언제까지 돼요"를 찾는다. 약관 2판을 올린 뒤 콘솔의 바뀐 곳에 3조각이 나오는지 본다. 캡처를 보낸다. (서버에 실제로 올리는 것은 계획 3 "서버 데모 준비"에서 한다.)
- [ ] **Step 6: Commit** `feat: 가상 쇼핑몰(바람마켓) 고객센터 — 자료, 앱 정의, 공개 검색을 부르는 정적 사이트`
