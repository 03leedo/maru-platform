# 플랫폼 콘솔과 소개 홈 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 소개 홈(`/`)과 앱 소유자용 콘솔(주의할 일 → 내 앱, 앱 상세, 출처, 승인함)을 A안 "정정 대비표" 디자인으로 만들고, 데모 DB에서 모두 채워 보이게 한다.

**Architecture:** 서버 렌더링 그대로. 계산은 `web/console.py`(순수 함수 + DB에서 모으기), 화면은 `templates/site.html`(공통 머리) → `templates/console/*.html`(왼쪽 메뉴 틀)과 `templates/home.html`. CSS는 `web/static/console.css` 한 파일. 구독자 화면(`base.html`을 쓰는 것)은 건드리지 않는다.

**Tech Stack:** FastAPI, Jinja2, HTMX(지금처럼), SQLAlchemy, pytest, ruff, uv.

**Spec:** `docs/superpowers/specs/2026-11-30-platform-console-design.md`

## Global Constraints

- 작업은 `C:\dev\noticedelta-console`(브랜치 `feat/platform-console`)에서만. `C:\dev\noticedelta`의 브랜치를 바꾸지 않는다. `data/dev.db`를 열지 않는다(`open_db()`가 마이그레이션한다). 화면 확인은 데모 DB로.
- LLM을 부르지 않는다. 외부로 사용자 정보·원문을 보내지 않는다.
- 색: paper `#FCFCFA`, ink `#1B1F24`, soft `#646A72`, rule `#E2E0DA`, tint `#F6F3EE`, fix `#B3261E`(바뀐 것과 주의할 것에만), after `#1F4FA8`(바뀐 뒤의 값), ok `#2B6B3F`(드물게).
- 글꼴: 쪽 제목·큰 숫자 Hahmlet 600, 그 밖 IBM Plex Sans KR 400·500·600, Google Fonts. 없으면 시스템 고딕. 본문 16px/1.65, 작은 글 14px, 쪽 제목 30px, 소개 홈 첫 제목 50px. `word-break: keep-all`.
- 모서리 6~8px, 그림자 없음, 선 하나로 나눈다. 카드 더미 대신 줄 목록과 표. 움직임 없음(`<details>`만). 키보드 초점 2px ink 윤곽선.
- 바뀐 것은 어디서나 같은 무늬: `<s class="before">전</s> → <strong class="after">후</strong>`.
- 모든 새 쪽에 `<meta name="referrer" content="no-referrer">`.
- 글: 한국어 문장, 대문자 꼬리표·가운뎃점으로 이은 꼬리표 줄·단추 글 끝의 "→"를 쓰지 않는다. 연구 숫자는 조건과 함께(예: "토큰 72% 덜(재현율 0.91, B2 0.97)").
- 시각은 한국 시간으로 보인다(`kst` 필터).
- 콘솔은 그 사람이 소유자인 앱만 보인다. 남의 앱은 404.
- **이름**: 플랫폼 이름은 `src/noticedelta/web/brand.py`의 `PLATFORM_NAME = "마루"`, `PLATFORM_LATIN = "Maru"`, 앱 이름은 `APP_NAME = "NoticeDelta"`. 새 템플릿과 시험은 이 상수(`BRAND` 문맥, `from noticedelta.web import brand`)로만 이름을 쓰고 글자를 직접 적지 않는다. 소개 홈과 콘솔은 플랫폼 이름, 구독자 화면(`base.html`)은 앱 이름 그대로.
- 새로 바꾸는 동작을 넣지 않는다(판 비교, 파일 올리기·거두기, 승인함의 결정만).

## Review Focus

- 켠 판이 없는 앱(초안만 있음): 콘솔 홈·내 앱·앱 상세가 깨지지 않고, 정의는 가장 새 판으로, 상태는 "아직 켜지 않음"으로 보인다. → Task 2·3 시험.
- `enable_app`이 아닌 승인 카드(예: 문의 메일): 주의할 일 문장이 카드의 `what`으로 대신 쓰인다. → Task 1 시험.
- 스냅샷 폴더가 없거나 비었을 때(`root=None`): 수집 항목을 만들지 않고 화면이 돈다. → Task 1 시험.
- 사용자가 지은 이름(앱 제목, 출처 제목, 파일 이름)에 `<script>`: 새 틀에서도 이스케이프된다. → Task 3 시험.
- `POST /console`에 쿼리·조각(`#`)이 붙은 링크, 끝 슬래시, 하위 경로(`/p/<토큰>/alerts`): 모두 같은 토큰으로 콘솔에 간다. → Task 5 시험.

---

### Task 1: 콘솔 계산 (`web/console.py`)

**Files:**
- Create: `src/noticedelta/web/console.py`
- Test: `tests/test_console.py`

