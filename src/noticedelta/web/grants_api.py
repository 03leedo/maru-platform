"""지원사업 화면의 JSON API (docs/superpowers/specs/2026-12-03-front-split-design.md 5장, PR D).

    GET    /api/site                     공개: 동의 문구의 판·받는 정보·보관 기한, 문의처, 고를 값의 이름
    POST   /api/profiles                 {"agree": true, "attributes": {...}, "research_ok": bool}
                                         새 사람과 조건. 토큰을 이 응답에서 한 번만 준다
    GET    /api/me/programs?group=       🔒 내 사업: 해당 · 거의 해당 · 확인 필요, 근거와 원문, 바뀌는 날
    GET    /api/me/profile               🔒 내 조건과 선택 동의
    POST   /api/me/profile               🔒 {"attributes": {...}, "research_ok": bool, "assist_ok": bool}
    DELETE /api/me                       🔒 내 정보를 모두 지운다(동의 철회). 앞문으로만 온 사람도 된다
    GET    /api/me/alerts                🔒 알림함
    GET    /api/me/alerts/{id}           🔒 알림 근거(바뀐 원문 조각과 근거 문장). 남의 것은 404
    GET    /api/programs/{id}            공개: 사업 하나의 지금 값과 정정 이력

🔒은 Authorization: Bearer <링크 토큰>. 응답에 토큰을 싣지 않는다(새로 만든 첫 응답만 예외).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from noticedelta import managers, people, user_sources, vault
from noticedelta.db.models import Profile
from noticedelta.grants import SIDO
from noticedelta.names import FIELD_NAMES, RESULT_NAMES
from noticedelta.notify import inbox
from noticedelta.web import consent
from noticedelta.web.console_api import iso, json_body
from noticedelta.web.dashboard_api import PREFIX, WRITE_RATE, Guard, Limiter, bearer, error
from noticedelta.web.history_views import alert_evidence, program_detail
from noticedelta.web.views import GROUP_NAMES, GROUPS, OUTCOME_NAMES, humanize, my_programs

NO_PROFILE = "이 링크에는 지원사업 조건이 없다. 조건 입력 화면에서 새로 만든다"
HAS_PROFILE = "이 링크에는 이미 조건이 있다. 고치기 화면에서 바꾼다"
NEED_AGREE = "개인정보 수집·이용에 동의해야 내 링크를 만들 수 있다"
FLAGS = ("is_pre_founder", "is_women_owned", "is_restart")


def _int_or_none(v: str | None) -> int | None:
    v = (v or "").replace(",", "").strip()
    return int(v) if v.lstrip("-").isdigit() else None


def _date_or_none(v: str | None) -> str | None:
    v = (v or "").strip()
    try:
        return date.fromisoformat(v).isoformat() if v else None
    except ValueError:
        return None


def attributes_from_form(form: dict[str, Any]) -> dict[str, Any]:
    """폼 값을 판정기가 읽는 속성으로. 비운 칸은 넣지 않는다(판정기가 '값 없음'으로 본다)."""
    attrs: dict[str, Any] = {
        "founded_on": _date_or_none(form.get("founded_on")),
        "ceo_birth_date": _date_or_none(form.get("ceo_birth_date")),
        "region_sido": form.get("region_sido") if form.get("region_sido") in SIDO else None,
        "business_type": form.get("business_type")
        if form.get("business_type") in ("individual", "corporation")
        else None,
        "revenue_krw": _int_or_none(form.get("revenue_krw")),
        "employees": _int_or_none(form.get("employees")),
        **{k: form.get(k) == "on" for k in FLAGS},
    }
    return {k: v for k, v in attrs.items() if v is not None}


def attributes_from_json(got: Any) -> dict[str, Any]:
    """JSON 본문의 조건. 폼과 같은 규칙으로 고른다(참·거짓 칸은 true일 때만 켠다)."""
    got = got if isinstance(got, dict) else {}
    form: dict[str, Any] = {}
    for k, v in got.items():
        if k in FLAGS:
            form[k] = "on" if v is True else ""
        elif isinstance(v, str | int) and not isinstance(v, bool):
            form[k] = str(v)
    return attributes_from_form(form)


def _ok(body: dict) -> JSONResponse:
    return JSONResponse(body, headers={"cache-control": "no-store"})


def _day(d: date | None) -> str | None:
    return d.isoformat() if d else None


def programs_json(mine, group: str) -> dict:
    def reason(r, sources: dict[str, str]) -> dict:
        return {"outcome": r.outcome, "outcome_name": OUTCOME_NAMES.get(r.outcome, r.outcome),
                "detail": humanize(r.detail), "quote": sources.get(r.source) if r.source else None}  # fmt: skip

    def one(p) -> dict:
        ch = p.next_change
        return {
            "item_id": p.item_id, "title": p.title, "org": p.org, "deadline": _day(p.deadline),
            "d_day": (p.deadline - mine.as_of).days if p.deadline else None,
            "next_change": {"on": ch.on.isoformat(), "before": ch.before, "after": ch.after,
                            "before_name": RESULT_NAMES.get(ch.before, ch.before),
                            "after_name": RESULT_NAMES.get(ch.after, ch.after)} if ch else None,
            "near": [humanize(n.reason.detail) for n in p.near],
            "reasons": [reason(r, p.sources) for r in p.judgment.reasons],
        }  # fmt: skip

    return {"as_of": mine.as_of.isoformat(), "group": group, "counts": mine.counts(),
            "hidden": mine.hidden, "items": [one(p) for p in mine.group(group)]}  # fmt: skip


@dataclass
class Deps:
    factory: Callable[[], Session]
    guard: Guard
    cipher: vault.Cipher
    clock: Callable[[], datetime]
    today: Callable[[], date]
    gate: Any  # ToolGateway: 지울 때 그 사람의 세션을 닫는다
    contact: str | None = None


def attach(app: FastAPI, deps: Deps) -> None:
    d = deps
    public = Limiter(d.guard.limits.rate)  # 토큰 없는 조회
    newcomers = Limiter(WRITE_RATE)  # 토큰 없이 새 사람 만들기

    def attrs_of(s: Session, person_id: str) -> dict[str, Any]:
        """본인의 링크로 들어왔으니 자기 값을 모두 본다(금고의 self 허가, 접근 기록이 남는다)."""
        keys = vault.keys_of(s, person_id)
        if not keys:
            return {}
        g = vault.issue(s, person_id, consent.APP.id, vault.SELF, keys, holder="self:web",
                        now=d.clock())  # fmt: skip
        return vault.read(s, d.cipher, g.id, now=d.clock())

    def me(request: Request, *, write: bool = False) -> tuple[JSONResponse | None, str | None]:
        status, person = d.guard.check(request, write=write)
        return (error(status) if status != 200 else None), person

    @app.get(PREFIX + "site")
    def site(request: Request):
        if public.hit(d.guard.address(request)):
            return error(429)
        return _ok({
            "contact": d.contact,
            "consent": {"version": consent.VERSION, "items": consent.ITEMS,
                        "keep_until": consent.KEEP_UNTIL},
            "sido": list(SIDO), "groups": list(GROUPS), "group_names": GROUP_NAMES,
        })  # fmt: skip

    @app.post(PREFIX + "profiles")
    async def create_profile(request: Request):
        # 탭에 내 링크가 있으면(앞문·콘솔로 먼저 왔다) 그 사람에게 조건을 단다. 신원을 바꾸지 않는다
        person: str | None = None
        if bearer(request.headers):
            fail, person = me(request, write=True)
            if fail:
                return fail
        elif newcomers.hit(d.guard.address(request)):
            return error(429)
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        if got.get("agree") is not True:  # 필수 동의 없이는 아무것도 저장하지 않는다
            return error(400, NEED_AGREE)
        attrs = attributes_from_json(got.get("attributes"))
        token = None
        with d.factory() as s:
            if person is None:
                row, token = people.create(s, at=d.clock())
                person = row.id
            elif s.get(Profile, person) is not None:
                return error(409, HAS_PROFILE)
            profile = Profile(person_id=person, attributes={})  # 값은 금고에, 프로필엔 동의만
            vault.put(s, d.cipher, person, attrs, source="input", now=d.clock())
            consent.record(s, profile, research_ok=got.get("research_ok") is True, at=d.clock(),
                           keys=list(attrs))  # fmt: skip
            s.add(profile)
            try:
                s.commit()
            except IntegrityError:  # 같은 링크로 거의 동시에 두 번 왔다. 먼저 온 쪽이 넣었다
                s.rollback()
                return error(409, HAS_PROFILE)
        return _ok({"ok": True, "token": token} if token else {"ok": True})

    @app.get(PREFIX + "me/programs")
    def programs(request: Request, group: str = "eligible"):
        fail, person = me(request)
        if fail:
            return fail
        group = group if group in GROUPS else "eligible"
        with d.factory() as s:
            if s.get(Profile, person) is None:
                return error(404, NO_PROFILE)
            attrs = attrs_of(s, person)
            s.commit()  # 접근 기록
            mine = my_programs(s, attrs, d.today())
        return _ok(programs_json(mine, group))

    @app.get(PREFIX + "me/profile")
    def profile(request: Request):
        fail, person = me(request)
        if fail:
            return fail
        with d.factory() as s:
            row = s.get(Profile, person)
            if row is None:
                return error(404, NO_PROFILE)
            body = {"attributes": attrs_of(s, person), "research_ok": bool(row.research_ok),
                    "assist_ok": consent.assist_on(s, person)}  # fmt: skip
            s.commit()
        return _ok(body)

    @app.post(PREFIX + "me/profile")
    async def save(request: Request):
        fail, person = me(request, write=True)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        if not isinstance(got.get("attributes"), dict):  # 빠뜨린 것을 '모두 비움'으로 읽지 않는다
            return error(400, "attributes에 조건을 준다. 모두 비우려면 빈 {}를 준다")
        new = attributes_from_json(got["attributes"])
        at = d.clock()
        with d.factory() as s:
            row = s.get(Profile, person)
            if row is None:
                return error(404, NO_PROFILE)
            gone = {k: None for k in vault.keys_of(s, person) - set(new)}  # 비운 칸은 금고에서도
            vault.put(s, d.cipher, person, {**gone, **new}, source="input", now=at)
            row.attributes = {}
            # 선택 동의를 먼저 바꾼다. 끄는 동의가 새 키를 다시 적었다가 곧바로 거두지 않게
            consent.set_research(s, row, got.get("research_ok") is True, at=at)
            consent.set_assist(s, row, got.get("assist_ok") is True, at=at)
            consent.update_keys(s, row, list(new), at=at)
            s.commit()
        return _ok({"ok": True})

    @app.delete(PREFIX + "me")
    def forget(request: Request):
        fail, person = me(request, write=True)
        if fail:
            return fail
        at = d.clock()
        with d.factory() as s:
            # 에이전트 세션을 닫고 나가지 않은 효과를 버린다. 효과에 남은 인자(본문의 내 정보)도 지운다
            d.gate.forget_person(s, person, now=at)
            managers.forget(s, person, at=at)  # 관리자 연결을 닫는다
            user_sources.forget(s, person, at=at)  # 내 출처를 멈추고 올린 파일을 지운다
            if not consent.delete_user(s, person, at=at):
                return error(404)
            people.forget(s, person, at=at)
            s.commit()
        return _ok({"ok": True})

    @app.get(PREFIX + "me/alerts")
    def alerts(request: Request):
        fail, person = me(request)
        if fail:
            return fail
        with d.factory() as s:
            rows = [{"id": a.id, "message": a.payload.get("message", ""), "sent_at": iso(a.sent_at),
                     "status": a.status, "item_id": a.item_id,
                     "evidence": a.payload.get("kind") != "version_switched"}
                    for a in inbox(s, person)]  # fmt: skip
        return _ok({"alerts": rows})

    @app.get(PREFIX + "me/alerts/{alert_id}")
    def evidence(request: Request, alert_id: str):
        fail, person = me(request)
        if fail:
            return fail
        with d.factory() as s:
            ev = alert_evidence(s, alert_id, person)
            if ev is None:
                return error(404, "없는 알림이다")
            body = {
                "id": ev.alert.id, "item_id": ev.alert.item_id, "title": ev.title,
                "message": ev.alert.payload.get("message", ""), "sent_at": iso(ev.alert.sent_at),
                "quotes": ev.quotes,
                "pairs": [{"kind": p.kind, "before": p.before, "after": p.after, "where": p.where}
                          for p in ev.pairs],
            }  # fmt: skip
        return _ok(body)

    @app.get(PREFIX + "programs/{item_id}")
    def program(request: Request, item_id: str):
        if public.hit(d.guard.address(request)):
            return error(429)
        with d.factory() as s:
            got = program_detail(s, item_id)
            if got is None:
                return error(404, "없는 사업이다")
            p = got.program
            body = {
                "id": p.id, "title": p.title, "org": p.org, "versions": p.current_version_no or 1,
                "postings": [n.url for n in got.postings if n.url],
                "fields": [{"name": k, "label": FIELD_NAMES.get(k, k), "value": f.value,
                            "verified": f.status == "verified"}
                           for k, f in got.fields.items() if k != "eligibility_rules"],
                "corrections": [{
                    "from_no": c.from_no, "to_no": c.to_no, "seen_at": iso(c.seen_at),
                    "total": c.total, "added": c.added, "removed": c.removed,
                    "modified": c.modified, "unknown": c.unknown, "hidden": c.hidden,
                    "pairs": [{"kind": x.kind, "before": x.before, "after": x.after,
                               "where": x.where} for x in c.pairs],
                } for c in got.corrections],
            }  # fmt: skip
        return _ok(body)
