# 콘솔과 소개 홈 다시 꾸미기 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 콘솔 다섯 쪽과 소개 홈을 안 5 "남색 한 판"과 고른 소개 홈 시안대로 다시 꾸민다. 새 그림(수집 격자, 날짜별 알림 막대, 상태 칸)은 실제 기록에서 계산한다.

**Architecture:** 서버 렌더(FastAPI + Jinja)를 그대로 쓴다. 새 그림에 쓸 자료는 `web/console.py`의 순수 함수로 계산하고, `console_ctx`가 모든 콘솔 쪽에 넘긴다. 그림 부품은 Jinja 매크로(`console/_ui.html`)로 만든다. CSS는 `web/static/console.css` 한 파일을 새 체계로 바꾼다.

**Tech Stack:** Python 3.12, FastAPI, Jinja2, SQLAlchemy, pytest, ruff, uv. 인라인 SVG 아이콘(외부 자원 없음).

**Spec:** `docs/superpowers/specs/2026-12-01-console-look-design.md`. 그림: `docs/superpowers/specs/2026-12-01-console-look-console.html`(안 5), `docs/superpowers/specs/2026-12-01-console-look-home.html`.

## Global Constraints

- 화면 글은 한국어다. 플랫폼 이름 글자는 템플릿에 적지 않고 `BRAND.PLATFORM_NAME`을 쓴다(`test_platform_name_lives_in_one_place`).
- 모든 쪽은 `<meta name="referrer" content="no-referrer">`를 유지한다. 새 외부 자원(CDN, 글꼴, 아이콘)은 더하지 않는다. SUIT는 지금 고정 주소 그대로 쓴다.
- 새 의존성은 없다.
- 지어낸 내용에는 "(예시)"를 붙인다. 연구 숫자는 지금 소개 홈의 값만 쓴다: 94%(119개 중 112개), 0 / 375(합성 정정 340건), 72%(재현율 0.91 대 0.97), 22개, 84.7만, 68%, 120건, 80건.
- 색 토큰: 남색 `#141D35`, 판 바탕 `#EEF1FA`, 파랑 `#2B59C3`, 밝은 파랑 `#4C7DF0`, 초록 `#1E8A55`, 주황 `#B26B00`, 빨강 `#B3261E`(시험이 이 값을 찾는다), 보라 `#6A4BC4`. 본문 글자 대비는 4.5:1 이상이다.
- 375px에서 가로로 밀리지 않는다. 860px 아래에서는 옆 메뉴가 위쪽 띠로 접히고, 상태 칸은 2열, 본문은 1열이다.
- 시험이 찾는 표시는 유지한다: `class="console`, `class="warn-num"`, `<s class="before">`, `<strong class="after">`, `>정상<`(정상 알약), "판 N 켜 있음", "아직 켜지 않음", "지금 확인할 일이 없습니다", "수집 기록을 볼 수 없습니다", 앵커 `id="status"`·`id="definition"`·`id="versions"`·`id="budget"`.
- `data/dev.db`를 열지 않는다. 화면 확인은 `scripts/web.py --demo`(data/demo.db)로만 한다. `C:\dev\noticedelta`에서는 브랜치를 바꾸지 않는다.

## Review Focus

1. **수집 실행 파일이 깨졌거나 출처가 빠진 실행**: JSON이 안 읽히는 파일과 내 출처 하나가 빠진 실행은 정상으로 세지 않는다. 격자의 그 칸은 `none`으로 보이고 화면은 깨지지 않는다. Task 1의 `test_run_grid_marks_missing_and_unreadable_runs`가 지킨다.
2. **알림 시각의 시간대와 기간 경계**: `sent_at`이 시간대 없는 값이든 있는 값이든, 날짜별 막대의 합은 상태 보고의 "나간 알림" 수와 같다. Task 1의 `test_alerts_by_day_sums_match_status`가 지킨다.
3. **켜지 않은 앱만 있거나 앱이 없는 사람**: 상태 칸은 0과 "없음"으로 보이고, 오른쪽 열의 막대는 빠지며, 500이 나지 않는다. Task 3의 `test_console_home_without_enabled_apps`가 지킨다.
4. **긴 앱 이름과 사용자 글**: 새 카드와 상태 칸에서도 이스케이프된다. Task 4의 `test_user_titles_are_escaped_in_new_cards`가 지킨다. 줄바꿈은 Task 6 브라우저 확인에서 본다.
5. **수집 기록 폴더가 없는 서버**: 격자 자리와 수집 칸에 "이 서버에서는 수집 기록을 볼 수 없습니다."가 보이고, 숫자를 지어내지 않는다. Task 3의 `test_console_home_warns_when_the_snapshot_folder_is_missing`(이미 있음)에 수집 칸 단언을 더한다.