**Interfaces:**
- Produces:
  - `KINDS: tuple[str, ...] = ("approval", "outgoing", "held_alerts", "drift", "collect", "budget", "review")` — 이 순서로 정렬한다.
  - `KIND_NAMES = {"approval": "승인 기다림", "outgoing": "곧 나감", "held_alerts": "붙잡힌 알림", "drift": "출처 형식 변화", "collect": "수집 문제", "budget": "하루 한도", "review": "확인 필요 많음"}`
  - `@dataclass(frozen=True) class Item: kind: str; text: str; detail: str = ""; before: str | None = None; after: str | None = None; href: str = ""; app_id: str | None = None` (`href`는 `/p/<토큰>/` 뒤의 상대 경로: `"approvals"`, `"sources"`, `"apps/<id>#status"`, `"apps/<id>#budget"`)
  - `@dataclass class AppView: id: str; current: AppDefinition | None; latest: AppDefinition; versions: list[AppDefinitionRow]; status: dict | None; lines: list[str]` (`latest`는 켠 판, 없으면 가장 새 판)
  - `attention(apps: list[AppView], cards: list[dict], drifts: Sequence[Any], *, now: datetime) -> list[Item]` — 순수 함수. `drifts`는 `source, key, kind, changed, compared` 속성을 가진 것(=`SourceDrift`).
  - `budget_view(status: dict) -> dict` — 키 `today, daily, ratio, period, shared_today, shared_daily, shared_ratio`(ratio는 0~1로 자름, 한도가 0이면 0, 공동 몫이 없으면 `shared_*`는 None).
  - `definition_view(app: AppDefinition, sheets: Mapping[str, SourceSheet]) -> dict` — 키 `sources`(각 `id, title, read, attachments`), `fields`(각 `name, label, type, from, guide`), `subjects`(`model`, `attributes`: 각 `name, label, type`), `alerts`(`rules`: 각 `on, fields, urgent`; `channels`; `hold`).
  - `platform_sources(apps: list[AppView], catalog: Mapping[str, SourceSheet], drifts: Sequence[Any]) -> list[dict]` — 내 앱이 읽는 카탈로그 출처만. 각 `id, title, kind, readers`(각 `app_id, title, read`), `held`(각 `key, kind, changed, compared`).
  - `kst(value: datetime | str | None) -> str` — `"12월 1일 18:00"`. 시간대 없는 datetime은 UTC로 본다. None이면 `""`.
  - `collect(session: Session, person_id: str, *, now: datetime, root: Path | None, primary: str, daily: int) -> list[AppView]` — 지금 `app.py`의 `apps_page`가 하는 계산(소유자 앱, 판, `app_status`·`describe`)을 옮긴다.

- [ ] **Step 1: 실패하는 시험 쓰기** — `tests/test_console.py`에 `AppView`를 손으로 만들어 넣는 순수 시험(DB 없음). `latest`는 `grants.APP`을 `model_copy(update=...)`로 바꿔 만든다. 상태 dict는 `app_status`가 내는 모양을 그대로 쓴다(`collect`, `drift_held`, `attachments`, `fields`, `alerts`, `budget`).

