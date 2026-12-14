"""판정 화면 (FastAPI + Jinja2 + HTMX). 가입 없이 개인 링크(추측할 수 없는 토큰)로 쓴다.

토큰은 DB에 해시로만 있다(people.py). 화면은 토큰으로 사람 ID를 찾아 그 ID로 읽는다.

/                     플랫폼 소개 홈 (이름은 brand.py)
/grants               지원사업 알림 앱: 프로필 입력과 개인정보 수집·이용 동의
/privacy              개인정보 처리 안내 (누구나)
/p/<토큰>             내 공고: 해당 · 거의 해당 · 확인 필요, 근거, 자격 변경 예정일
/p/<토큰>/list        목록 조각 (HTMX가 탭을 바꿀 때)
/p/<토큰>/edit        프로필 고치기 (선택 동의도 여기서 바꾼다)
/p/<토큰>/delete      내 정보 모두 지우기 (동의 철회)
/p/<토큰>/calendar.ics 마감일·자격 변경일 캘린더
/p/<토큰>/alerts      알림함 (정정으로 바뀐 내 판정·필드)
/p/<토큰>/alerts/<id> 알림 근거: 바뀐 원문 조각과 근거 문장
/programs/<id>        공고 상세와 변경 이력 (누구나)
/metrics              운영 지표 (Prometheus 형식, metrics_token이 있을 때만, Bearer 토큰)

플랫폼 콘솔 (앱 소유자, 이름은 brand.py):
POST /console         내 링크를 붙여 넣으면 그 콘솔로
/p/<토큰>/console     주의할 일과 내 앱
/p/<토큰>/apps        내 앱, /apps/<앱>: 정의·판 비교·상태·예산
/p/<토큰>/sources     내 앱이 읽는 플랫폼 출처와 내 출처(파일 올리기)
/p/<토큰>/approvals   승인함
/static/...           콘솔·소개 홈의 CSS
"""

from __future__ import annotations

import json
import os
import secrets
from collections.abc import Callable, Collection
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

import sqlalchemy as sa
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from noticedelta import app_registry, budgets, drift, managers, people, user_sources, vault
from noticedelta.agent import CASSETTES, DAILY_ENV, build_gateway
from noticedelta.app_tools import Preview, backtest_preview
from noticedelta.appspec import AppDefinition
from noticedelta.config import ROOT, snapshots_root
from noticedelta.db.models import (
    AgentSessionRow,
    Profile,
    ToolActionRow,
)
from noticedelta.grants import SIDO
from noticedelta.metrics import collect, prometheus_text
from noticedelta.names import FIELD_NAMES, RESULT_NAMES
from noticedelta.notify import inbox
from noticedelta.parsing import parser_from_env
from noticedelta.sources import CATALOG, file_drop
from noticedelta.sources.base import SourceError
from noticedelta.tool_gateway import ToolGateway
from noticedelta.usage import UsageLog
from noticedelta.web import brand, consent, front
from noticedelta.web import console as calc
from noticedelta.web.console import changed_paths, kst
from noticedelta.web.console import full as _full
from noticedelta.web.grants_api import attributes_from_form
from noticedelta.web.history_views import alert_evidence, program_detail
from noticedelta.web.ics import calendar
from noticedelta.web.views import GROUP_NAMES, GROUPS, OUTCOME_NAMES, humanize, my_programs

FLAG_NAMES = calc.FLAG_NAMES
ACTION_STATUS_NAMES = calc.ACTION_STATUS_NAMES


TEMPLATES = Path(__file__).parent / "templates"
STATIC = Path(__file__).parent / "static"


def token_from_link(text: str) -> str:
    """붙여 넣은 내 링크(전체 주소, 하위 경로, 쿼리·조각이 붙은 것, 토큰만)에서 토큰을 꺼낸다."""
    path = urlsplit(text.strip()).path.rstrip("/")
    return path.rsplit("/p/", 1)[-1].split("/", 1)[0] if "/p/" in path else path.strip("/")