---

### Task 1: 새 그림 자료 계산

**Files:**
- Modify: `src/noticedelta/app_status.py`(`_runs`의 파일 읽기를 `runs_in`으로 뽑기)
- Modify: `src/noticedelta/web/console.py`(새 함수와 상수)
- Modify: `src/noticedelta/web/app.py`(`console_ctx`에 자료를 더하고 Jinja 전역 `badge`를 등록)
- Test: `tests/test_console.py`(맨 아래 "# --- 다시 꾸미기 ---" 구역)

**Interfaces:**
- Produces:
  - `app_status.runs_in(root: Path, since: datetime, now: datetime) -> list[tuple[datetime, dict]]`: 시각 오름차순이다. 안 읽히는 파일은 `(at, {})`로 낸다. `_runs`는 이것을 써서 지금과 같은 값을 낸다.
  - `console.RunGrid`(frozen dataclass): `times: list[datetime]`, `rows: dict[str, list[str]]`(칸 값 `"ok"`·`"fail"`·`"none"`), `ok: int`, `total: int`, `last: datetime | None`
  - `console.run_grid(root: Path | None, sources: Sequence[str], *, since: datetime, now: datetime) -> RunGrid | None`: `root`가 None이면 None이다. 정상은 그 실행에 `sources`가 모두 있고 어느 것도 `error`가 없는 실행이다. `sources`가 비면 실행마다 정상이다.
  - `console.alerts_by_day(session: Session, app_ids: Sequence[str], *, now: datetime, days: int = 7) -> dict[str, list[int]]`: 앱 id마다, 그리고 `"all"`에 `days`칸을 낸다. 칸 i는 `[now-(days-i)·24h, now-(days-1-i)·24h)`이고, 마지막 칸은 now 이후도 받는다. 상태가 `sent`·`corrected`이고 `sent_at`이 있는 알림만 센다. 시간대 없는 `sent_at`은 UTC로 본다.
  - `console.severity_counts(items: Sequence[Item]) -> dict[str, int]`: 키는 `"hold"`·`"block"`·`"info"`이고 없는 것은 0이다.
  - `console.next_deadline(cards: Sequence[dict], *, now: datetime) -> dict | None`: `status == "held"`이고 `decide_by`가 있는 카드 가운데 가장 이른 것이다. `{"id", "what", "at"(ISO 문자열), "hours"(남은 시간, 내림, 0 이상)}`을 낸다.
  - `console.BADGE_COLORS = ("#2B59C3", "#F2A93B", "#12A39A", "#6A4BC4", "#D2457A", "#1E8A55")`, `console.badge(app_id: str) -> str`: `BADGE_COLORS[zlib.crc32(app_id.encode()) % 6]`
  - `console_ctx`의 새 키:
    - `grid`: 내 앱들이 읽는 출처의 합집합(처음 나온 순서)으로 계산한 RunGrid 또는 None
    - `grid_titles`: 출처 id에서 이름으로(CATALOG와 내 출처)
    - `by_day`: `alerts_by_day`의 결과
    - `sev`: `severity_counts`의 결과
    - `deadline`: `next_deadline`의 결과
    - `waiting`: held 카드 가운데 `tool == "enable_app"`인 것의 수
    - `tokens`: 켠 앱마다 `(view, budget_view(status))` 목록
  - Jinja 전역 `badge`