```python
def test_attention_orders_kinds_and_reads_each_condition():
    items = attention(
        [
            view(
                "w",
                status=st(
                    held=1,
                    today=16_000,
                    daily=20_000,
                    failed={"bizinfo": 1},
                    gap=13.0,
                    fields={"ok": 6, "needs_review": 4},
                ),
            )
        ],
        [
            card("enable_app", "held", app_id="w", version=3),
            card("send_inquiry", "approved", what="문의 메일을 보낸다"),
        ],
        [drift("kstartup", "biz_trgt_age", changed=32, compared=40)],
        now=T0,
    )
    assert [i.kind for i in items] == [
        "approval",
        "outgoing",
        "held_alerts",
        "drift",
        "collect",
        "collect",
        "budget",
        "review",
    ]
    assert "「(가상) 지킴이」 판 3을 켜려 합니다" in items[0].text and items[0].href == "approvals"
    assert "문의 메일을 보낸다" in items[1].text  # enable_app이 아닌 카드는 what으로
    assert "40개 중 32개" in items[3].text and items[3].href == "sources"
    assert items[6].href == "apps/w#budget" and "16,000 / 20,000" in items[6].text


def test_attention_thresholds():
    assert not kinds(st(today=15_999, daily=20_000))  # 79.995%: 없음
    assert kinds(st(today=16_000, daily=20_000)) == ["budget"]  # 80%
    assert not kinds(st(gap=12.0)) and kinds(st(gap=12.1)) == ["collect"]
    assert not kinds(st(fields={"ok": 7, "needs_review": 3}))  # 30%: 없음
    assert kinds(st(fields={"ok": 6, "needs_review": 4})) == ["review"]


def test_attention_is_empty_without_problems_and_without_snapshots():
    assert attention([view("w", status=st())], [], [], now=T0) == []
    assert attention([view("w", status=st(collect=None))], [], [], now=T0) == []
    assert attention([view("w", status=None)], [], [], now=T0) == []  # 켠 판이 없음


def test_attention_ignores_drift_on_sources_no_app_reads_and_dedupes():
    two = [
        view("a", status=st(failed={"kstartup": 1})),
        view("b", status=st(failed={"kstartup": 1})),
    ]
    items = attention(two, [], [drift("kstartup", "x"), drift("nowhere", "y")], now=T0)
    assert [i.kind for i in items] == ["drift", "collect"]  # 같은 수집 문장은 한 번


def test_enable_request_shows_alert_fields_before_and_after():
    # 켠 판의 알림 필드 [deadline], 요청 판 [deadline, amount] → before "마감일", after "마감일, 지원 금액"
    ...


def test_budget_view_and_kst():
    assert budget_view(st(today=18_400, daily=20_000))["ratio"] == 0.92
    assert budget_view(st(today=5, daily=0))["ratio"] == 0
    assert kst(datetime(2026, 12, 1, 9, tzinfo=UTC)) == "12월 1일 18:00"
    assert kst("2026-12-01T09:00:00+00:00") == "12월 1일 18:00" and kst(None) == ""


def test_definition_view_reads_labels_and_where_values_come_from():
    d = definition_view(APP, CATALOG)
    assert d["sources"][0]["title"] == CATALOG["bizinfo"].title
    deadline = next(f for f in d["fields"] if f["name"] == "deadline")
    assert deadline["label"] == "마감일" and deadline["from"] == "출처 값(apply_end)"
    assert any(f["from"] == "글에서 뽑음" for f in d["fields"])


def test_platform_sources_lists_readers_and_held_keys(): ...  # 두 앱이 kstartup을 읽으면 readers 둘, held에 biz_trgt_age
```

  `test_enable_request_shows_alert_fields_before_and_after`와 `test_platform_sources_lists_readers_and_held_keys`는 주석의 값으로 단언을 채운다. 알림 필드가 같으면 before/after는 None이고 detail에 `"판 2 대비 고친 곳 N곳"`(`app.changed_paths` 개수)을 적는다.

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_console.py -q` → `ModuleNotFoundError: noticedelta.web.console`.
- [ ] **Step 3: 구현** — 문장은 설계 문서 "콘솔 홈" 표와 `app_status.describe`의 말투를 따른다. 승인 카드의 detail: held면 `"{kst(decide_by)}까지 승인하지 않으면 버립니다"`, approved면 `"{kst(commit_after)}에 나갑니다. 그 전에 취소할 수 있습니다"`. `enable_app` 카드의 앱 제목과 판 본문은 `apps`의 `versions`에서 찾는다(못 찾으면 `card["what"]`). 필드 종류 이름: `datetime 날짜·시각, amount 금액, ruleset 자격 규칙, list 목록, text 글`. `changed_paths`와 `_full`은 `app.py`에서 `console.py`로 옮기고 `app.py`가 가져다 쓴다(순환 가져오기를 피한다).
- [ ] **Step 4: 통과 확인** — `uv run pytest tests/test_console.py tests/test_app_console.py -q` → PASS.
- [ ] **Step 5: 커밋** — `git add src/noticedelta/web/console.py src/noticedelta/web/app.py tests/test_console.py && git commit -m "콘솔 계산: 주의할 일, 예산, 정의, 플랫폼 출처"`

### Task 2: 공통 머리·CSS·콘솔 홈

**Files:**
- Create: `src/noticedelta/web/brand.py`, `src/noticedelta/web/static/console.css`, `src/noticedelta/web/templates/site.html`, `src/noticedelta/web/templates/console/base.html`, `src/noticedelta/web/templates/console/home.html`
- Modify: `src/noticedelta/web/app.py` (`create_app` 인자, `StaticFiles`, 새 경로, 공통 콘솔 문맥), 머리 주석의 경로 목록
- Test: `tests/test_console.py`

**Interfaces:**
- Consumes: Task 1의 `collect`, `attention`, `kst`, `KIND_NAMES`.
- Produces:
  - `create_app(..., snapshots: Path | None = None, demo_link: str | None = None)` — `snapshots`가 없으면 `snapshots_root()`. `demo_link`는 Task 5·6이 쓴다.
  - `app.mount("/static", StaticFiles(directory=STATIC), name="static")`, `STATIC = Path(__file__).parent / "static"`.
  - 내부 함수 `console_ctx(s, token, person_id) -> dict` — 키 `token, apps, items, cards, counts`(`counts = {"attention": len(items), "approvals": held 카드 수}`), `as_of`(`kst(now())`). 모든 콘솔 쪽이 이것을 문맥에 섞는다.
  - `env.filters["kst"] = kst`, `common["BRAND"] = brand` (모듈 그대로: `BRAND.PLATFORM_NAME` 등)
  - `GET /p/{token}/console` → `console/home.html`
  - `site.html` 블록: `title`, `head`, `body`. `console/base.html` 블록: `page_title`, `content`; 메뉴 항목의 `aria-current="page"`는 문맥 `nav`(`"home" | "apps" | "sources" | "approvals"`)로 정한다.

- [ ] **Step 1: 실패하는 시험 쓰기** — `tests/test_console.py`에 웹 시험 fixture를 더한다(`test_app_console.py`의 `env`처럼: 임시 DB, 소유자·남, `my-watch` 판 1 켬·판 2 초안, `create_app(..., snapshots=None)`).

```python
def test_console_home_shows_attention_then_apps(web):
    client, token, other_token = web.client, web.token, web.other
    page = client.get(f"/p/{token}/console").text
    assert "주의할 일" in page and "내 앱" in page and "my-watch" in page
    assert page.index("주의할 일") < page.index("내 앱")
    assert 'href="/static/console.css"' in page and 'content="no-referrer"' in page
    assert brand.PLATFORM_NAME in page and f'href="/p/{token}"' in page  # 앱 화면으로 가는 길
    assert "my-watch" not in client.get(f"/p/{other_token}/console").text
    assert "아직 만든 앱이 없습니다" in client.get(f"/p/{other_token}/console").text
    assert client.get("/p/nope/console").status_code == 404


