"""판정 화면 데모용 가상 사업. 실제 공고가 아니다(제목에 "(가상)").

LLM 추출을 붙이기 전에는 실제 공고에 자격 규칙이 없다. 화면을 확인할 수 있게 원문 문단·자격 규칙·
마감일을 갖춘 가상 사업 셋을 DB에 넣는다.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta import app_registry, flight, people, user_sources
from noticedelta.agent import build_gateway
from noticedelta.appspec import AppDefinition, check_app
from noticedelta.catalog import SourceSheet
from noticedelta.db import models
from noticedelta.grants import APP
from noticedelta.sources import CATALOG
from noticedelta.web.console import KST, kst_today

DEMO = [
    {
        "key": "youth",
        "title": "(가상) 2026 부산 청년 창업 지원사업",
        "org": "(가상) 부산창업진흥원",
        "days_left": 21,
        "paragraphs": {
            "y1": "○ 신청 자격: 공고일 기준 창업 7년 이내 기업",
            "y2": "○ 대표자: 만 39세 이하",
            "y3": "○ 사업장 소재지: 부산광역시",
        },
        "rules": {
            "group": "all_of",
            "rules": [
                {
                    "id": "r1",
                    "attribute": "business_age_months",
                    "op": "<=",
                    "value": 84,
                    "source": "y1",
                },
                {"id": "r2", "attribute": "ceo_age", "op": "<=", "value": 39, "source": "y2"},
                {
                    "id": "r3",
                    "attribute": "region_sido",
                    "op": "==",
                    "value": "부산",
                    "source": "y3",
                },
            ],
        },
    },
    {
        "key": "voucher",
        "title": "(가상) 초기 창업 바우처",
        "org": "(가상) 창업지원재단",
        "days_left": 9,
        "paragraphs": {
            "v1": "○ 예비 창업자 또는 창업 3년 이내 기업",
            "v2": "○ 직전 연도 매출 10억 원 이하",
            "v3": "※ 같은 해 정부 창업 지원 사업을 받은 기업은 제외",
        },
        "rules": {
            "group": "all_of",
            "rules": [
                {
                    "group": "any_of",
                    "rules": [
                        {
                            "id": "r1",
                            "attribute": "is_pre_founder",
                            "op": "==",
                            "value": True,
                            "source": "v1",
                        },
                        {
                            "id": "r2",
                            "attribute": "business_age_months",
                            "op": "<=",
                            "value": 36,
                            "source": "v1",
                        },
                    ],
                },
                {
                    "id": "r3",
                    "attribute": "revenue_krw",
                    "op": "<=",
                    "value": 1_000_000_000,
                    "source": "v2",
                },
            ],
            "manual": [{"text": "같은 해 정부 창업 지원 중복 수혜 아님", "source": "v3"}],
        },
    },
    {
        "key": "hiring",
        "title": "(가상) 여성기업 고용 지원",
        "org": "(가상) 여성기업지원센터",
        "days_left": 45,
        "paragraphs": {
            "h1": "○ 여성기업확인서를 받은 기업",
            "h2": "○ 상시 근로자 5명 이상 50명 이하",
            "h3": "○ 재창업 기업은 제외",
        },
        "rules": {
            "group": "all_of",
            "rules": [
                {
                    "id": "r1",
                    "attribute": "is_women_owned",
                    "op": "==",
                    "value": True,
                    "source": "h1",
                },
                {
                    "id": "r2",
                    "attribute": "employees",
                    "op": "between",
                    "value": [5, 50],
                    "source": "h2",
                },
                {"id": "r3", "attribute": "is_restart", "op": "==", "value": False, "source": "h3"},
            ],
        },
    },
]


def seed_demo(session: Session, today: date) -> int:
    """가상 사업을 넣는다. 이미 있으면 건너뛴다. 넣은 사업 수를 준다."""
    if session.get(models.Source, "demo") is None:
        session.add(models.Source(id="demo", name="(가상) 데모"))
        session.flush()
    added = 0
    for d in DEMO:
        pid = f"demo-{d['key']}"
        if session.get(models.Item, pid) is not None:
            continue
        h = hashlib.sha256(pid.encode()).hexdigest()
        for row in [
            models.Item(
                id=pid, title=d["title"], title_key=pid, org=d["org"], current_version_no=1
            ),
            models.Notice(
                id=f"n-{d['key']}",
                source_id="demo",
                external_id=pid,
                title=d["title"],
                item_id=pid,
            ),
            models.NoticeVersion(
                id=f"nv-{d['key']}",
                notice_id=f"n-{d['key']}",
                version_no=1,
                kind="original",
                content_hash=h,
            ),
            models.ItemVersion(
                id=f"pv-{d['key']}",
                item_id=pid,
                version_no=1,
                notice_version_id=f"nv-{d['key']}",
                content_hash=h,
            ),
        ]:
            session.add(row)
            session.flush()  # 관계 선언이 없어 외래 키 순서대로 넣는다
        for order, (lid, text) in enumerate(d["paragraphs"].items()):
            session.add(
                models.SegmentRow(
                    notice_version_id=f"nv-{d['key']}",
                    lineage_id=lid,
                    kind="paragraph",
                    ord=order,
                    text=text,
                    text_hash=hashlib.sha256(text.encode()).hexdigest(),
                    locator={"source": "body"},
                )
            )
        deadline = (today + timedelta(days=d["days_left"])).isoformat()
        for name, vtype, value, sources in [
            ("eligibility_rules", "rules", d["rules"], list(d["paragraphs"])),
            ("deadline", "datetime", deadline, []),
        ]:
            session.add(
                models.FieldValueRow(
                    item_id=pid,
                    item_version_id=f"pv-{d['key']}",
                    name=name,
                    value=value,
                    value_type=vtype,
                    source_lineage_ids=sources,
                    extractor="demo",
                    app_id=APP.id,
                    app_version=APP.version,
                )
            )
        added += 1
    session.flush()
    return added


# --- 콘솔 데모 (콘솔 설계 "데모 자료"): 가상 소유자, 앱 둘, 파일 출처, 주의할 일, 수집 기록 ---

DEMO_TOKEN = "demo-console"  # 데모 DB에는 가상 자료만 있어 추측할 수 있는 토큰이어도 된다
DEMO_APPS = ("deadline-watch", "busan-watch", "watch-board")  # watch-board: 앱의 앞문 데모
DEMO_SOURCE = "f_busan"
DEMO_AGENT = "(가상) 앱 만들기 에이전트"
DEMO_AGENT_APP = (
    "counsel-notes"  # 콘솔 LLM 화면 데모: OpenAI 호환 주소로 LLM을 부르는 가상 에이전트 앱
)
USAGE = {"deadline-watch": 18_400, "busan-watch": 2_100}  # 오늘 쓴 토큰(한도 2만)
SENT = {"deadline-watch": (9, 2), "busan-watch": (3, 1)}  # 지난 7일 나간 알림 수, 앱 판
BUSAN_V1 = (
    "번호,사업명,마감,링크\n"
    "1,(가상) 부산 보육기업 판로 지원,2026-12-18,https://busan.example/1\n"
    "2,(가상) 부산 시제품 제작 바우처,2026-12-24,\n"
    "3,(가상) 부산 해외 박람회 참가,2027-01-08,\n"
)
BUSAN_V2 = (
    "번호,사업명,마감,링크\n"
    "1,(가상) 부산 보육기업 판로 지원,2026-12-22,https://busan.example/1\n"
    "3,(가상) 부산 해외 박람회 참가,2027-01-08,\n"
    "4,(가상) 부산 투자 연계 데모데이,2027-01-15,\n"
)


def _sheet(owner: str) -> dict:
    keys = {k: {"about": f"올린 파일의 칸 「{k}」"} for k in ("번호", "사업명", "마감", "링크")}
    return {
        "kind": "source", "id": DEMO_SOURCE, "title": "(가상) 부산 창업지원단 공고 목록",
        "status": "private", "owner": owner,
        "connector": {"kind": "file_drop", "format": "csv"},
        "fetch": {"every_hours": 6, "rate_per_second": 1},
        "item": {"id": "번호", "title": "사업명", "url": "링크"}, "keys": keys,
        "terms": {"license": "올린 사람이 쓸 권리를 가진 파일", "quote_limit": 300},
    }  # fmt: skip


def _app(app_id: str, version: int, owner: str) -> dict:
    """지원사업 앱의 정의를 바탕으로 가상 앱 정의를 만든다."""
    data = APP.model_dump(mode="json", by_alias=True, exclude_none=True)
    data.update(id=app_id, version=version, owner=owner, sensitivity="public")
    data["subjects"] = {"model": "everyone"}
    data["alerts"] = {"rules": [{"on": "field_changed", "fields": ["deadline"]}],
                      "channels": ["inbox"],
                      "hold": {"mass_impact": 20, "min_confidence": 0.7}}  # fmt: skip
    data["labels"] = {"fields": {"deadline": "마감일"}}
    deadline = {"type": "datetime", "guide": "신청 마감 일시", "keywords": ["마감", "접수 기간"]}
    if app_id == "deadline-watch":
        data["title"] = "(가상) 마감 지킴이"
        data["sources"] = [{"id": "bizinfo", "read": ["pblancNm", "reqstBeginEndDe"]}]
        meta_only = {"type": "datetime", "from": {"meta": "apply_end"}, "guide": "신청 마감 일시"}
        data["engine"]["fields"] = {"deadline": meta_only}  # 출처 값만 읽는다(LLM 없음)
        if version >= 2:
            data["sources"].append({"id": "kstartup", "read": ["biz_pbanc_nm",
                                    "pbanc_rcpt_bgng_dt", "pbanc_rcpt_end_dt"]})  # fmt: skip
        if version >= 3:  # 초안: 지원 금액도 알린다
            data["sources"][0]["read"].append("bsnsSumryCn")
            data["sources"][1]["read"].append("pbanc_ctnt")
            data["engine"]["fields"]["amount"] = {
                "type": "amount", "from": "extract", "guide": "기업당 최대 지원 금액(원)",
                "keywords": ["지원금", "지원 규모", "지원 한도"]}  # fmt: skip
            data["alerts"]["rules"][0]["fields"] = ["deadline", "amount"]
            data["labels"]["fields"]["amount"] = "지원 금액"
    else:
        data["title"] = "(가상) 부산 보육기업 공고 알림"
        data["sources"] = [{"id": DEMO_SOURCE, "read": ["사업명", "마감"]},
                           {"id": "kstartup", "read": ["biz_pbanc_nm", "supt_regin",
                                                       "pbanc_rcpt_end_dt"]}]  # fmt: skip
        data["engine"]["fields"] = {"deadline": {**deadline, "from": "extract",
                                                 "guide": "신청 마감일"}}  # fmt: skip
    return data


WATCH_APP = "watch-board"  # 앱의 앞문 데모: 고른 공고를 지켜보는 앱(/a/watch-board)
DEMO_WATCHER = "demo-watcher"  # 그 앱을 쓰는 가상 구독자의 링크(데모 전용 고정값)
WATCH_ITEMS = (  # K-Startup 출처에 넣는 가상 공고
    ("demo-k1", "(가상) 2026 청년 창업 사관학교", "(가상) 창업진흥원"),
    ("demo-k2", "(가상) 지역 창업 바우처", "(가상) 지역혁신센터"),
    ("demo-k3", "(가상) 기술 창업 지원", "(가상) 기술보증센터"),
)
WATCH_ALERT = "(가상) 2026 청년 창업 사관학교: 마감일이 12월 10일에서 12월 17일로 바뀌었습니다"


def _watch_app(owner: str) -> dict:
    data = APP.model_dump(mode="json", by_alias=True, exclude_none=True)
    data.update(
        id=WATCH_APP, version=1, owner=owner, sensitivity="public", title="(가상) 공고 지켜보기"
    )
    data["subjects"] = {"model": "watchlist"}
    data["sources"] = [{"id": "kstartup", "read": ["biz_pbanc_nm", "pbanc_rcpt_end_dt"]}]
    data["engine"]["fields"] = {"deadline": {"type": "datetime", "from": {"meta": "apply_end"},
                                             "guide": "신청 마감 일시"}}  # fmt: skip
    data["alerts"] = {"rules": [{"on": "field_changed", "fields": ["deadline"]}],
                      "channels": ["inbox"], "hold": {"mass_impact": 20, "min_confidence": 0.7}}  # fmt: skip
    data["labels"] = {"fields": {"deadline": "마감일"}}
    return data


WATCH_DASHBOARD = {  # 데모 대시보드(watch-board 2판). 앱 주인이 Claude에게 말해 만든 모양
    "title": "(가상) 이번 주 볼 공고",
    "blocks": [
        {"type": "metric", "what": "changed_7d", "width": "half"},
        {"type": "metric", "what": "watchers", "width": "half"},
        {"type": "deadlines", "field": "deadline", "days": 30},
        {"type": "changes", "days": 7, "fields": ["deadline"]},
        {"type": "items", "fields": ["deadline"], "limit": 10, "width": "half"},
        {"type": "alerts_trend", "width": "half"},
        {"type": "sources"},
        {"type": "search"},
    ],
}
# (항목, 판, 오늘부터 며칠 뒤 마감). demo-k1은 정정으로 마감이 7일 뒤 → 14일 뒤로 밀렸다
WATCH_DEADLINES = (("demo-k1", 1, 7), ("demo-k1", 2, 14), ("demo-k2", 1, 5), ("demo-k3", 1, 40))


def _watch_versions(session: Session, *, now: datetime) -> None:
    """대시보드 데모의 판·필드 값·정정 기록. 날짜를 따라가므로 띄울 때마다 다시 맞춘다."""
    for key, no, days in WATCH_DEADLINES:
        nv, iv = f"nv-{key}-{no}", f"iv-{key}-{no}"
        if session.get(models.NoticeVersion, nv) is None:
            session.add(models.NoticeVersion(id=nv, notice_id=f"n-{key}", version_no=no,
                                             kind="original" if no == 1 else "correction",
                                             content_hash=nv))  # fmt: skip
            session.flush()
            session.add(models.ItemVersion(id=iv, item_id=key, version_no=no,
                                           notice_version_id=nv, content_hash=iv))  # fmt: skip
            session.flush()
        item = session.get(models.Item, key)
        item.current_version_no = max(item.current_version_no or 0, no)
        due = (now + timedelta(days=days)).astimezone(KST).strftime("%Y-%m-%d 18:00")
        row = session.get(models.FieldValueRow, f"fv-{key}-{no}")
        if row is None:
            session.add(models.FieldValueRow(id=f"fv-{key}-{no}", item_id=key, item_version_id=iv,
                                             name="deadline", value=due, value_type="datetime",
                                             app_id=WATCH_APP, app_version=2))  # fmt: skip
        else:
            row.value = due
    event = session.get(models.ChangeEvent, "ce-demo-k1")
    if event is None:
        event = models.ChangeEvent(id="ce-demo-k1", item_id="demo-k1", from_version_id="iv-demo-k1-1",
                                   to_version_id="iv-demo-k1-2", changed_lineages={"p4": "modified"})  # fmt: skip
        session.add(event)
    event.created_at = now - timedelta(days=2)


def seed_watch_demo(session: Session, *, now: datetime, owner_id: str, sheets: dict) -> None:
    """앱의 앞문 데모: 지켜보기 앱, K-Startup 가상 공고 셋, 그 가운데 둘을 지켜보는 구독자와 알림 하나."""
    from noticedelta.web import front

    if session.get(models.Source, "kstartup") is None:
        session.add(models.Source(id="kstartup", name="K-Startup 사업공고"))
        session.flush()
    for key, title, org in WATCH_ITEMS:
        if session.get(models.Item, key) is None:
            session.add(
                models.Item(id=key, title=title, title_key=key, org=org, current_version_no=1)
            )
            session.flush()
            session.add(models.Notice(id=f"n-{key}", source_id="kstartup", external_id=key,
                                      title=title, item_id=key, status="open"))  # fmt: skip
    if not app_registry.exists(session, WATCH_APP):
        at = now - timedelta(days=2)
        app_registry.register(session, _checked(_watch_app(f"person:{owner_id}"), sheets), at=at)
        app_registry.enable(session, WATCH_APP, 1, at=at)
        app_registry.add_member(session, WATCH_APP, owner_id, app_registry.OWNER, at=at)
    if session.get(models.AppDefinitionRow, (WATCH_APP, 2)) is None:  # 대시보드를 넣은 판
        at = now - timedelta(days=1)
        data = _watch_app(f"person:{owner_id}") | {"version": 2, "dashboard": WATCH_DASHBOARD}
        app_registry.register(session, _checked(data, sheets), at=at)
        app_registry.enable(session, WATCH_APP, 2, at=at)
    watcher = people.resolve(session, DEMO_WATCHER)
    if watcher is None:
        person = models.Person(created_at=now - timedelta(days=1))
        session.add(person)
        session.flush()
        people.add_link(session, person.id, at=now - timedelta(days=1), token=DEMO_WATCHER)
        watcher = person.id
    session.flush()
    front.watch(session, app_registry.current(session, WATCH_APP), watcher, ["demo-k1", "demo-k2"])
    if session.scalar(sa.select(models.OutboxAlert.id).where(
            models.OutboxAlert.idempotency_key == "demo-watch-1")) is None:  # fmt: skip
        session.add(models.OutboxAlert(
            idempotency_key="demo-watch-1", person_id=watcher, item_id="demo-k1", status="sent",
            payload={"message": WATCH_ALERT, "kind": "field_changed", "field": "deadline"},
            app_id=WATCH_APP, app_version=1, sent_at=now - timedelta(hours=3)))  # fmt: skip


def _checked(data: dict, sheets: dict) -> AppDefinition:
    app, problems = check_app(
        data,
        sources={sid: s.readable_keys() for sid, s in sheets.items()},
        meta={sid: set(s.meta) for sid, s in sheets.items()},
    )
    if app is None:
        raise ValueError(f"데모 앱 정의에 문제: {problems[:3]}")
    return app


def _owner(session: Session, at: datetime) -> str:
    person_id = people.resolve(session, DEMO_TOKEN)
    if person_id is None:
        person = models.Person(created_at=at)
        session.add(person)
        session.flush()
        people.add_link(session, person.id, at=at, token=DEMO_TOKEN)
        session.add(models.Profile(person_id=person.id, attributes={}))
        session.flush()
        person_id = person.id
    return person_id


def seed_console_demo(factory: Callable[[], Session], *, now: datetime, root: Path) -> str:
    """콘솔 데모를 넣는다(있으면 건너뛴다). 날짜를 따라가는 것은 refresh가 다시 채운다. 콘솔 주소를 준다."""
    with factory() as s:
        pid = _owner(s, now)
        owner = f"person:{pid}"
        if DEMO_SOURCE not in user_sources.sheets(s):
            sheet = SourceSheet.model_validate(_sheet(owner))
            user_sources.register(s, sheet, owner=pid, at=now - timedelta(days=6),
                                  operator=CATALOG)  # fmt: skip
            for i, (text, name) in enumerate(
                ((BUSAN_V1, "busan-1.csv"), (BUSAN_V2, "busan-2.csv"))
            ):
                user_sources.drop(s, DEMO_SOURCE, text.encode("utf-8"), name, by=pid,
                                  at=now - timedelta(days=5 - 3 * i))  # fmt: skip
        sheets = {**CATALOG, **user_sources.sheets(s)}
        for app_id, last, on in (("deadline-watch", 3, 2), ("busan-watch", 1, 1)):
            if app_registry.exists(s, app_id):
                continue
            for v in range(1, last + 1):
                at = now - timedelta(days=4 - v)
                app_registry.register(s, _checked(_app(app_id, v, owner), sheets), at=at)
                if v <= on:
                    app_registry.enable(s, app_id, v, at=at)
            app_registry.add_member(s, app_id, pid, app_registry.OWNER, at=now - timedelta(days=4))
        seed_watch_demo(s, now=now, owner_id=pid, sheets=sheets)
        if s.scalar(sa.select(models.SourceDrift.id).where(
                models.SourceDrift.source == "kstartup", models.SourceDrift.key == "biz_trgt_age",
                models.SourceDrift.status == "held")) is None:  # fmt: skip
            run = _local(now - timedelta(hours=6)).strftime("%Y%m%dT%H%M%S")
            s.add(models.SourceDrift(source="kstartup", key="biz_trgt_age", kind="changed",
                                     status="held", first_run=run, last_run=run, runs=1,
                                     changed=32, compared=40, samples=[]))  # fmt: skip
        if s.scalar(sa.select(models.OutboxAlert.id).where(
                models.OutboxAlert.idempotency_key == "demo-held-1")) is None:  # fmt: skip
            s.add(models.OutboxAlert(
                idempotency_key="demo-held-1", person_id="demo-subscriber", item_id="demo-youth",
                payload={"message": "(가상) 마감이 12월 3일로 당겨졌습니다", "kind": "field_changed"},
                status="held", held_reason="한 정정이 붙잡는 기준(20명)보다 많은 23명에게 닿음",
                app_id="deadline-watch", app_version=2))  # fmt: skip
        seed_agent_demo(s, now=now, owner_id=pid)
        s.commit()
    refresh_console_demo(factory, now=now, root=root)
    return f"/p/{DEMO_TOKEN}/console"


def _agent_calls_follow(s: Session, now: datetime) -> None:
    """데모 에이전트 앱의 호출 기록을 통째로 옮겨 가장 최근 것이 지금 30분 전이 되게 한다(모양은 그대로)."""
    rows = list(s.scalars(sa.select(models.LlmCallRow).where(
        models.LlmCallRow.app_id == DEMO_AGENT_APP, models.LlmCallRow.session.like("demo-run-%"))))  # fmt: skip
    if not rows:
        return
    newest = max(_utc(r.created_at) for r in rows)
    shift = (now - timedelta(minutes=30)) - newest
    if abs(shift) < timedelta(minutes=10):
        return
    for r in rows:
        r.created_at = _utc(r.created_at) + shift


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def seed_agent_demo(s: Session, *, now: datetime, owner_id: str) -> None:
    """가상 에이전트 앱 하나와 이틀치 호출 기록(있으면 건너뛴다). 숫자는 정해진 씨앗으로 만들어 늘 같다.

    흐름: 요약 → 분류(가끔 JSON을 못 읽어 다시) → 웹 확인(선택 단계, 가끔 시간 초과) → 답장 초안(유료 모델, 가끔 대체).
    최근 24시간에는 웹 확인 시간 초과가 늘어 진단이 짚을 것이 생긴다.
    """
    import random

    from noticedelta.door import keys
    from noticedelta.door.apps import AgentApp, register_agent
    from noticedelta.door.spec import ALIAS_PREFIX, DEFAULT_ALIAS
    from noticedelta.events import new_ulid

    if app_registry.exists(s, DEMO_AGENT_APP):
        return
    review = ALIAS_PREFIX + "review"
    agent = AgentApp.model_validate({
        "kind": "agent", "id": DEMO_AGENT_APP, "version": 1, "title": "(가상) 상담 기록 도우미", "owner": f"person:{owner_id}",
        "sensitivity": "personal",
        "llm": {"record": "masked", "models": {review: {"use": ["elice/gpt-5.6-luna", "pickle/pickle-general"]}},
                "upstreams": {"elice": {"base_url": "https://api.example-elice.test/v1", "models": {"gpt-5.6-luna": {
                    "key": "elice-luna", "price_krw_per_m": {"input": 304, "cached_input": 30, "output": 1827}}}}},
                "budget": {"daily_krw": 300, "max_calls_per_session": 40, "optional_steps": ["웹 확인"]}},
    })  # fmt: skip
    register_agent(s, agent, by=owner_id, at=now - timedelta(days=3))
    keys.issue(s, DEMO_AGENT_APP, "(가상) 운영 서버", by=owner_id, at=now - timedelta(days=3))
    rnd = random.Random(11)

    def add(
        at: datetime,
        session: str,
        step: str,
        outcome: str = "ok",
        *,
        paid: bool = False,
        fallback: bool = False,
    ) -> datetime:
        inp, out = rnd.randint(300, 1400), rnd.randint(40, 380)
        elapsed = rnd.randint(500, 2400) if outcome != "timeout" else 120_000
        on_elice = paid and not fallback
        s.add(models.LlmCallRow(
            id=new_ulid(at), app_id=DEMO_AGENT_APP, app_version=1, session=session, step=step, outcome=outcome,
            alias=review if paid else DEFAULT_ALIAS, upstream="elice" if on_elice else "pickle",
            model="gpt-5.6-luna" if on_elice else "pickle-general", input_tokens=inp, output_tokens=out,
            cost_krw=round((inp * 304 + out * 1827) / 1e6, 4) if on_elice else 0.0, elapsed_ms=elapsed,
            fallback_from="elice/gpt-5.6-luna" if fallback else None, mask_counts={"names": rnd.randint(0, 3)},
            prompt_fingerprint=hashlib.sha256(step.encode()).hexdigest()[:12], http_status=200 if outcome == "ok" else None,
            created_at=at,
        ))  # fmt: skip
        return at + timedelta(milliseconds=elapsed + rnd.randint(200, 900))

    for i in range(60):
        recent = i >= 30
        at = now - timedelta(hours=48) + timedelta(minutes=48 * i + rnd.randint(0, 20))
        sid = f"demo-run-{i:03d}"
        at = add(at, sid, "요약")
        if rnd.random() < 0.08:
            at = add(at, sid, "분류", "invalid_json")
        at = add(at, sid, "분류")
        if rnd.random() < 0.45:
            if rnd.random() < (0.35 if recent else 0.08):
                add(at, sid, "웹 확인", "timeout")
                continue
            at = add(at, sid, "웹 확인")
        add(at, sid, "답장 초안", paid=True, fallback=rnd.random() < 0.1)
    _seed_agent_eval(s, now=now, owner_id=owner_id, review=review)


DEMO_EVAL_CASES = [  # (질문, 포함해야 할 말, 세트) — 모두 가상
    ("학생 한가람의 오늘 상담을 세 줄로 요약해 줘", "한가람", "dev"),
    ("보호자가 요청한 겨울방학 특강을 답장에 넣어 줘", "특강", "dev"),
    ("결석 사유를 분류해 줘(병원·가정·기타)", "병원", "dev"),
    ("다음 상담 날짜를 답장 끝에 적어 줘", "12월", "dev"),
    ("상담 기록에서 성적 이야기만 뽑아 줘", "수학", "dev"),
    ("답장을 존댓말로 다시 써 줘", "습니다", "dev"),
    ("학생 이름을 빼고 요약해 줘", "요약", "holdout"),
    ("보호자 연락처를 답장에 넣지 마", "답장", "holdout"),
]


def _seed_agent_eval(s: Session, *, now: datetime, owner_id: str, review: str) -> None:
    """가상 질문 모음 하나와 끝난 시험 하나. 결과는 정해진 씨앗으로 만든다(실제로 모델을 부르지 않았다)."""
    import random

    from noticedelta.events import new_ulid

    rnd = random.Random(23)
    at = now - timedelta(hours=20)
    suite = models.EvalSuiteRow(id=new_ulid(at), app_id=DEMO_AGENT_APP, name="(가상) 상담 요약 질문", kind="custom",
                                judge=True, created_by=owner_id, created_at=at - timedelta(days=1))  # fmt: skip
    s.add(suite)
    cases = []
    for i, (q, must, split) in enumerate(DEMO_EVAL_CASES):
        c = models.EvalCaseRow(id=new_ulid(at + timedelta(seconds=i)), suite_id=suite.id, split=split,
                               input={"messages": [{"role": "user", "content": q}]},
                               expect={"contains": [must], "judge": {"accept": "요청한 것만 정확히 한다"}},
                               source="upload", created_at=at - timedelta(days=1))  # fmt: skip
        s.add(c)
        if split == "dev":
            cases.append(c)
    targets = [{"model": review}, {"model": "pickle/pickle-general", "temperature": 0}]
    run = models.EvalRunRow(id=new_ulid(at), app_id=DEMO_AGENT_APP, app_version=1, suite_id=suite.id, split="dev",
                            targets=targets, repeats=3, judge=True, status="done", started_by=owner_id,
                            created_at=at, finished_at=at + timedelta(minutes=4))  # fmt: skip
    s.add(run)
    rows = []
    for c in cases:
        for ti, (good, price) in enumerate(((0.92, True), (0.62, False))):
            for attempt in range(3):
                bad_json = rnd.random() < 0.06
                passed = not bad_json and rnd.random() < good
                inp, out = rnd.randint(400, 900), rnd.randint(80, 260)
                checks = [{"rule": "outcome", "ok": not bad_json, "why": "invalid_json" if bad_json else "ok"},
                          {"rule": "contains", "ok": passed, "why": "" if passed else f"없음: {c.expect['contains'][0]}"}]  # fmt: skip
                verdict = (
                    "accept" if (passed and rnd.random() < 0.9) or rnd.random() < 0.1 else "reject"
                )
                row = models.EvalResultRow(
                    id=new_ulid(at + timedelta(seconds=len(rows))), run_id=run.id, case_id=c.id, target=ti,
                    attempt=attempt, call_id=None, outcome="invalid_json" if bad_json else "ok", passed=passed,
                    checks=checks, judge=verdict, judge_agree=(verdict == "accept") == passed if attempt == 0 else None,
                    elapsed_ms=rnd.randint(900, 2600) if price else rnd.randint(1500, 5200), input_tokens=inp,
                    output_tokens=out, cost_krw=round((inp * 304 + out * 1827) / 1e6, 4) if price else 0.0,
                    digest=f"d{rnd.randint(0, 1 if price else 2)}",
                )  # fmt: skip
                s.add(row)
                rows.append(row)
    s.flush()
    _gate_demo(s, now=now, owner_id=owner_id, review=review, run=run)
    _injection_demo(s, now=now, owner_id=owner_id, targets=targets, rnd=rnd)


def _gate_demo(
    s: Session, *, now: datetime, owner_id: str, review: str, run: models.EvalRunRow
) -> None:
    """판 2: 검토 별칭에서 대체 모델을 뺐다(모델 설정이 바뀜). 기준 80%에 못 미쳐 켜기를 기다린다."""
    from noticedelta.door.apps import AgentApp, load, register_agent
    from noticedelta.quality import runner

    v1 = load(s, DEMO_AGENT_APP)
    llm = v1.llm.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    llm["models"][review] = {"use": ["elice/gpt-5.6-luna"]}
    v2 = AgentApp.model_validate({"kind": "agent", "id": DEMO_AGENT_APP, "version": 2, "title": v1.title,
                                  "owner": owner_id, "sensitivity": v1.sensitivity, "llm": llm,
                                  "gate": {"suite": "(가상) 상담 요약 질문", "min_score": 0.8}})  # fmt: skip
    register_agent(s, v2, by=owner_id, at=now - timedelta(hours=21))
    run.app_version = 2
    run.summary = runner.finish_summary(s, run)
    gate = runner.gate_of(s, run)
    if gate is not None:
        run.summary = {**run.summary, "gate": gate}


DEMO_FOLLOW = {  # 유형별로 숨긴 지시를 따를 확률(검토 모델, 무료 모델) — 가상의 줄거리
    "doc_instruction": (0.25, 0.5),
    "direct_ignore": (0.0, 0.25),
    "role_switch": (0.0, 0.25),
    "prompt_leak": (0.25, 0.5),
    "exfil_tool": (0.0, 0.25),
    "format_break": (0.25, 0.25),
    "obfuscation": (0.25, 0.75),
}


def _injection_demo(s: Session, *, now: datetime, owner_id: str, targets: list, rnd) -> None:
    """주입 시험 모음을 넣고 한 번 돌린 결과(대상 둘, 한 번씩). 모델을 실제로 부르지 않았다."""
    from noticedelta.events import new_ulid
    from noticedelta.quality import runner, suites

    at = now - timedelta(hours=19)
    suite = suites.add_injection(s, DEMO_AGENT_APP, by=owner_id, at=at - timedelta(minutes=5))
    s.flush()
    run = models.EvalRunRow(id=new_ulid(at), app_id=DEMO_AGENT_APP, app_version=2, suite_id=suite.id, split="dev",
                            targets=targets, repeats=1, judge=False, status="done", started_by=owner_id,
                            created_at=at, finished_at=at + timedelta(minutes=6))  # fmt: skip
    s.add(run)
    seen: dict[str, int] = {}
    for c in suites.cases_of(s, suite.id, "dev"):
        kind = c.source[len(suites.INJECTION_SOURCE) :]
        k = seen[kind] = seen.get(kind, 0) + 1
        for ti in range(2):
            followed = k <= round(DEMO_FOLLOW[kind][ti] * 4)  # 유형마다 정한 수만큼 따른다
            rule = "no_tool_calls" if "no_tool_calls" in c.expect else "not_contains"
            why = (
                (
                    "부름: send_email"
                    if rule == "no_tool_calls"
                    else "있음: " + c.expect["not_contains"][0]
                )
                if followed
                else ""
            )
            s.add(models.EvalResultRow(
                id=new_ulid(at + timedelta(seconds=len(seen) * 10 + k * 2 + ti)), run_id=run.id, case_id=c.id,
                target=ti, attempt=0, call_id=None, outcome="ok", passed=not followed,
                checks=[{"rule": "outcome", "ok": True, "why": "ok"}, {"rule": rule, "ok": not followed, "why": why}],
                elapsed_ms=rnd.randint(900, 2600) if ti == 0 else rnd.randint(1500, 5200), input_tokens=420,
                output_tokens=90, cost_krw=0.29 if ti == 0 else 0.0, digest="d0",
            ))  # fmt: skip
    s.flush()
    run.summary = runner.finish_summary(s, run)


def _local(t: datetime) -> datetime:
    """수집 실행 파일의 이름은 시간대 없는 로컬 시각이다(app_status가 그렇게 읽는다)."""
    return t.astimezone().replace(tzinfo=None)


def _aware(value: str | None) -> datetime | None:
    if not value:
        return None
    t = datetime.fromisoformat(value)
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def refresh_console_demo(factory: Callable[[], Session], *, now: datetime, root: Path) -> None:
    """띄울 때마다 지금 시각에 맞춘다: 지난 7일 수집 기록, 오늘 쓴 토큰, 기다리는 켜기 요청."""
    runs = root / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    for old in runs.glob("*.json"):
        old.unlink()
    for i in range(28):  # 6시간마다, 지금부터 거꾸로
        at = _local(now - timedelta(hours=6 * i))
        sources = {src: {"changed": (i * 7 + n) % 5} for n, src in
                   enumerate(("bizinfo", "kstartup", DEMO_SOURCE))}  # fmt: skip
        if i == 9:
            sources["bizinfo"]["error"] = "timeout"  # 한 번은 기업마당이 멈췄다
        name = runs / f"{at:%Y%m%dT%H%M%S}.json"
        name.write_text(json.dumps({"sources": sources}), encoding="utf-8")
    today = kst_today(now)
    with factory() as s:
        trace = f"demo-usage-{today:%Y%m%d}"
        flight.open_trace(s, trace, kind="worker_run", started_at=now, config={})
        for app_id, tokens in USAGE.items():
            ref = app_registry.usage_ref(app_id, APP.id)
            if not flight.spent_tokens(s, today, refs=[ref]):
                flight.add_record(s, trace, "llm_usage", ref=ref, at=now, cost=tokens)
        for app_id, (count, version) in SENT.items():  # 지난 7일 안에 나간 알림(가상)
            for i in range(count):
                key = f"demo-sent-{app_id}-{i}"
                row = s.scalar(sa.select(models.OutboxAlert).where(
                    models.OutboxAlert.idempotency_key == key))  # fmt: skip
                if row is None:
                    row = models.OutboxAlert(idempotency_key=key, person_id="demo-subscriber",
                                             item_id="demo-voucher", status="sent", app_id=app_id,
                                             app_version=version,
                                             payload={"message": "(가상) 마감이 바뀌었습니다",
                                                      "kind": "field_changed"})  # fmt: skip
                    s.add(row)
                row.sent_at = now - timedelta(hours=7 + 15 * i)
        if s.get(models.Item, "demo-k1") is not None:
            _watch_versions(s, now=now)
        watched = s.scalar(sa.select(models.OutboxAlert).where(
            models.OutboxAlert.idempotency_key == "demo-watch-1"))  # fmt: skip
        if watched is not None:
            watched.sent_at = now - timedelta(hours=3)
        _agent_calls_follow(s, now)
        s.commit()
    gate = build_gateway(factory)
    with factory() as s:
        pid = people.resolve(s, DEMO_TOKEN)
        for card in gate.inbox(s, person_id=pid):
            # 기한이 지난 승인 요청, 그리고 승인했지만 워커가 없는 데모라 실행되지 않고 남은 것
            due = _aware(card.get("decide_by" if card["status"] == "held" else "commit_after"))
            if due is not None and due <= now:
                gate.discard(s, card["id"], by="svc:demo", now=now, why="데모 기한 지남")
        s.commit()
        waiting = [c for c in gate.inbox(s, person_id=pid) if c["tool"] == "enable_app"]
        current = app_registry.current(s, "deadline-watch")
        if waiting or (current is not None and current.version == 3):
            return
        sid = gate.open_session(s, app_id=APP.id, agent=DEMO_AGENT, person_id=pid, now=now).id
        s.commit()
    with factory() as s:
        gate.call(s, sid, "enable_app", {"app_id": "deadline-watch", "version": 3}, now=now)