- [ ] **Step 1: 실패하는 시험을 쓴다**

```python
def test_runs_in_keeps_status_numbers(tmp_path):
    root = write_runs(tmp_path / "snap")
    got = app_status.runs_in(root, T0 - timedelta(days=7), T0)
    assert len(got) == 28 and got[0][0] < got[-1][0]


def test_run_grid_counts_ok_and_failed_runs(tmp_path):
    root = write_runs(tmp_path / "snap")
    fail_run(root, T0 - timedelta(hours=6 * 9), "bizinfo")  # 그 실행의 bizinfo에 error
    g = console.run_grid(root, ["bizinfo", "kstartup"], since=T0 - timedelta(days=7), now=T0)
    assert g.total == 28 and g.ok == 27
    assert g.rows["bizinfo"].count("fail") == 1 and set(g.rows["kstartup"]) == {"ok"}
    assert g.last is not None and len(g.rows["bizinfo"]) == len(g.times) == 28


def test_run_grid_marks_missing_and_unreadable_runs(tmp_path):
    root = write_runs(tmp_path / "snap", sources=("bizinfo",))  # kstartup이 빠진 실행
    (root / "runs" / "20261130T230000.json").write_text("{깨짐", encoding="utf-8")
    g = console.run_grid(root, ["bizinfo", "kstartup"], since=T0 - timedelta(days=7), now=T0)
    assert g.ok == 0 and set(g.rows["kstartup"]) == {"none"} and g.total == 29


def test_run_grid_without_root_is_none():
    assert console.run_grid(None, ["bizinfo"], since=T0, now=T0) is None


def test_alerts_by_day_sums_match_status(web):
    add_sent_alerts(
        web.factory, "my-watch", hours_ago=[1, 30, 30, 100, 167, 200]
    )  # 200시간 전은 기간 밖
    with web.factory() as s:
        days = console.alerts_by_day(s, ["my-watch"], now=T0)
    assert days["my-watch"] == [1, 0, 1, 0, 0, 2, 1] and days["all"] == days["my-watch"]
    assert sum(days["all"]) == 5  # 상태 보고(sent_at >= now-7일)의 수와 같다


def test_alerts_by_day_reads_aware_and_naive_times(web):
    add_sent_alerts(web.factory, "my-watch", hours_ago=[2], aware=True)
    add_sent_alerts(web.factory, "my-watch", hours_ago=[3], aware=False, key="n")
    with web.factory() as s:
        assert sum(console.alerts_by_day(s, ["my-watch"], now=T0)["all"]) == 2


def test_severity_counts_and_next_deadline():
    items = [
        console.Item("approval", "a"),
        console.Item("drift", "b"),
        console.Item("collect", "c"),
    ]
    assert console.severity_counts(items) == {"hold": 1, "block": 2, "info": 0}
    cards = [
        {
            "id": "x",
            "what": "앱 켜기",
            "status": "held",
            "decide_by": (T0 + timedelta(hours=14, minutes=40)).isoformat(),
        },
        {
            "id": "y",
            "what": "늦음",
            "status": "held",
            "decide_by": (T0 + timedelta(hours=20)).isoformat(),
        },
        {"id": "z", "what": "승인됨", "status": "approved", "decide_by": None},
    ]
    assert console.next_deadline(cards, now=T0) == {
        "id": "x",
        "what": "앱 켜기",
        "at": cards[0]["decide_by"],
        "hours": 14,
    }
    assert console.next_deadline([], now=T0) is None


def test_badge_is_stable_and_from_the_palette():
    assert (
        console.badge("deadline-watch") == console.badge("deadline-watch") in console.BADGE_COLORS
    )
    assert console.badge("deadline-watch") != console.badge(
        "busan-watch"
    )  # 데모 두 앱은 색이 다르다
```