def test_console_home_with_nothing_to_do_says_so(web):
    assert "지금 확인할 일이 없습니다" in web.client.get(f"/p/{web.token}/console").text


def test_console_home_counts_a_held_alert(web):
    add_held_alert(
        web.factory, "my-watch"
    )  # OutboxAlert(status="held", app_id="my-watch", app_version=1)
    page = web.client.get(f"/p/{web.token}/console").text
    assert "붙잡힌 알림" in page and f'href="/p/{web.token}/apps/my-watch#status"' in page


def test_an_app_with_drafts_only_still_renders(web):
    register_draft_only(web.factory, web.owner_id, "draft-only")  # 켜지 않은 판 1
    page = web.client.get(f"/p/{web.token}/console").text
    assert "draft-only" in page and "아직 켜지 않음" in page


def test_static_css_is_served(web):
    r = web.client.get("/static/console.css")
    assert r.status_code == 200 and "#B3261E" in r.text
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_console.py -q -k "console_home or drafts_only or static"` → 404.
- [ ] **Step 3: 구현**
  - `site.html`: `lang="ko"`, 문자 집합, 뷰포트, no-referrer, Google Fonts `<link>`(Hahmlet 600, IBM Plex Sans KR 400;500;600, `display=swap`), `/static/console.css`, htmx(지금 `base.html`과 같은 주소).
  - `console/base.html`: 왼쪽 메뉴(글자 표지 `{{ BRAND.PLATFORM_NAME }}` + 작은 "콘솔", 주의할 일(수), 내 앱, 출처, 승인함(수), 선 아래 "내 지원사업({{ BRAND.APP_NAME }})" `/p/<토큰>`), 본문 `<main>`. 메뉴의 수는 0이면 숨긴다. 쪽 `<title>`은 `"<쪽 이름> · {{ BRAND.PLATFORM_NAME }} 콘솔"`.
  - `console/home.html`: 제목, 기준 시각(`as_of`, "· 지난 7일"), 항목 줄(종류 · 문장과 자세히(before/after가 있으면 대비 무늬) · 링크), 빈 경우 문장, 그 아래 "내 앱" 표(설계 문서의 네 칸). 링크 글은 항목 종류별로 "승인함에서 보기", "출처 보기", "상태 보기", "예산 보기".
  - `console.css`: Global Constraints의 값. 860px보다 좁으면 메뉴가 위쪽 가로 줄(넘치면 가로로 밀기)이 되고, 표는 `overflow-x: auto` 상자 안에서만 가로로 민다. 포커스 윤곽선. 소개 홈용 클래스는 Task 5에서 더한다.
- [ ] **Step 4: 통과 확인** — `uv run pytest tests/test_console.py tests/test_web.py tests/test_app_console.py -q` → PASS.
- [ ] **Step 5: 커밋** — `git commit -m "콘솔 홈: 주의할 일과 내 앱, 공통 틀과 CSS"`

### Task 3: 내 앱과 앱 상세

**Files:**
- Create: `src/noticedelta/web/templates/console/apps.html`, `src/noticedelta/web/templates/console/app.html`
- Delete: `src/noticedelta/web/templates/apps.html`, `src/noticedelta/web/templates/app.html`
- Modify: `src/noticedelta/web/app.py` (`apps_page`, `app_page`가 새 틀과 `console_ctx`를 쓴다), `tests/test_app_console.py`
- Test: `tests/test_console.py`, `tests/test_app_console.py`

**Interfaces:**
- Consumes: Task 1 `definition_view`, `budget_view`, `changed_paths`; Task 2 `console_ctx`.
- Produces: `app.html` 문맥 키 `view`(AppView), `definition`(definition_view), `budget`(budget_view 또는 None), `versions, a, b, result, changes, note`(지금과 같은 이름), `raw`(정의 JSON 문자열, `json.dumps(..., ensure_ascii=False, indent=2)`). 앵커 id: `status`, `definition`, `versions`, `budget`.

- [ ] **Step 1: 시험 고치고 더하기**
  - `test_app_console.py::test_owner_sees_apps_and_two_versions_side_by_side`: `"켠 판 1"`·`"판 2개"`는 새 내 앱 쪽의 문구(`"판 1 켜 있음"`, `"판 2개"`)로 바꾸고, 비교 결과의 단언(`<code>title</code>`, `고친 지킴이`, `새로 생긴 알림 3개`, `깨진 시험`, 404, 같은 판, 없는 판, `runs`)은 그대로 둔다.
  - 새 시험:

```python
def test_app_detail_shows_definition_budget_and_versions(web):
    page = web.client.get(f"/p/{web.token}/apps/my-watch").text
    for anchor in ('id="status"', 'id="definition"', 'id="versions"', 'id="budget"'):
        assert anchor in page
    assert "pblancNm" in page and "마감일" in page and "출처 값(apply_end)" in page
    assert "하루 한도" in page and "/ 20,000" in page  # 다른 앱의 기본 한도
    assert "공동 몫" in page
    assert "<details>" in page  # 원본 JSON