def create_app(
    session_factory: Callable[[], Session],
    *,
    today: Callable[[], date] = date.today,
    metrics_token: str | None = None,
    contact: str | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    cipher: vault.Cipher | None = None,
    gateway: ToolGateway | None = None,
    preview: Preview | None = None,
    snapshots: Path | None = None,
    demo_link: str | None = None,
    mcp: bool = False,
    mcp_allow: Collection[str] = (),
    mcp_rate: int = 120,
    front_url: str | None = None,
    front_origins: Collection[str] = (),
    api_rate: int = 120,
    api_write_rate: int = 30,
    deploy_secret: str | None = None,
    deploy_trigger: Path | None = None,
    embedder_for: Callable[[str, bool], object] | None = None,
    door: Any = None,
) -> FastAPI:
    """cipher: 개인정보 금고의 열쇠. 없으면 NOTICEDELTA_VAULT_KEY, 그것도 없으면 개발용 열쇠 파일.

    gateway: 승인함이 쓰는 도구 게이트웨이. 없으면 에이전트 도구를 모아 만든다(효과는 워커가 실행한다).
    snapshots: 수집 기록(runs/*.json)이 있는 스냅샷 폴더. 없으면 NOTICEDELTA_SNAPSHOTS(snapshots_root).
    demo_link: 데모로 띄웠을 때 소개 홈의 "콘솔 열기"가 바로 갈 주소.
    mcp: 원격 MCP(/mcp)를 연다. mcp_allow는 앱이 없어도 붙을 수 있는 사람 id, mcp_rate는 사람마다 1분 한도
    (web/mcp_http.py).
    front_url: 떼어 낸 프론트(Vercel)의 주소. 있으면 / 는 그리로 보내고, 콘솔과 save_app이 대시보드 주소를 준다.
    front_origins: /api/를 부를 수 있는 프론트 출처, api_rate는 1분 한도, api_write_rate는 쓰기의 1분 한도
    (web/dashboard_api.py, web/console_api.py).
    deploy_secret: 있으면 배포 신호 POST /api/deploy-hook를 연다. 신호는 deploy_trigger 파일에 남는다
    (web/deploy_hook.py, 배포는 root 유닛이 한다).
    """
    cipher = cipher or vault.load_cipher(ROOT / "data" / "vault.key")
    # 원격 MCP(/mcp)도 이 게이트웨이를 쓴다: 파일을 읽을 파서와, 호출·피드백을 남길 사용 기록을 준다
    gate = gateway or build_gateway(session_factory, cipher=cipher, parser=parser_from_env(),
                                    usage=UsageLog(session_factory, client="remote"))  # fmt: skip
    run_preview = preview or backtest_preview(CASSETTES, session_factory)
    daily = int(os.environ.get(DAILY_ENV, "200000") or 200000)
    app = FastAPI(title="NoticeDelta", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    if mcp:
        from noticedelta.web.mcp_http import attach

        attach(app, gate, session_factory, allow=frozenset(mcp_allow), clock=now, rate=mcp_rate)
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]))
    env.filters["human"] = humanize
    env.filters["kst"] = kst
    env.filters["comma"] = lambda n: f"{n:,}"
    env.filters["show"] = calc.show
    env.globals["budget_view"] = calc.budget_view
    env.globals["badge"] = calc.badge
    templates = Jinja2Templates(env=env)

    def snapshot_runs() -> Path | None:
        """수집 기록 폴더. 폴더가 없으면 볼 수 없다고 알리고(주의할 일), 있는데 runs가 없으면
        수집이 한 번도 돌지 않은 것으로 센다."""
        root = snapshots or snapshots_root()
        return root if root.is_dir() else None

    from noticedelta.web import dashboard_api

    def _dashboard_url(app_id: str, version: int, body: dict | None, token: str) -> str | None:
        """떼어 낸 프론트의 대시보드. 그 판에 대시보드가 있을 때만. 토큰은 # 뒤에 둔다(프론트 서버로 가지 않는다)."""
        if not front_url or not (body or {}).get("dashboard"):
            return None
        query = urlencode({"app": app_id, "v": version, "token": token})
        return f"{front_url.rstrip('/')}/dashboard#{query}"

    guard = dashboard_api.Guard(
        session_factory, clock=now, rate=api_rate, write_rate=api_write_rate
    )  # /api/ 전체가 한 한도(쓰기는 더 낮게)
    dashboard_api.attach(app, session_factory, clock=now, root=snapshot_runs,
                         origins=front_origins, guard=guard, embedder_for=embedder_for)  # fmt: skip

    common = {
        "GROUPS": GROUPS,
        "GROUP_NAMES": GROUP_NAMES,
        "OUTCOMES": OUTCOME_NAMES,
        "SIDO": SIDO,
        "RESULT_NAMES": RESULT_NAMES,
        "FIELD_NAMES": FIELD_NAMES,
        "CONSENT": consent,
        "CONTACT": contact,
        "BRAND": brand,
        "KIND_NAMES": calc.KIND_NAMES,
        "GO_NAMES": calc.GO_NAMES,
        "SEVERITY": calc.SEVERITY,
        "SHARED_PCT": round(budgets.OTHERS_SHARE * 100),
        "WARN": calc.BUDGET_WARN,
        "SENSITIVITY": calc.SENSITIVITY,
    }

    def attrs_of(session: Session, person_id: str) -> dict[str, Any]:
        """본인의 링크로 들어왔으니 자기 값을 모두 본다(금고의 self 허가, 접근 기록이 남는다)."""
        keys = vault.keys_of(session, person_id)
        if not keys:
            return {}
        g = vault.issue(
            session, person_id, consent.APP.id, vault.SELF, keys, holder="self:web", now=now()
        )
        return vault.read(session, cipher, g.id, now=now())

    def load(session: Session, token: str) -> Profile:
        person_id = people.resolve(session, token, at=now())
        if session.dirty:  # 마지막 사용 시각(하루 한 번). 다음 조회의 자동 flush보다 먼저 확정한다
            session.commit()
        profile = session.get(Profile, person_id) if person_id else None
        if profile is None:
            raise HTTPException(404, "없는 링크입니다")
        return profile

    @app.get("/", response_class=HTMLResponse)
    def intro(request: Request):
        """플랫폼 소개 홈. 앱(지원사업 알림)의 조건 입력은 /grants에 있다. 프론트를 떼었으면 그리로."""
        if front_url:
            return RedirectResponse(front_url, status_code=302)
        ctx = {**common, "demo_link": demo_link}
        return templates.TemplateResponse(request, "home.html", ctx)

    @app.post("/console")
    async def open_console(request: Request):
        """내 링크 주소를 붙여 넣으면 그 링크의 콘솔로 간다(토큰은 주소에만 둔다)."""
        form = dict(await request.form())
        token = token_from_link(str(form.get("link", "")))
        with session_factory() as s:
            if not token or people.resolve(s, token) is None:
                raise HTTPException(
                    400, "내 링크 주소가 아닙니다. 내 링크(/p/로 시작)를 붙여 넣습니다"
                )
        return RedirectResponse(f"/p/{token}/console", status_code=303)

    @app.get("/grants", response_class=HTMLResponse)
    def grants_home(request: Request, deleted: int = 0):
        ctx = {**common, "attrs": {}, "token": None, "deleted": bool(deleted)}
        return templates.TemplateResponse(request, "form.html", ctx)

    @app.get("/privacy", response_class=HTMLResponse)
    def privacy(request: Request):
        return templates.TemplateResponse(request, "privacy.html", common)

    @app.post("/profiles")
    async def create_profile(request: Request):
        form = dict(await request.form())
        attrs = attributes_from_form(form)
        research_ok = form.get("research_ok") == "on"
        if form.get("agree") != "on":
            # 필수 동의 없이는 아무것도 저장하지 않는다. 입력한 값은 다시 채워 보여 준다.
            ctx = {**common, "attrs": attrs, "token": None, "research_ok": research_ok}
            ctx["error"] = "개인정보 수집·이용에 동의해야 내 링크를 만들 수 있습니다."
            return templates.TemplateResponse(request, "form.html", ctx, status_code=400)
        with session_factory() as s:
            person, token = people.create(s, at=now())
            # 값은 금고에 암호화해 둔다. 프로필 행에는 동의 기록만 남는다
            profile = Profile(person_id=person.id, attributes={})
            vault.put(s, cipher, person.id, attrs, source="input", now=now())
            consent.record(s, profile, research_ok=research_ok, at=now(), keys=list(attrs))
            s.add(profile)
            s.commit()
        return RedirectResponse(f"/p/{token}", status_code=303)

    @app.get("/p/{token}", response_class=HTMLResponse)
    def mine(request: Request, token: str, group: str = "eligible"):
        with session_factory() as s:
            profile = load(s, token)
            attrs = attrs_of(s, profile.person_id)
            s.commit()  # 접근 기록
            data = my_programs(s, attrs, today())
        group = group if group in GROUPS else "eligible"
        ctx = {**common, "token": token, "mine": data, "group": group, "attrs": attrs}
        return templates.TemplateResponse(request, "mine.html", ctx)

    @app.get("/p/{token}/list", response_class=HTMLResponse)
    def mine_list(request: Request, token: str, group: str = "eligible"):
        with session_factory() as s:
            profile = load(s, token)
            attrs = attrs_of(s, profile.person_id)
            s.commit()
            data = my_programs(s, attrs, today())
        group = group if group in GROUPS else "eligible"
        ctx = {**common, "token": token, "mine": data, "group": group}
        return templates.TemplateResponse(request, "_list.html", ctx)

    @app.get("/p/{token}/edit", response_class=HTMLResponse)
    def edit(request: Request, token: str):
        with session_factory() as s:
            profile = load(s, token)
            attrs, research_ok = attrs_of(s, profile.person_id), profile.research_ok
            assist_ok = consent.assist_on(s, profile.person_id)
            s.commit()
        ctx = {**common, "attrs": attrs, "token": token, "research_ok": research_ok}
        ctx["assist_ok"] = assist_ok
        return templates.TemplateResponse(request, "form.html", ctx)

    @app.post("/p/{token}/edit")
    async def save(request: Request, token: str):
        form = dict(await request.form())
        with session_factory() as s:
            profile = load(s, token)
            new = attributes_from_form(form)
            gone = {k: None for k in vault.keys_of(s, profile.person_id) - set(new)}
            vault.put(s, cipher, profile.person_id, {**gone, **new}, source="input", now=now())
            profile.attributes = {}  # 옮기기 전의 옛 값이 남아 있었다면 지운다(금고가 원본)
            # 선택 동의를 먼저 바꾼다: 끄는 동의에 새 키를 다시 적었다가 곧바로 거두지 않게
            consent.set_research(s, profile, form.get("research_ok") == "on", at=now())
            consent.set_assist(s, profile, form.get("assist_ok") == "on", at=now())
            consent.update_keys(s, profile, list(new), at=now())
            s.commit()
        return RedirectResponse(f"/p/{token}", status_code=303)

    @app.get("/p/{token}/delete", response_class=HTMLResponse)
    def delete_confirm(request: Request, token: str):
        with session_factory() as s:  # 앱의 앞문으로 온 사람은 지원사업 프로필이 없다
            if people.resolve(s, token) is None:
                raise HTTPException(404, "없는 링크입니다")
        return templates.TemplateResponse(request, "delete.html", {**common, "token": token})

    @app.post("/p/{token}/delete")
    def delete(token: str):
        with session_factory() as s:
            person_id = people.resolve(s, token)
            if person_id is None:
                raise HTTPException(404, "없는 링크입니다")
            # 에이전트 세션을 닫고 나가지 않은 효과를 버린다. 효과에 남은 인자(본문의 내 정보)도 지운다
            gate.forget_person(s, person_id, now=now())
            managers.forget(s, person_id, at=now())  # 관리자 연결도 닫는다
            user_sources.forget(s, person_id, at=now())  # 내 출처를 멈추고 올린 파일을 지운다
            if not consent.delete_user(s, person_id, at=now()):
                raise HTTPException(404, "없는 링크입니다")
            people.forget(s, person_id, at=now())
            s.commit()
        return RedirectResponse("/grants?deleted=1", status_code=303)

    @app.get("/p/{token}/alerts", response_class=HTMLResponse)
    def alerts(request: Request, token: str):
        with session_factory() as s:
            person_id = load(s, token).person_id
            rows = [
                {
                    "id": a.id,
                    "message": a.payload.get("message", ""),
                    "sent_at": a.sent_at,
                    "status": a.status,
                    "kind": a.payload.get("kind"),
                }
                for a in inbox(s, person_id)
            ]
        ctx = {**common, "token": token, "alerts": rows}
        return templates.TemplateResponse(request, "alerts.html", ctx)

    @app.get("/p/{token}/alerts/{alert_id}", response_class=HTMLResponse)
    def evidence(request: Request, token: str, alert_id: str):
        with session_factory() as s:
            ev = alert_evidence(s, alert_id, load(s, token).person_id)
            if ev is None:
                raise HTTPException(404, "없는 알림입니다")
            ctx = {**common, "token": token, "ev": ev}
            return templates.TemplateResponse(request, "evidence.html", ctx)

    # --- 플랫폼 콘솔: 앱 소유자가 주의할 일, 내 앱, 출처, 승인함을 본다 (콘솔 설계 2026-11-30) ---

    def console_ctx(s: Session, token: str, person_id: str) -> dict[str, Any]:
        """모든 콘솔 쪽이 함께 쓰는 문맥: 내 앱, 주의할 일, 승인 카드, 메뉴의 수."""
        at = now()
        apps = calc.collect(s, person_id, now=at, root=snapshot_runs(), primary=consent.APP.id,
                            daily=daily)  # fmt: skip
        cards = gate.inbox(s, person_id=person_id)
        mine = user_sources.sheets(s, owner=person_id)
        drifts = drift.pending(s)
        titles = {sid: sheet.title for sid, sheet in mine.items()}
        items = calc.attention(apps, cards, drifts, now=at, titles=titles)
        runs = [v.status["collect"]["runs"] for v in apps if v.status and v.status["collect"]]
        read = list(dict.fromkeys(u.id for v in apps for u in v.latest.sources))  # 처음 나온 순서
        grid = calc.run_grid(snapshot_runs(), read, since=at - calc.WINDOW, now=at)
        return {
            **common,
            "token": token,
            "apps": apps,
            "items": items,
            "cards": cards,
            "counts": {
                "attention": len(items),
                "approvals": sum(c["status"] == "held" for c in cards),
            },
            "as_of": kst(at),
            "kind_counts": [(k, n) for k in calc.KINDS if (n := sum(i.kind == k for i in items))],
            "per_app": {v.id: sum(v.id in i.apps for i in items) for v in apps},
            "sheets": mine,
            "drifts": drifts,
            "quiet": {
                "runs": max(runs) if runs else None,
                "sent": sum(v.status["alerts"]["sent"] for v in apps if v.status),
            },
            "grid": grid,
            "grid_titles": {
                sid: (CATALOG[sid].title if sid in CATALOG else titles.get(sid, sid))
                for sid in read
            },  # fmt: skip
            "by_day": calc.alerts_by_day(s, [v.id for v in apps], now=at),
            "sev": calc.severity_counts(items),
            "deadline": calc.next_deadline(cards, now=at),
            "waiting": sum(c["status"] == "held" and c["tool"] == "enable_app" for c in cards),
            "tokens": [(v, calc.budget_view(v.status)) for v in apps if v.status],
        }

    from noticedelta.web import console_api

    console_api.attach(app, console_api.Deps(
        factory=session_factory, guard=guard, context=lambda s, pid: console_ctx(s, "", pid),
        clock=now, root=snapshot_runs, preview=run_preview, cipher=cipher, today=today,
        daily=daily, gate=gate))  # fmt: skip
    from noticedelta.web import front_api

    front_api.attach(app, session_factory, guard=guard, clock=now)
    from noticedelta.web import grants_api

    grants_api.attach(app, grants_api.Deps(factory=session_factory, guard=guard, cipher=cipher,
                                           clock=now, today=today, gate=gate, contact=contact))  # fmt: skip
    from noticedelta.web import runner_api

    runner_api.attach(app, runner_api.Deps(factory=session_factory, guard=guard, clock=now))
    if door is not None:  # LLM 문(door.proxy.DoorConfig). 주면 /v1/*을 붙인다
        from noticedelta.door import api as door_api
        from noticedelta.door import proxy as door_proxy

        door_app = door_proxy.attach(app, session_factory, cipher, door, clock=now)
        door_api.attach(app, session_factory, cipher, guard, door_app, clock=now,
                        nav=lambda s, pid: console_api.nav_of(console_ctx(s, "", pid)))  # fmt: skip
        from noticedelta.quality import api as quality_api

        quality_api.attach(app, session_factory, guard, door_app, clock=now,
                           nav=lambda s, pid: console_api.nav_of(console_ctx(s, "", pid)))  # fmt: skip
    from noticedelta.web import deploy_hook

    deploy_hook.attach(app, secret=deploy_secret, clock=now,
                       trigger=deploy_trigger or ROOT / "data" / "deploy-request")  # fmt: skip

    # --- 앱의 앞문: 마루가 앱 정의에서 만드는 화면 (web/front.py) ---

    def person_of(s: Session, token: str) -> str:
        """링크 토큰의 사람. 지원사업 프로필이 없어도 된다(지켜보기만 하는 사람)."""
        person_id = people.resolve(s, token, at=now())
        if s.dirty:
            s.commit()
        if person_id is None:
            raise HTTPException(404, "없는 링크입니다")
        return person_id

    def front_card(s: Session, app_id: str) -> dict:
        card = front.app_card(s, app_id)
        if card is None:
            raise HTTPException(404, "없는 앱입니다")
        return card

    @app.get("/a/{app_id}", response_class=HTMLResponse)
    def front_page(request: Request, app_id: str, q: str = ""):
        if app_id == consent.APP.id:  # 지원사업 앱은 자기 화면이 있다
            return RedirectResponse("/grants", status_code=303)
        with session_factory() as s:
            card = front_card(s, app_id)
            listed = front.items(s, card["app"], q=q) if card["watchable"] else []
        ctx = {**common, **card, "items": listed, "q": q, "token": None, "watching": set()}
        return templates.TemplateResponse(request, "front/app.html", ctx)

    @app.post("/a/{app_id}/watch")
    async def front_watch(request: Request, app_id: str):
        form = await request.form()
        token = str(form.get("token") or "").strip()
        with session_factory() as s:
            card = front.app_card(s, app_id)
            if card is None or not card["watchable"]:
                raise HTTPException(400, "이 앱은 화면에서 지켜볼 수 없습니다")
            try:  # 고른 항목을 먼저 본다(틀렸으면 사람을 만들지 않는다)
                front.check_items(s, card["app"], [str(v) for v in form.getlist("item")])
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
            if token:
                person_id = person_of(s, token)
            else:  # 처음 온 사람: 개인정보 없이 링크만 만든다(이 주소가 열쇠다)
                person, token = people.create(s, at=now())
                person_id = person.id
                s.commit()  # 링크는 지켜보기가 부딪혀도 남긴다(그 주소로 다시 온다)
            try:
                result = front.watch(
                    s, card["app"], person_id, [str(v) for v in form.getlist("item")]
                )
                s.commit()
            except IntegrityError:  # 같은 폼을 두 번 보내 다른 요청이 같은 행을 먼저 넣었다
                s.rollback()
                result = {"elsewhere": 0}
        note = f"?elsewhere={result['elsewhere']}" if result["elsewhere"] else ""
        return RedirectResponse(f"/p/{token}/a/{app_id}{note}", status_code=303)

    @app.get("/p/{token}/a/{app_id}", response_class=HTMLResponse)
    def front_mine(request: Request, token: str, app_id: str, q: str = "", elsewhere: int = 0):
        if app_id == consent.APP.id:
            return RedirectResponse("/grants", status_code=303)
        with session_factory() as s:
            person_id = person_of(s, token)
            card = front_card(s, app_id)
            mine = front.watched(s, app_id, person_id)
            alerts = front.app_alerts(s, app_id, person_id)
            listed = front.items(s, card["app"], q=q) if card["watchable"] else []
        ctx = {**common, **card, "items": listed, "q": q, "token": token, "mine": mine,
               "watching": {m["item_id"] for m in mine}, "alerts": alerts, "elsewhere": elsewhere}  # fmt: skip
        return templates.TemplateResponse(request, "front/mine.html", ctx)

    @app.post("/p/{token}/a/{app_id}/unwatch/{item_id}")
    def front_unwatch(token: str, app_id: str, item_id: str):
        with session_factory() as s:
            person_id = person_of(s, token)
            if not front_card(s, app_id)["watchable"]:
                raise HTTPException(400, "이 앱은 화면에서 지켜볼 수 없습니다")
            front.unwatch(s, app_id, person_id, item_id)
            s.commit()
        return RedirectResponse(f"/p/{token}/a/{app_id}", status_code=303)

    @app.get("/p/{token}/console", response_class=HTMLResponse)
    def console_home(request: Request, token: str):
        with session_factory() as s:
            ctx = console_ctx(s, token, load(s, token).person_id)
        return templates.TemplateResponse(request, "console/home.html", {**ctx, "nav": "home"})

    # --- 승인함: 에이전트가 요청한 효과를 승인·거절·고치기·취소하고, 세션을 닫는다 (5.5) ---

    def own_action(s: Session, person_id: str, action_id: str) -> ToolActionRow:
        a = s.get(ToolActionRow, action_id)
        owner = s.get(AgentSessionRow, a.session_id) if a is not None else None
        if owner is None or owner.person_id != person_id or (owner.mode or "live") != "live":
            raise HTTPException(404, "없는 요청입니다")
        return a

    @app.get("/p/{token}/approvals", response_class=HTMLResponse)
    def approvals(request: Request, token: str):
        with session_factory() as s:
            person_id = load(s, token).person_id
            ctx = console_ctx(s, token, person_id)  # 승인 카드도 여기서 한 번만 읽는다
            cards = ctx["cards"]
            sessions = s.scalars(
                sa.select(AgentSessionRow)
                .where(
                    AgentSessionRow.person_id == person_id,
                    AgentSessionRow.status == "open",
                    AgentSessionRow.mode != "replay",  # 재생 세션은 운영 화면에 보이지 않는다
                )
                .order_by(AgentSessionRow.last_seen_at.desc())
            ).all()
            done = s.scalars(
                sa.select(ToolActionRow)
                .join(AgentSessionRow, AgentSessionRow.id == ToolActionRow.session_id)
                .where(
                    AgentSessionRow.person_id == person_id,
                    AgentSessionRow.mode != "replay",
                    ToolActionRow.status.not_in(("held", "approved")),
                )
                .order_by(ToolActionRow.requested_at.desc())
                .limit(20)
            ).all()
            at = now()
            left = {c["id"]: d["hours"] for c in cards if (d := calc.next_deadline([c], now=at))}
            ctx |= {"nav": "approvals", "cards": cards, "sessions": sessions, "done": done, "left": left,
                    "FLAG_NAMES": FLAG_NAMES, "STATUS_NAMES": ACTION_STATUS_NAMES}  # fmt: skip
            return templates.TemplateResponse(request, "console/approvals.html", ctx)

    @app.post("/p/{token}/approvals/{action_id}")
    async def decide(request: Request, token: str, action_id: str):
        form = dict(await request.form())
        do = form.get("do")
        with session_factory() as s:
            person_id = load(s, token).person_id
            own_action(s, person_id, action_id)
            by = f"person:{person_id}"
            try:
                if do == "approve":
                    gate.approve(s, action_id, by=by, now=now())
                elif do in ("reject", "cancel"):
                    why = "사람이 거절했다" if do == "reject" else "사람이 보류 중에 취소했다"
                    gate.discard(s, action_id, by=by, now=now(), why=why)
                elif do == "edit":
                    edits = {k: form[k] for k in ("body", "kind") if k in form}
                    gate.edit(s, action_id, edits, by=by, now=now())
                else:
                    raise HTTPException(400, "모르는 결정입니다")
            except (ValueError, TypeError) as e:
                s.rollback()  # 기한이 지나 닫은 것은 게이트웨이가 이미 커밋했다
                raise HTTPException(409, str(e)) from e
            s.commit()
        return RedirectResponse(f"/p/{token}/approvals", status_code=303)

    @app.post("/p/{token}/sessions/{session_id}/close")
    def close_session(token: str, session_id: str):
        with session_factory() as s:
            person_id = load(s, token).person_id
            row = s.get(AgentSessionRow, session_id)
            if row is None or row.person_id != person_id:
                raise HTTPException(404, "없는 세션입니다")
            gate.close_session(s, session_id, now=now(), by=f"person:{person_id}")
            s.commit()
        return RedirectResponse(f"/p/{token}/approvals", status_code=303)

    # --- 관리자 (app-spec 6장): 기관이 구독자 여럿을 맡는다. 구독자가 초대를 받아들여야 한다 ---

    def render_manage(request: Request, token: str, invite: str | None = None):
        with session_factory() as s:
            me = load(s, token).person_id
            label = app_registry.manager_label(s, consent.APP.id, me)
            rows = []
            for link in managers.managed(s, me, consent.APP.id):
                try:
                    values = managers.read(s, cipher, link.app_id, me, link.person_id, now=now())
                except vault.VaultError:  # 동의를 거둔 사람은 보이지 않는다
                    continue
                data = my_programs(s, values, today())
                rows.append({"person": link.person_id[:8], "since": link.created_at,
                             "values": values, "counts": data.counts()})  # fmt: skip
            s.commit()  # 접근 기록
        ctx = {**common, "token": token, "rows": rows, "invite": invite, "label": label}
        return templates.TemplateResponse(request, "manage.html", ctx)

    @app.get("/p/{token}/manage", response_class=HTMLResponse)
    def manage_page(request: Request, token: str):
        return render_manage(request, token)

    @app.post("/p/{token}/manage/invite", response_class=HTMLResponse)
    def manage_invite(request: Request, token: str):
        with session_factory() as s:
            me = load(s, token).person_id
            try:
                code = managers.invite(s, consent.APP.id, me, at=now())
            except managers.NotAManager as e:
                raise HTTPException(403, str(e)) from e
            s.commit()
        # 초대 주소는 이 응답에만 보인다(주소창·방문 기록에 남기지 않게 넘겨주지 않는다)
        return render_manage(request, token, invite=code)

    @app.get("/invite/{code}", response_class=HTMLResponse)
    def invite_landing(request: Request, code: str):
        with session_factory() as s:
            inv = managers.peek(s, code, at=now())
            if inv is None:
                raise HTTPException(404, "없거나 기한이 지난 초대입니다")
            ctx = {**common, "code": code, "label": inv.label, "token": None}
        return templates.TemplateResponse(request, "invite.html", ctx)

    @app.post("/invite/{code}")
    async def invite_open(request: Request, code: str):
        """내 링크 주소를 붙여 넣으면 내 링크로 초대를 연다(토큰은 주소에만 둔다)."""
        form = dict(await request.form())
        token = token_from_link(str(form.get("link", "")))
        with session_factory() as s:
            if people.resolve(s, token) is None:
                raise HTTPException(
                    400, "내 링크 주소가 아닙니다. 내 지원사업 화면의 주소를 붙여 넣습니다"
                )
        return RedirectResponse(f"/p/{token}/invite/{code}", status_code=303)

    @app.get("/p/{token}/invite/{code}", response_class=HTMLResponse)
    def invite_page(request: Request, token: str, code: str):
        with session_factory() as s:
            load(s, token)
            inv = managers.peek(s, code, at=now())
            if inv is None:
                raise HTTPException(404, "없거나 기한이 지난 초대입니다")
            ctx = {**common, "token": token, "code": code, "label": inv.label}
        return templates.TemplateResponse(request, "invite.html", ctx)

    @app.post("/p/{token}/invite/{code}")
    def invite_accept(token: str, code: str):
        with session_factory() as s:
            me = load(s, token).person_id
            try:
                managers.accept(s, code, me, at=now(), text_version=consent.VERSION)
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
            s.commit()
        return RedirectResponse(f"/p/{token}/managers", status_code=303)

    @app.get("/p/{token}/managers", response_class=HTMLResponse)
    def my_managers(request: Request, token: str):
        with session_factory() as s:
            links = managers.managers_of(s, load(s, token).person_id)
            ctx = {**common, "token": token, "links": links}
            return templates.TemplateResponse(request, "managers.html", ctx)

    @app.post("/p/{token}/managers/{app_id}/{manager_id}/revoke")
    def revoke_manager(token: str, app_id: str, manager_id: str):
        with session_factory() as s:
            me = load(s, token).person_id
            if not managers.revoke(s, app_id, manager_id, me, at=now()):
                raise HTTPException(404, "없는 관리자입니다")
            s.commit()
        return RedirectResponse(f"/p/{token}/managers", status_code=303)

    # --- 내 출처 (source-catalog.md 4장): 등록한 출처를 보고, 파일 올리기 출처에 새 판을 올린다 ---

    @app.get("/p/{token}/sources", response_class=HTMLResponse)
    def sources_page(request: Request, token: str):
        with session_factory() as s:
            person_id = load(s, token).person_id
            ctx = console_ctx(s, token, person_id)
            rows = []
            for sid, sheet in ctx["sheets"].items():
                kind = sheet.connector.kind
                drops = user_sources.drops(s, sid, limit=10) if kind == "file_drop" else []
                readers = [{"app_id": v.id, "title": v.latest.title, "read": list(u.read)}
                           for v in ctx["apps"] for u in v.latest.sources if u.id == sid]  # fmt: skip
                held = [{"key": d.key, "kind": d.kind, "changed": d.changed,
                         "compared": d.compared} for d in ctx["drifts"] if d.source == sid]  # fmt: skip
                rows.append({"id": sid, "title": sheet.title, "kind": kind, "item": sheet.item,
                             "drops": drops, "readers": readers, "held": held})  # fmt: skip
            grid = ctx["grid"]
            platform = calc.platform_sources(ctx["apps"], CATALOG, ctx["drifts"])
            for r in [*platform, *rows]:
                r["cells"] = grid.rows.get(r["id"]) if grid else None
            ctx |= {
                "nav": "sources",
                "platform": platform,
                "sources": rows,
                "max_mb": file_drop.MAX_BYTES // 10**6,
                "DRIFT_KINDS": calc.DRIFT_KINDS,
            }
            return templates.TemplateResponse(request, "console/sources.html", ctx)

    @app.post("/p/{token}/sources/{source_id}/drop")
    async def drop_upload(request: Request, token: str, source_id: str):
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(400, "올릴 파일을 고르세요")
        data = await upload.read(file_drop.MAX_BYTES + 1)
        with session_factory() as s:
            person_id = load(s, token).person_id
            try:
                user_sources.drop(s, source_id, data, upload.filename or "upload", by=person_id,
                                  at=now())  # fmt: skip
            except user_sources.NotYours as e:
                raise HTTPException(404, "없는 출처입니다") from e
            except (ValueError, SourceError) as e:
                raise HTTPException(400, str(e)) from e
            s.commit()
        return RedirectResponse(f"/p/{token}/sources", status_code=303)

    @app.post("/p/{token}/sources/drops/{drop_id}/withdraw")
    def drop_withdraw(token: str, drop_id: str):
        with session_factory() as s:
            person_id = load(s, token).person_id
            try:
                user_sources.withdraw_drop(s, drop_id, by=person_id, at=now())
            except (user_sources.NotYours, ValueError) as e:
                raise HTTPException(404, "없는 판입니다") from e
            s.commit()
        return RedirectResponse(f"/p/{token}/sources", status_code=303)

    @app.get("/p/{token}/apps", response_class=HTMLResponse)
    def apps_page(request: Request, token: str):
        with session_factory() as s:
            ctx = console_ctx(s, token, load(s, token).person_id)
        return templates.TemplateResponse(request, "console/apps.html", {**ctx, "nav": "apps"})

    @app.get("/p/{token}/apps/{app_id}", response_class=HTMLResponse)
    def app_page(
        request: Request, token: str, app_id: str, a: int | None = None, b: int | None = None
    ):
        with session_factory() as s:
            person_id = load(s, token).person_id
            ctx = console_ctx(s, token, person_id)
            view = next((v for v in ctx["apps"] if v.id == app_id), None)
            if view is None:
                raise HTTPException(404, "없는 앱입니다")
            sheets = {**CATALOG, **user_sources.sheets(s, owner=person_id)}
            cap = budgets.cap_of(s, app_id, primary=consent.APP.id, daily=daily)
            watchers = front.watchers(s, app_id)  # 앱 화면(/a/<앱>)에서 지켜보는 사람
        vs = view.versions
        enabled = view.current
        bodies = {v.version: v.body for v in vs}
        asked = (
            a is not None and b is not None
        )  # 고르고 보낸 때만 다시 돌린다(열기만 해서는 돌리지 않는다)
        numbers = [v.version for v in vs]
        if a is None:  # 기본: 켠 판 대 그 밖의 가장 새 판
            a = enabled.version if enabled is not None else (numbers[0] if numbers else None)
        if b is None:
            b = next((n for n in reversed(numbers) if n != a), a)
        note = None
        result = changes = None
        if asked and (a not in bodies or b not in bodies):
            note = "없는 판입니다. 위 목록에서 고릅니다."
        elif asked and a == b:
            note = "같은 판끼리는 비교할 것이 없습니다. 서로 다른 두 판을 고릅니다."
        elif asked:
            changes = changed_paths(_full(bodies[a]), _full(bodies[b]))
            result = run_preview(
                AppDefinition.model_validate(bodies[b]), AppDefinition.model_validate(bodies[a])
            )
        at = now()
        # 대시보드 열기는 비교 중이면 새 판(b), 아니면 켠 판, 켠 판이 없으면 가장 새 판
        shown = (
            b if (asked and b in bodies) else (enabled.version if enabled else view.latest.version)
        )
        raw = view.latest.model_dump(mode="json", by_alias=True, exclude_none=True)
        ctx |= {
            "nav": "apps",
            "view": view,
            "mine": [i for i in ctx["items"] if app_id in i.apps],
            "definition": calc.definition_view(view.latest, sheets),
            "watchers": watchers,
            "app_grid": calc.run_grid(snapshot_runs(), [u.id for u in view.latest.sources],
                                      since=at - calc.WINDOW, now=at),  # fmt: skip
            "budget": calc.budget_view(view.status) if view.status else None,
            "cap": cap,
            "raw": json.dumps(raw, ensure_ascii=False, indent=2),
            "app_id": app_id, "versions": vs, "a": a, "b": b,
            "dashboard_url": _dashboard_url(app_id, shown, bodies.get(shown), token),
            "result": result, "changes": changes, "note": note,
        }  # fmt: skip
        return templates.TemplateResponse(request, "console/app.html", ctx)

    @app.get("/programs/{item_id}", response_class=HTMLResponse)
    def program(request: Request, item_id: str):
        with session_factory() as s:
            detail = program_detail(s, item_id)
            if detail is None:
                raise HTTPException(404, "없는 사업입니다")
            return templates.TemplateResponse(request, "program.html", {**common, "d": detail})

    @app.get("/metrics")
    def metrics(request: Request):
        given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not metrics_token or not secrets.compare_digest(given, metrics_token):
            raise HTTPException(404)  # 있는지도 알리지 않는다
        with session_factory() as s:
            text = prometheus_text(collect(s))
        return Response(text, media_type="text/plain; version=0.0.4; charset=utf-8")

    @app.get("/p/{token}/calendar.ics")
    def ics(token: str):
        with session_factory() as s:
            profile = load(s, token)
            attrs = attrs_of(s, profile.person_id)
            s.commit()
            data = my_programs(s, attrs, today())
        return Response(calendar(data), media_type="text/calendar; charset=utf-8")

    if front_url:  # 옛 화면 주소는 프론트의 같은 화면으로(경로 토큰은 # 뒤로). web/redirects.py
        from noticedelta.web.redirects import front_redirect, raw_path

        @app.middleware("http")
        async def move_old_screens(request: Request, call_next):
            if request.method in ("GET", "HEAD"):  # 쓰기는 넘기지 않는다
                path = raw_path(request.scope.get("raw_path"), request.url.path)
                to = front_redirect(path, request.url.query, front_url)
                if to:
                    return RedirectResponse(to, status_code=302, headers={
                        "referrer-policy": "no-referrer", "cache-control": "no-store"})  # fmt: skip
            return await call_next(request)

    if front_origins:  # /api/ 아래에만 CORS(화면에는 붙이지 않는다)
        app.add_middleware(dashboard_api.ApiCors, origins=front_origins)
    return app