`fail_run(root, at, source)`와 `add_sent_alerts(factory, app_id, *, hours_ago, aware=False, key="s")`는 시험 도우미로 쓴다. `fail_run`은 그 시각의 실행 파일에서 해당 출처에 `"error": "timeout"`을 넣는다. `add_sent_alerts`는 `status="sent"`, `sent_at=T0-h시간`인 `OutboxAlert`를 넣고, `aware=False`이면 tzinfo를 뗀다.

- [ ] **Step 2: 시험이 실패하는지 본다**

Run: `uv run pytest tests/test_console.py -k "runs_in or run_grid or alerts_by_day or severity or badge" -q`
Expected: FAIL. `runs_in`, `run_grid` 등이 없다는 AttributeError가 난다.

- [ ] **Step 3: `app_status.runs_in`을 뽑고 `_runs`가 그것을 쓰게 한다. 이어서 `console.py`에 위 함수와 상수를, `console_ctx`에 새 키를, `create_app`에 `templates.env.globals["badge"] = calc.badge`를 더한다**

`run_grid`의 시각 비교는 `app_status._local`과 같은 규칙(시간대 없는 로컬 시각)을 따른다. `alerts_by_day`는 `sa.select(OutboxAlert.app_id, OutboxAlert.sent_at).where(app_id in ..., status in (...), sent_at is not None)`로 읽는다.

- [ ] **Step 4: 시험과 기존 시험이 통과하는지 본다**

Run: `uv run pytest tests/test_console.py tests/test_app_status.py -q`
Expected: 모두 PASS. `_runs`를 쓰는 기존 시험도 그대로 통과한다. 파일 이름이 다르면 `-k app_status`로 찾는다.

- [ ] **Step 5: 커밋**

```bash
git add src/noticedelta/app_status.py src/noticedelta/web/console.py src/noticedelta/web/app.py tests/test_console.py
git commit -m "feat: 콘솔 그림 자료(수집 격자, 날짜별 알림, 상태 칸)"
```

### Task 2: 남색 틀, 그림 부품, 새 CSS

**Files:**
- Modify: `src/noticedelta/web/templates/console/base.html`(옆 메뉴 아이콘, `band` 블록, 밝은 판)
- Create: `src/noticedelta/web/templates/console/_ui.html`(매크로)
- Modify: `src/noticedelta/web/templates/console/_items.html`(왼쪽 색 테두리, 종류 알약)
- Modify: `src/noticedelta/web/static/console.css`(콘솔 부분을 새 체계로 바꾸고, 소개 홈 부분은 Task 5에서 바꾼다)
- Test: `tests/test_console.py`

**Interfaces:**
- Consumes: Task 1의 `badge`, `RunGrid`
- Produces:
  - `base.html`의 구조: `<div class="console"><nav class="side">…</nav><div class="stage"><header class="band">{% block band %}{% endblock %}</header><main class="sheet">{% block content %}{% endblock %}</main></div></div>`
  - 띠 머리는 쪽마다 `{% block band %}` 안에서 `ui.head(title, sub, actions)`와 `<div class="tiles">…</div>`로 채운다.
  - `_ui.html` 매크로(`{% import "console/_ui.html" as ui %}`):
    - `icon(name)`: 이름은 `alert`, `apps`, `source`, `inbox`, `home`, `sync`, `bell`, `token`, `clock`, `plus`. 낼 것은 `<svg class="ic" aria-hidden="true" …>`.
    - `head(title, sub="", actions=())`: actions는 `(글, href, primary: bool)` 묶음 목록이다.
    - `tile(color, icon_name, label, value, unit="", sub="")`: `caller()`로 그림을 받는다. color는 `hold|info|ok|alert|block`이다.
    - `strip(cells, label)`: 칸마다 `<i class="cell {ok|fail|none}">`를 내고, 전체에 `role="img" aria-label="{label}"`를 단다.
    - `bars(counts, label)`: 막대 높이는 최댓값 대비 %이고, `role="img" aria-label`을 단다.
    - `meter(label, used, cap, ratio, hot)`
    - `avatar(app_id, title)`: 첫 글자를 `style="background: {{ badge(app_id) }}"`로 칠한다. "(가상) "은 떼고 센다.
    - `app_card(v, per_app, by_day, token)`