def test_compare_uses_the_ledger_pattern(web):
    page = web.client.get(f"/p/{web.token}/apps/my-watch?a=1&b=2").text
    assert '<s class="before">' in page and '<strong class="after">(가상) 고친 지킴이' in page


def test_user_titles_are_escaped_in_console(web):
    register_draft_only(web.factory, web.owner_id, "xss-app", title="<script>x</script>")
    page = web.client.get(f"/p/{web.token}/apps").text
    assert "<script>x</script>" not in page and "&lt;script&gt;" in page
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_console.py tests/test_app_console.py -q` → 새 시험 FAIL.
- [ ] **Step 3: 구현** — 설계 문서 "앱 상세"대로. 상태 문장 줄 중 문제 줄에는 정정 점을 붙인다(그 앱의 `attention` 항목과 같은 조건: Task 1의 `attention([view], [], drifts, now=...)` 결과가 비어 있지 않은 종류). 판 표의 상태: 켠 판 `"켜 있음"`, `enabled_at`이 있으면 `"켠 적 있음"`, 아니면 `"초안"`. 비교의 고친 자리는 표(경로 `<code>` · 판 a `<s class="before">` · 판 b `<strong class="after">`), 40곳까지(지금과 같다). 예산에는 "한도를 바꾸려면 에이전트에게 말합니다. 올리는 것은 승인함에서 확인합니다." 내 앱 쪽은 앱마다 제목·id·켠 판·판 수·상태 문장 전부·상세로 가는 링크.
- [ ] **Step 4: 통과 확인** — `uv run pytest -q` → PASS.
- [ ] **Step 5: 커밋** — `git commit -m "내 앱과 앱 상세: 정의, 판 대비표, 예산을 콘솔 틀로"`

### Task 4: 출처와 승인함

**Files:**
- Create: `src/noticedelta/web/templates/console/sources.html`, `src/noticedelta/web/templates/console/approvals.html`
- Delete: `src/noticedelta/web/templates/sources.html`, `src/noticedelta/web/templates/approvals.html`
- Modify: `src/noticedelta/web/app.py` (`sources_page`, `approvals`)
- Test: `tests/test_console.py` (기존 `test_user_sources.py`·`test_file_drop.py`·`test_gateway*.py`의 웹 단언이 있으면 새 문구로 맞춘다)

**Interfaces:**
- Consumes: Task 1 `platform_sources`, `kst`; Task 2 `console_ctx`; `noticedelta.sources.CATALOG`; `drift.pending`.
- Produces: `sources.html` 문맥 키 `platform`(platform_sources), `sources`(지금 `rows`와 같은 모양), `max_mb`. `approvals.html`은 지금 문맥 그대로 + `console_ctx`.

- [ ] **Step 1: 실패하는 시험 쓰기**

```python
def test_sources_page_lists_platform_sources_read_by_my_apps(web):
    add_drift(web.factory, "kstartup", "biz_trgt_age", changed=32, compared=40)
    page = web.client.get(f"/p/{web.token}/sources").text
    assert "기업마당" in page and "K-Startup" in page and "my-watch" in page
    assert "biz_trgt_age" in page and "40개 중 32개" in page
    assert "내가 등록한 출처가 없습니다" in page


def test_approvals_moved_into_console_and_show_kst(web_with_gateway):
    held = request_enable(web_with_gateway, "my-watch", 2)  # enable_app → held
    page = web_with_gateway.client.get(f"/p/{web_with_gateway.token}/approvals").text
    assert 'class="console' in page and "승인" in page and "거절" in page
    assert kst(held["decide_by"]) in page and "(UTC)" not in page
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_console.py -q -k "sources_page or approvals_moved"` → FAIL.
- [ ] **Step 3: 구현** — 출처 쪽: 위 "내 앱이 읽는 플랫폼 출처" 표(이름 · 종류 · 읽는 앱과 키 · 붙잡은 키: 키, 어떻게 바뀌었나(`emptied` 비었음, `filled` 새로 채워짐, `changed` 바뀜), "비교 N개 중 M개"), 아래 "내 출처"(지금 `sources.html`의 폼·판 표·경고를 그대로 옮김). 승인함: 지금 내용을 새 틀로, 시각은 `kst`, 경고 줄은 `class="warn"`(정정 빨강 왼쪽 선). 폼 동작과 주소는 그대로.
- [ ] **Step 4: 통과 확인** — `uv run pytest -q` → PASS.
- [ ] **Step 5: 커밋** — `git commit -m "출처와 승인함을 콘솔 틀로, 플랫폼 출처와 형식 변화 보이기"`

### Task 5: 소개 홈, `/grants`, `POST /console`

**Files:**
- Create: `src/noticedelta/web/templates/home.html`
- Modify: `src/noticedelta/web/app.py` (`/` → 소개, `/grants` → 조건 입력, 지우기 뒤 `/grants?deleted=1`, `POST /console`, 링크 해석 함수), `src/noticedelta/web/templates/form.html`(지우기 안내가 `/grants`에서도 보이게, 지금 그대로면 손대지 않는다), `src/noticedelta/web/templates/mine.html`(링크 줄의 "내 앱"·"내 출처"를 "앱 콘솔" 하나로: `/p/<토큰>/console`), `src/noticedelta/web/static/console.css`(소개 홈 클래스)
- Test: `tests/test_web.py`, `tests/test_console.py`

**Interfaces:**
- Produces: `token_from_link(text: str) -> str` (모듈 수준, `app.py`) — `invite_open`의 해석을 뽑은 것. 쿼리·조각을 버리고, 경로에 `/p/`가 있으면 그 뒤 첫 마디, 없으면 앞뒤 `/`를 뗀 경로. `invite_open`도 이것을 쓴다.
  - `GET /` 문맥: `demo_link`(Task 2의 인자). `GET /grants`: 지금 `home`의 문맥 그대로.

- [ ] **Step 1: 시험 고치고 더하기**
  - `test_web.py::test_home_shows_the_profile_form`: 주소를 `/grants`로. 지우기 시험의 이동 단언을 `/grants?deleted=1`로.
  - 새 시험:

```python
def test_intro_home_is_the_platforms_not_the_apps(env):
    page = client(env).get("/").text
    assert f"앱은 설정 한 장, 나머지는 {brand.PLATFORM_NAME}가 합니다" in page
    assert f"<title>{brand.PLATFORM_NAME}" in page
    assert "문의처도 알리기" in page and "120건" in page and "80건" in page  # 판 대비표(F15)
    assert 'id="apps"' in page and brand.APP_NAME in page and 'href="/grants"' in page
    assert "앱이 고른다" in page  # 엔진은 바꿔 끼울 수 있다
    for n in ("0 / 375", "72%", "68%", "94%", "22개"):
        assert n in page
    assert "재현율 0.91" in page  # 숫자에 조건을 붙인다
    assert 'action="/console"' in page  # 데모가 아니면 링크 붙여 넣기 폼


def test_platform_name_lives_in_one_place():
    # 새 템플릿에 이름 글자가 직접 적혀 있지 않다(바꿀 때 brand.py만 고친다)
    for path in (TEMPLATES / "console").glob("*.html"):
        assert brand.PLATFORM_NAME not in path.read_text(encoding="utf-8")
    for name in ("site.html", "home.html"):
        assert brand.PLATFORM_NAME not in (TEMPLATES / name).read_text(encoding="utf-8")


def test_intro_links_straight_to_demo_console(tmp_path):
    page = client(env_with(demo_link="/p/demo-console/console")).get("/").text
    assert 'href="/p/demo-console/console"' in page and 'action="/console"' not in page


def test_console_link_form_accepts_any_shape_of_my_link(env):
    c, token = client(env), make_profile(env)
    for link in (
        f"http://x/p/{token}",
        f"http://x/p/{token}/",
        f"http://x/p/{token}/alerts",
        f"http://x/p/{token}?group=near#top",
        token,
    ):
        r = c.post("/console", data={"link": link})
        assert r.status_code == 303 and r.headers["location"] == f"/p/{token}/console"
    assert c.post("/console", data={"link": "http://x/p/nope"}).status_code == 400


def test_mine_links_to_the_console(env):
    assert f'href="/p/{token}/console"' in client(env).get(f"/p/{token}").text
```

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_web.py tests/test_console.py -q` → FAIL.
- [ ] **Step 3: 구현** — `home.html`은 `site.html`을 넓히고 설계 문서 "소개 홈"의 1~7을 그 순서로, 이름은 모두 `{{ BRAND.PLATFORM_NAME }}`·`{{ BRAND.APP_NAME }}`. 제목의 조사 "가"는 상수 뒤에 그대로 붙인다(이름을 바꿀 때 조사도 함께 볼 것을 `brand.py` 주석에 적는다). 판 대비표 값: 머리 "지원사업 정정 알림 · 켠 판 대 초안 「문의처도 알리기」", 알림 필드 `<s class="before">마감일, 지원 금액, 제출 서류</s>` → `<strong class="after">마감일, 지원 금액, 제출 서류, 문의처</strong>`, 읽는 출처 "기업마당, K-Startup" 그대로, 결과 `120건`(생기는 알림) · `80건`(그중 가짜 알림, 사람 라벨) · `0`(쓴 토큰), 끝줄 "지난 정정 30건과 가상 구독자 20명으로 미리 돌렸습니다. 그래서 이 초안은 켜지 않았습니다." 흐름 여섯 단계: 출처(기업마당·K-Startup API, 게시판, 올린 파일) → 수집(6시간마다, 원문과 첨부까지 · 첨부 94%를 읽음) → 원문 맞추기(정정 전후를 문단·표 행으로 · 바뀐 글 놓침 0 / 375, 합성 정정 340건) → 엔진(앱이 고른다. 지금은 변경 영향 엔진 · 토큰 72% 덜, 전체 재추출 대비, 재현율 0.91 대 0.97) → 알림(바뀐 사람에게만, 근거 조각과 함께) → 구독자(내 정보는 금고에). 흐름 아래 한 줄: "수집과 맞추기는 출처마다 한 번, 엔진과 알림은 앱마다 따로 돕니다." 앱 목록과 공통 부품의 문장·숫자는 설계 문서 4·5번 그대로(F12 "실행 22개 모두 같음", F3 "조각 84.7만 개 불일치 0", F16 "승인 요청 68% 줄임, 내 정보 샘 0, 직접 짠 과제 20개 파일럿"). 단계 사이는 화살표, 번호 없음. 860px보다 좁으면 세로로 쌓는다.
- [ ] **Step 4: 통과 확인** — `uv run pytest -q` → PASS.
- [ ] **Step 5: 커밋** — `git commit -m "소개 홈과 콘솔 열기, 조건 입력은 /grants로"`