- [ ] **Step 1: 실패하는 시험을 쓴다**

```python
@pytest.mark.parametrize("path", ["console", "apps", "apps/my-watch", "sources", "approvals"])
def test_every_console_page_has_the_navy_frame(web, path):
    page = web.client.get(f"/p/{web.token}/{path}").text
    assert 'class="band"' in page and 'class="sheet"' in page
    assert page.count('<svg class="ic"') >= 5  # 메뉴 아이콘 다섯
    assert 'aria-current="page"' in page


def test_items_carry_a_colored_edge_and_kind(web):
    add_held_alert(web.factory, "my-watch")
    page = web.client.get(f"/p/{web.token}/console").text
    assert 'class="item hold"' in page and 'class="kind hold">붙잡힌 알림' in page
```

- [ ] **Step 2: 실패를 본다**

Run: `uv run pytest tests/test_console.py -k "navy_frame or colored_edge" -q`
Expected: FAIL(`class="band"`가 없다).

- [ ] **Step 3: `base.html`, `_ui.html`, `_items.html`, `console.css`를 쓴다**

그림 파일 `2026-12-01-console-look-console.html`의 `.t5` 규칙이 기준이다. 머리띠의 격자는 28px, 빛은 `radial-gradient(600px 280px at 80% -20%, rgba(91,130,240,.38), transparent 70%)` 하나이고, 밝은 판은 왼쪽 위 모서리 24px로 둥글다. 860px 아래에서는 `.console`이 1열이 되고 `.side`가 가로 띠(로고와 메뉴 한 줄, 넘치면 가로 스크롤은 메뉴 안에서만)가 되며, `.tiles`는 2열이다. 초점 표시는 `:focus-visible`에 2px 밝은 파랑 윤곽선이다.

- [ ] **Step 4: 통과를 본다**

Run: `uv run pytest tests/test_console.py tests/test_app_console.py tests/test_web.py -q`
Expected: 모두 PASS.

- [ ] **Step 5: 커밋**

```bash
git add src/noticedelta/web/templates/console src/noticedelta/web/static/console.css tests/test_console.py
git commit -m "feat: 콘솔 남색 틀과 그림 부품"
```

### Task 3: 콘솔 첫 화면(주의할 일)

**Files:**
- Modify: `src/noticedelta/web/templates/console/home.html`
- Test: `tests/test_console.py`

**Interfaces:**
- Consumes: Task 1의 문맥 키(`grid`, `grid_titles`, `by_day`, `sev`, `deadline`, `waiting`, `tokens`), Task 2의 매크로

머리띠 단추는 "출처 보기"(ghost)와 "승인함 열기"다. 상태 칸 넷:

| 칸 | 값 | 아래 |
|---|---|---|
| 확인할 일 | `counts.attention`건 | 심각도 막대, "확인 {hold}, 막힘 {block}" |
| 켜 둔 앱 | 켠 앱 수, 개 | `waiting`이 있으면 "초안 {waiting}개가 승인을 기다립니다", 없으면 "초안 {켜지 않은 최신 판 수}개" |
| 수집 | `grid.ok` / `grid.total`번 정상 | 실행 격자(내 출처 전체 기준, 실행마다 칸 하나, 그 실행이 정상이면 ok, 아니면 fail) |
| 나간 알림 | `by_day.all`의 합, 개 | 7칸 막대 |

본문 2열의 왼쪽은 "먼저 볼 것"이다. 머리에 `kind_counts` 알약을 두고, 아래에 `_items.html`을 둔다. 확인할 일이 없으면 지금의 빈 상태 문장을 둔다. 오른쪽 열에는 세 칸을 쌓는다.
- 수집 기록: 출처마다 `grid_titles` 이름과 줄 격자를 두고, 범례(정상, 멈춤, 빠짐)와 "마지막 수집 {kst(last)}"를 단다.
- 오늘 토큰: `tokens`의 앱마다 막대를 두고, 공동 몫이 있으면 막대 하나를 더한다.
- 승인함: `deadline`이 있으면 "{hours}시간 남음" 칩과 `what`을 두고, 없으면 "기다리는 결정이 없습니다."를 둔다.