### Task 6: 콘솔 데모 자료

**Files:**
- Modify: `src/noticedelta/web/demo.py`, `scripts/web.py`
- Modify (저장소 밖): `C:\dev\.claude\launch.json`에 설정 하나 더하기
- Test: `tests/test_console_demo.py`

**Interfaces:**
- Consumes: Task 2 `create_app(snapshots=, demo_link=)`; `people.add_link(token=)`, `app_registry.register/enable/add_member`, `user_sources.register/drop`, `flight.open_trace/add_record`, `app_registry.usage_ref`, `agent.build_gateway`, `ToolGateway.open_session/call/inbox/discard`, `appspec.check_app`.
- Produces:
  - `DEMO_TOKEN = "demo-console"`, `DEMO_APPS = ("deadline-watch", "busan-watch")`, `DEMO_SOURCE = "f_busan"`
  - `seed_console_demo(factory: Callable[[], Session], *, now: datetime, root: Path) -> str` — 한 번만 넣을 것(사람·프로필·링크, 앱과 판, 출처와 판 둘, 형식 변화, 붙잡힌 알림)을 넣고 `refresh_console_demo`를 부른 뒤 `f"/p/{DEMO_TOKEN}/console"`을 돌려준다. 두 번 불러도 행이 늘지 않는다.
  - `refresh_console_demo(factory, *, now: datetime, root: Path) -> None` — 띄울 때마다: `root/"runs"`의 `*.json`을 지우고 지난 7일 6시간마다 28개를 다시 쓴다(파일 이름 `%Y%m%dT%H%M%S`, 로컬 시각; 모양 `{"sources": {"bizinfo": {"changed": n}, "kstartup": {...}}}`, 그중 하나는 `bizinfo`에 `"error": "timeout"`). 오늘(한국 시간 0시 이후) `deadline-watch` 사용 기록이 없으면 18,400, `busan-watch`는 2,100을 남긴다(`flight.open_trace(s, "demo-usage-<날짜>", kind="worker_run", started_at=now, config={})`). 데모 소유자의 `held` 카드 중 `decide_by <= now`는 `gate.discard(..., by="svc:demo", why="데모 기한 지남")`, 남은 `enable_app` 카드가 없고 `deadline-watch`의 켠 판이 3이 아니면 `enable_app(app_id="deadline-watch", version=3)`을 다시 부른다.
- 앱 정의(모두 `grants.APP`의 JSON을 깊이 복사해 고친다, `owner="person:<데모 소유자 id>"`):
  - `deadline-watch` "(가상) 마감 지킴이", `sensitivity: public`, `subjects: {model: everyone}`, 필드 `deadline`(`datetime`, `from: {meta: apply_end}`, 안내 "신청 마감 일시")만, 알림 `field_changed [deadline]`, 채널 `[inbox]`, 붙잡기 `{mass_impact: 20, min_confidence: 0.7}`, 표시 이름 `{deadline: 마감일}`. 판 1: 출처 `bizinfo` `[pblancNm, reqstBeginEndDe]`. 판 2: 판 1 + `kstartup` `[biz_pbanc_nm, pbanc_rcpt_bgng_dt, pbanc_rcpt_end_dt]`. 판 3: 판 2 + 필드 `amount`(`amount`, `from: extract`, 안내 "기업당 최대 지원 금액(원)", 낱말 `[지원금, 지원 규모, 지원 한도]`), 읽는 키에 `bsnsSumryCn`·`pbanc_ctnt`, 알림 `[deadline, amount]`, 표시 이름 `amount: 지원 금액`. 판 1을 켰다가 판 2를 켠다(판 3은 초안).
  - `busan-watch` "(가상) 부산 보육기업 공고 알림": 출처 `f_busan` `[사업명, 마감]`, `kstartup` `[biz_pbanc_nm, supt_regin, pbanc_rcpt_end_dt]`. 필드 `deadline`(`datetime`, `from: extract`, 안내 "신청 마감일"). 판 1 켬.
  - 출처 `f_busan`: 위 probe_file 초안 모양(`kind: source`, `status: private`, `connector: {kind: file_drop, format: csv}`, `fetch: {every_hours: 6, rate_per_second: 1}`, `item: {id: 번호, title: 사업명, url: 링크}`, 칸마다 `keys`, `terms: {license: 올린 사람이 쓸 권리를 가진 파일, quote_limit: 300}`), 제목 "(가상) 부산 창업지원단 공고 목록". 판 둘은 `tests/test_file_drop.py`의 `V1`, `V2`와 같은 모양의 (가상) 사업 셋.
  - 형식 변화: `SourceDrift(source="kstartup", key="biz_trgt_age", kind="changed", status="held", first_run=<그날 실행 이름>, last_run=같음, runs=1, changed=32, compared=40, samples=[])`.
  - 붙잡힌 알림: `OutboxAlert(idempotency_key="demo-held-1", person_id="demo-subscriber", item_id="demo-youth", payload={"message": "(가상) 마감이 12월 3일로 당겨졌습니다", "kind": "field_changed"}, status="held", held_reason="한 정정이 붙잡는 기준(20명)보다 많은 23명에게 닿음", app_id="deadline-watch", app_version=2)`.
- `scripts/web.py --demo`: `root = ROOT / "data" / "demo-snapshots"`, `link = seed_console_demo(factory, now=datetime.now(UTC), root=root)`, `print(f"데모 콘솔: http://{args.host}:{args.port}{link}")`, `create_app(..., snapshots=root, demo_link=link)`.
- `launch.json` 새 설정: 이름 `noticedelta-console-demo`, `uv --directory noticedelta-console run python scripts/web.py --demo --port 8011`, 포트 8011. 다른 설정은 건드리지 않는다.

- [ ] **Step 1: 실패하는 시험 쓰기**

```python
def test_console_demo_fills_every_screen_and_is_idempotent(tmp_path):
    factory = fresh_db(tmp_path)
    with factory() as s:
        seed_demo(s, date(2026, 12, 1))
        s.commit()
    link = seed_console_demo(factory, now=T0, root=tmp_path / "snap")
    assert link == "/p/demo-console/console"
    counts = table_counts(factory)
    seed_console_demo(factory, now=T0, root=tmp_path / "snap")
    assert table_counts(factory) == counts  # 두 번 넣어도 늘지 않는다
    for app_id in DEMO_APPS:  # 정의가 검증을 통과한다
        assert check_app(body(factory, app_id), sources=catalog_and(factory, DEMO_SOURCE)) == []
    c = TestClient(
        create_app(
            factory,
            now=lambda: T0,
            today=lambda: date(2026, 12, 1),
            snapshots=tmp_path / "snap",
            demo_link=link,
            cipher=new_cipher(),
        )
    )
    home = c.get(link).text
    for name in ("승인 기다림", "붙잡힌 알림", "출처 형식 변화", "하루 한도", "수집 문제"):
        assert name in home
    assert "18,400 / 20,000" in home
    assert "판 3" in c.get("/p/demo-console/apps/deadline-watch").text
    assert "(가상) 부산 창업지원단 공고 목록" in c.get("/p/demo-console/sources").text
    assert 'href="/p/demo-console/console"' in c.get("/").text


def test_refresh_replaces_an_expired_request(
    tmp_path,
): ...  # T0 + 25시간에 refresh → 옛 카드는 discarded, held enable_app 카드가 새로 하나
```

  `check_app`의 실제 인자 이름과 반환 모양은 `appspec.py:485`을 보고 맞춘다(문제가 없다는 뜻의 값으로 단언).

- [ ] **Step 2: 실패 확인** — `uv run pytest tests/test_console_demo.py -q` → `ImportError: seed_console_demo`.
- [ ] **Step 3: 구현** — 위 Interfaces대로. 게이트웨이는 `build_gateway(factory)`, 세션은 `open_session(s, app_id=APP.id, agent="(가상) 앱 만들기 에이전트", person_id=<소유자>, now=now)`.
- [ ] **Step 4: 통과 확인** — `uv run pytest -q` → PASS. `uv run ruff check && uv run ruff format --check` → 깨끗함.
- [ ] **Step 5: 커밋** — `git commit -m "콘솔 데모: 가상 앱 둘, 파일 출처, 주의할 일 네 가지, 7일 수집 기록"`

### Task 7: 브라우저로 확인하고 문서 맞추기

**Files:**
- Modify: `src/noticedelta/web/app.py` 머리 주석(경로 목록), `docs/app-spec.md` 10.2의 "검증 화면" 단락 뒤에 콘솔 한 줄, `README.md`에 웹 주소가 적혀 있으면 `/grants`로
- (고칠 것이 나오면) 해당 템플릿·CSS

- [ ] **Step 1: 데모 띄우기** — `preview_start {name: "noticedelta-console-demo"}`. 로그에 "데모 콘솔: …/p/demo-console/console".
- [ ] **Step 2: 넓은 화면 확인** — `/`, `/p/demo-console/console`, `/p/demo-console/apps`, `/p/demo-console/apps/deadline-watch`, `?a=2&b=3#versions`(비교 결과), `/p/demo-console/sources`(파일 올리기 한 번, 거두기 한 번), `/p/demo-console/approvals`, `/grants`를 `read_page`·스크린숏으로 본다. 콘솔 오류 0(`read_console_messages`).
- [ ] **Step 3: 좁은 화면 확인** — `resize_window {preset: "mobile"}`로 같은 쪽들. 쪽 전체의 가로 밀림이 없다(`document.documentElement.scrollWidth <= innerWidth`를 `javascript_tool`로). 끝나면 `preset: "desktop"`.
- [ ] **Step 4: 스스로 비평** — frontend-design의 기준으로 한 번 더 본다: 대비 무늬 말고 튀는 것이 없는가, 정정 빨강이 바뀐 것·주의할 것 밖에 쓰였는가, 템플릿 티(같은 카드 반복, 대문자 꼬리표)가 있는가. 고칠 것을 고치고 다시 본다.
- [ ] **Step 5: 문서와 전체 확인, 커밋** — `uv run pytest -q`, `uv run ruff check`, `uv run ruff format --check` 모두 통과. `git commit -m "콘솔 문서 맞추기와 화면 다듬기"`.