그 아래 "내 앱"에는 `ui.app_card`를 3열로 두고, 마지막에 "새 앱 만들기" 점선 카드를 둔다. 카드에는 "판 N 켜 있음"이나 "아직 켜지 않음", `>정상<` 또는 "확인 N" 알약, 7일 알림 막대, 오늘 토큰 막대(`warn-num`과 `hot`)를 싣는다.

- [ ] **Step 1: 실패하는 시험을 쓴다**

```python
def test_console_home_tiles_show_real_numbers(web):
    add_held_alert(web.factory, "my-watch")
    add_drift(web.factory, "kstartup", "biz_trgt_age")
    fail_run(web.tmp / "snap", T0 - timedelta(hours=6 * 9), "bizinfo")
    add_sent_alerts(web.factory, "my-watch", hours_ago=[1, 30])
    page = web.client.get(f"/p/{web.token}/console").text
    assert "확인 1, 막힘 2" in page  # 붙잡힌 알림, 형식 변화와 수집 문제
    assert (
        "27 / 28번 정상" in page and page.count("cell fail") >= 2
    )  # 수집 칸과 오른쪽 열 bizinfo 줄
    assert 'aria-label="지난 7일 알림 2개"' in page
    assert "마지막 수집" in page and "새 앱 만들기" in page


def test_console_home_rail_shows_the_next_deadline(web):
    request_enable(web, "my-watch", 2)
    page = web.client.get(f"/p/{web.token}/console").text
    assert "시간 남음" in page and "초안 1개가 승인을 기다립니다" in page


def test_console_home_without_enabled_apps(web):
    page = web.client.get(
        f"/p/{web.other}/console"
    ).text  # 앱이 없는 사람(초안만 있는 앱은 기존 시험이 본다)
    assert page.count('class="tile') == 4 and "아직 만든 앱이 없습니다" in page
```

기존 `test_console_home_warns_when_the_snapshot_folder_is_missing`에 수집 칸 단언 `page.count("수집 기록을 볼 수 없습니다") >= 2`(수집 칸과 오른쪽 열)를 더한다.

- [ ] **Step 2: 실패를 본다**

Run: `uv run pytest tests/test_console.py -k "console_home" -q`
Expected: 새 시험이 FAIL한다.

- [ ] **Step 3: `home.html`을 쓴다**

- [ ] **Step 4: 통과를 본다**

Run: `uv run pytest tests/test_console.py tests/test_app_console.py tests/test_console_demo.py -q`
Expected: 모두 PASS.

- [ ] **Step 5: 커밋**

```bash
git add src/noticedelta/web/templates/console/home.html tests/test_console.py
git commit -m "feat: 콘솔 첫 화면을 상태 칸과 수집 격자로"
```

### Task 4: 내 앱, 앱 상세, 출처, 승인함

**Files:**
- Modify: `src/noticedelta/web/templates/console/apps.html`, `app.html`, `sources.html`, `approvals.html`
- Modify: `src/noticedelta/web/app.py`(`app_page`에 그 앱의 `app_grid`, `sources_page`에 출처 줄마다 격자)
- Test: `tests/test_console.py`

**Interfaces:**
- Consumes: Task 1의 `run_grid`, `alerts_by_day` 결과(`by_day`), Task 2의 매크로
- Produces:
  - `app_page` 문맥 `app_grid`: `run_grid(snapshot_runs(), [u.id for u in view.latest.sources], since=at-WINDOW, now=at)`
  - `platform_sources`의 줄 dict에 `cells: list[str] | None` 키(전체 `grid.rows[id]`)

쪽마다 머리띠의 상태 칸:

| 쪽 | 칸 |
|---|---|
| 내 앱 | 켜 둔 앱, 초안(켜지 않은 최신 판), 지난 7일 알림(막대), 오늘 토큰(켠 앱 합/한도 합) |
| 앱 상세 | 머리에 `ui.avatar`, 이름, id, "판 N 켜 있음". 칸: 켠 판(초안 수), 지난 7일 알림(막대), 수집(`app_grid` 격자, 없으면 문장), 오늘 토큰(막대) |
| 출처 | 읽는 출처(플랫폼 출처 수), 붙잡은 키, 내 출처, 지난 7일 수집(`grid.ok`/`grid.total`) |
| 승인함 | 기다리는 결정(held 수), 가장 이른 마감(`deadline.hours`시간 남음 또는 "없음") |

- 앱 상세 본문: 차례 알약을 판 위쪽에 둔다. 각 구역은 흰 판(`.panel`)에 담는다.
- 출처 표: 줄마다 이름 아래에 그 출처의 `ui.strip`을 넣는다.
- 승인함: 카드마다 남은 시간 칩을 단다.
- 결정 단추, 폼, 문구는 지금 그대로 둔다.

- [ ] **Step 1: 실패하는 시험을 쓴다**

```python
def test_apps_page_uses_cards_with_badges(web):
    page = web.client.get(f"/p/{web.token}/apps").text
    assert f'style="background: {console.badge("my-watch")}"' in page and "판 1 켜 있음" in page
    assert "새 앱 만들기" in page


def test_app_detail_band_has_its_tiles(web):
    fail_run(web.tmp / "snap", T0 - timedelta(hours=6 * 3), "bizinfo")
    page = web.client.get(f"/p/{web.token}/apps/my-watch").text
    assert page.count('class="tile') == 4 and "cell fail" in page
    for anchor in ('id="status"', 'id="definition"', 'id="versions"', 'id="budget"'):
        assert anchor in page


def test_sources_rows_have_their_collect_strip(web):
    page = web.client.get(f"/p/{web.token}/sources").text
    assert page.count('class="strip"') >= 2 and "28 / 28번 정상" in page


def test_approvals_band_shows_count_and_time_left(web):
    request_enable(web, "my-watch", 2)
    page = web.client.get(f"/p/{web.token}/approvals").text
    assert "기다리는 결정" in page and "시간 남음" in page and "승인" in page


def test_user_titles_are_escaped_in_new_cards(web):
    register_draft_only(web.factory, web.owner_id, "xss-app", title="<script>x</script>")
    for path in ("apps", "console", "apps/xss-app", "sources"):
        page = web.client.get(f"/p/{web.token}/{path}").text
        assert "<script>x</script>" not in page
```

- [ ] **Step 2: 실패를 본다**

Run: `uv run pytest tests/test_console.py -k "cards_with_badges or band_has or collect_strip or approvals_band or escaped_in_new" -q`
Expected: FAIL.

- [ ] **Step 3: 네 템플릿과 `app.py`의 두 쪽 문맥을 쓴다**

- [ ] **Step 4: 통과를 본다**

Run: `uv run pytest -q`
Expected: 모두 PASS(지금 710 passed, 7 skipped에 새 시험이 더해진다).

- [ ] **Step 5: 커밋**

```bash
git add src/noticedelta/web/templates/console src/noticedelta/web/app.py tests/test_console.py
git commit -m "feat: 내 앱, 앱 상세, 출처, 승인함을 새 틀로"
```

### Task 5: 소개 홈

**Files:**
- Modify: `src/noticedelta/web/templates/home.html`
- Modify: `src/noticedelta/web/static/console.css`(소개 홈 부분)
- Create: `src/noticedelta/web/static/console-shot.png`(데모 콘솔 첫 화면 사진)
- Test: `tests/test_console.py`

**Interfaces:**
- Consumes: Task 2~4의 콘솔 모양(사진을 찍으려면 필요)

`2026-12-01-console-look-home.html`이 기준이다.
- 첫 화면:
  - 두 톤 제목이다. 둘째 줄 `<span>`은 "나머지는 {{ name }}가 합니다."이고, 시험이 찾는 글자가 끊기지 않게 한 요소 안에 둔다.
  - 그 옆에 소개 문장과 단추를 둔다.
  - 그 아래에는 남색 테두리 `.shot` 안에 `<img src="/static/console-shot.png" alt="데모 콘솔 화면" width="1440" height="1000">`를 넣고, 높이 560px에서 자른다.
- 여섯 단계 칸(3×2): 단계 색은 출처 파랑, 수집 초록, 원문 맞추기 보라, 엔진 주황, 알림 분홍 `#D2457A`, 구독자 청록 `#12A39A`이다.
  - 원문 맞추기, 알림, 구독자 칸의 화면 조각에는 "(예시)"를 단다.
  - 엔진 칸에는 "앱이 고른다"를 둔다.
- 미리 돌려 보기 구역: 지금 대비표의 `<s class="before">`와 `<strong class="after">`를 유지한다.
- 앱 카드 넷: 배지는 `badge` 전역으로 칠하고, NoticeDelta 카드에는 `href="/grants"`를 단다.
- 남색 공통 부품 구역: 큰 숫자 "22 / 22"를 두고, 아래 글에 "다시 흘린 실행 22개가 모두 같은 출력"을 쓴다.
- 파란 콘솔 열기 판: 데모 링크가 있으면 단추, 없으면 지금의 `action="/console"` 폼을 둔다.

- [ ] **Step 1: 실패하는 시험을 쓴다**

```python
def test_intro_home_shows_the_console_and_marks_examples(web):
    page = web.client.get("/").text
    assert 'src="/static/console-shot.png"' in page and 'alt="데모 콘솔 화면"' in page
    assert page.count("(예시)") >= 3
    assert web.client.get("/static/console-shot.png").status_code == 200
```

기존 `test_intro_home_is_the_platforms_not_the_apps`와 `test_intro_links_straight_to_demo_console`은 그대로 통과해야 한다.

- [ ] **Step 2: 실패를 본다**

Run: `uv run pytest tests/test_console.py -k intro -q`
Expected: 새 시험이 FAIL한다.

- [ ] **Step 3: `home.html`과 CSS를 쓴다. 데모 서버(이 worktree, `--demo --port 8012`)를 띄우고 사진을 찍는다**

```bash
"/c/Program Files/Google/Chrome/Application/chrome.exe" --headless=new --disable-gpu --hide-scrollbars \
  --user-data-dir="<scratchpad>/chrome-profile" --window-size=1440,1000 --force-device-scale-factor=1.5 \
  --screenshot="<repo>/src/noticedelta/web/static/console-shot.png" http://127.0.0.1:8012/p/demo-console/console
```

- [ ] **Step 4: 통과를 본다**

Run: `uv run pytest -q`
Expected: 모두 PASS.

- [ ] **Step 5: 커밋**

```bash
git add src/noticedelta/web/templates/home.html src/noticedelta/web/static tests/test_console.py
git commit -m "feat: 소개 홈을 제품 화면과 화면 조각으로"
```

### Task 6: 브라우저 확인과 문서

**Files:**
- Modify: `docs/app-spec.md`("플랫폼 콘솔 (2026-12-01)" 문단에 다시 꾸민 화면 한두 줄)
- Modify: `C:\dev\.claude\launch.json`(저장소 밖, `noticedelta-look-demo` 포트 8012)

- [ ] **Step 1: 데모 서버로 여섯 쪽을 1440px과 375px에서 연다**

쪽마다 `document.documentElement.scrollWidth === innerWidth`인지, 콘솔 오류가 없는지 확인한다. 1440px 사진으로 빈 오른쪽이 없는지 본다.

- [ ] **Step 2: 문서를 고치고 ruff와 전체 시험을 돌린다**

Run: `uv run ruff check . && uv run ruff format --check . && uv run pytest -q`
Expected: 모두 통과한다.

- [ ] **Step 3: 커밋**

```bash
git add docs/app-spec.md
git commit -m "docs: 다시 꾸민 콘솔 화면"
```
