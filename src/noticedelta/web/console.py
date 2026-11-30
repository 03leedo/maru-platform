"""플랫폼 콘솔의 계산 (docs/superpowers/specs/2026-11-30-platform-console-design.md).

화면이 아니라 계산만 둔다. DB에서 모으는 것(collect)과, 모은 것을 주의할 일·예산·정의 표로 바꾸는
순수 함수를 나눈다.

    apps = collect(session, person_id, now=..., root=스냅샷 폴더, primary=주 앱, daily=하루 한도)
    items = attention(apps, gate.inbox(session, person_id=...), drift.pending(session), now=...)
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta import app_registry
from noticedelta.app_status import GAP_WARN, app_status, describe
from noticedelta.appspec import AppDefinition, MetaRef
from noticedelta.catalog import SourceSheet
from noticedelta.db.models import AppDefinitionRow, AppMemberRow
from noticedelta.sources import CATALOG

KST = timezone(timedelta(hours=9))
WINDOW = timedelta(days=7)  # 상태 보고의 기간

KINDS: tuple[str, ...] = (
    "approval",
    "outgoing",
    "held_alerts",
    "drift",
    "collect",
    "budget",
    "review",
)
KIND_NAMES = {
    "approval": "승인 기다림",
    "outgoing": "곧 나감",
    "held_alerts": "붙잡힌 알림",
    "drift": "출처 형식 변화",
    "collect": "수집 문제",
    "budget": "하루 한도",
    "review": "확인 필요 많음",
}
SEVERITY = {  # 색 점: hold 확인 필요(주황), block 막힘(빨강), info 알림만(파랑)
    "approval": "hold",
    "outgoing": "info",
    "held_alerts": "hold",
    "drift": "block",
    "collect": "block",
    "budget": "hold",
    "review": "hold",
}
GO_NAMES = {  # 항목 줄의 링크 글
    "approval": "승인함에서 보기",
    "outgoing": "승인함에서 보기",
    "held_alerts": "상태 보기",
    "drift": "출처 보기",
    "collect": "상태 보기",
    "budget": "예산 보기",
    "review": "상태 보기",
}
BUDGET_WARN = 0.8  # 오늘 토큰이 한도의 이만큼이면 알린다
REVIEW_WARN = 0.3  # 뽑은 값 가운데 확인 필요가 이만큼을 넘으면 알린다

TYPE_NAMES = {
    "datetime": "날짜·시각",
    "amount": "금액",
    "ruleset": "자격 규칙",
    "list": "목록",
    "text": "글",
}
ATTRIBUTE_TYPES = {"bool": "예·아니오", "int": "수", "text": "글", "enum": "고르기", "date": "날짜"}
SUBJECT_MODELS = {"rules": "자격 규칙으로 판정", "watchlist": "고른 항목만", "everyone": "모두"}
ALERT_ON = {"verdict_changed": "판정이 바뀌면", "field_changed": "값이 바뀌면"}
CHANNELS = {"inbox": "알림함", "email": "이메일", "calendar": "캘린더", "webhook": "웹훅"}
CONNECTORS = {"code": "API", "rss": "RSS", "html_list": "게시판", "file_drop": "파일"}
DRIFT_VERBS = {
    "changed": "한꺼번에 바뀌어",
    "emptied": "한꺼번에 비어",
    "filled": "한꺼번에 새로 채워져",
}
DRIFT_KINDS = {"changed": "바뀜", "emptied": "비었음", "filled": "새로 채워짐"}


@dataclass(frozen=True)
class Item:
    """주의할 일 하나. href는 /p/<토큰>/ 뒤의 상대 경로다."""

    kind: str
    text: str
    detail: str = ""
    before: str | None = None
    after: str | None = None
    href: str = ""
    app_id: str | None = None


@dataclass
class AppView:
    """콘솔이 보는 앱 하나. latest는 켠 판, 켠 판이 없으면 가장 새 판이다."""

    id: str
    current: AppDefinition | None
    latest: AppDefinition
    versions: list[AppDefinitionRow]
    status: dict | None
    lines: list[str]


def kst(value: datetime | str | None) -> str:
    """한국 시간으로 "12월 1일 18:00". 시간대 없는 시각은 UTC로 본다."""
    if value is None or value == "":
        return ""
    t = datetime.fromisoformat(value) if isinstance(value, str) else value
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    t = t.astimezone(KST)
    return f"{t.month}월 {t.day}일 {t:%H:%M}"


def kst_today(at: datetime) -> datetime:
    """한국 시간 오늘 0시(하루 한도를 세는 시작)."""
    return at.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def changed_paths(a: Any, b: Any, path: str = "") -> list[tuple[str, Any, Any]]:
    """두 정의에서 값이 다른 자리(점으로 이은 경로, 앞 값, 뒤 값). 판 사이에 무엇을 고쳤는지 보인다.
    판 번호(최상위 version)는 빼고 본다."""
    out: list[tuple[str, Any, Any]] = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k == "version" and not path:
                continue
            out += changed_paths(a.get(k), b.get(k), f"{path}.{k}" if path else k)
    elif a != b:
        out.append((path, a, b))
    return out


def full(body: dict) -> dict:
    """저장된 정의(기본값 칸이 빠져 있다)에 기본값을 채운다. 기본값으로 되돌린 칸이 지운 것처럼 보이지 않게."""
    return AppDefinition.model_validate(body).model_dump(mode="json", by_alias=True)


SENSITIVITY = {"public": "공개 자료만", "personal": "개인정보를 씀", "sensitive": "민감 정보를 씀"}


def show(value: Any) -> str:
    """판 비교의 앞·뒤 값을 한 줄 글로. 글은 그대로, 없으면 (없음), 그 밖은 JSON."""
    if value is None:
        return "(없음)"
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _eul(n: int) -> str:
    """숫자 뒤의 목적격 조사. 2(이)·4(사)·5(오)·9(구)로 끝나면 '를'."""
    return "를" if n % 10 in (2, 4, 5, 9) else "을"


def _field_labels(app: AppDefinition) -> list[str]:
    names = app.alert_fields()
    return [app.labels.fields.get(n, n) for n in app.engine.fields if n in names]


def _approval(card: dict, apps: Mapping[str, AppView]) -> Item:
    held = card["status"] == "held"
    when = (
        f"{kst(card.get('decide_by'))}까지 승인하지 않으면 버립니다"
        if held
        else f"{kst(card.get('commit_after'))}에 나갑니다. 그 전에 취소할 수 있습니다"
    )
    args = card.get("arguments") or {}
    v = apps.get(args.get("app_id")) if card.get("tool") == "enable_app" else None
    wanted = next((r for r in v.versions if r.version == args.get("version")), None) if v else None
    if v is None or wanted is None:
        text = (
            f"에이전트의 요청이 승인을 기다립니다: {card['what']}"
            if held
            else f"승인한 요청이 곧 나갑니다: {card['what']}"
        )
        return Item("approval" if held else "outgoing", text, when, href="approvals")
    target = AppDefinition.model_validate(wanted.body)
    n = wanted.version
    text = (
        f"에이전트가 「{target.title}」 판 {n}{_eul(n)} 켜려 합니다"
        if held
        else f"승인한 「{target.title}」 판 {n} 켜기가 곧 실행됩니다"
    )
    before = after = None
    detail = when
    if v.current is not None:
        was, now_ = _field_labels(v.current), _field_labels(target)
        if was != now_:
            before, after = ", ".join(was), ", ".join(now_)
        else:
            cur = next((r for r in v.versions if r.version == v.current.version), None)
            count = len(changed_paths(full(cur.body), full(wanted.body))) if cur else 0
            detail = f"판 {v.current.version} 대비 고친 곳 {count}곳. {when}"
    kind = "approval" if held else "outgoing"
    return Item(kind, text, detail, before, after, "approvals", v.id)


def _collect_items(v: AppView) -> list[Item]:
    c = (v.status or {}).get("collect")
    if c is None:
        return []
    href = f"apps/{v.id}#status"
    out: list[Item] = []
    if c["runs"] == 0:
        out.append(Item("collect", "이 기간에 수집이 한 번도 돌지 않았습니다.", href=href))
    else:
        missing = [src for src, s in c["sources"].items() if not s.get("runs")]
        failed = {src: s["failed"] for src, s in c["sources"].items() if s.get("failed")}
        if missing:
            text = f"이 기간에 수집되지 않은 출처가 있습니다: {', '.join(missing)}."
            out.append(Item("collect", text, href=href))
        if failed:
            what = ", ".join(f"{src} {n}번" for src, n in failed.items())
            text = f"수집 {c['runs']}번 중 출처가 멈춘 적이 있습니다({what})."
            out.append(Item("collect", text, "다음 수집에서 다시 받습니다.", href=href))
    if c["longest_gap_hours"] > GAP_WARN.total_seconds() / 3600:
        text = f"수집 사이가 가장 길게는 {c['longest_gap_hours']}시간 비었습니다."
        out.append(Item("collect", text, "그 사이의 중간 판은 놓쳤을 수 있습니다.", href=href))
    return out


def _budget_items(v: AppView) -> list[Item]:
    b = v.status["budget"]
    href = f"apps/{v.id}#budget"
    later = "다 쓰면 새 정정의 영향 계산은 내일로 미뤄집니다(수집은 계속합니다)."
    out = []
    if b["daily"] and b["today"] >= BUDGET_WARN * b["daily"]:
        text = f"「{v.latest.title}」의 오늘 토큰이 {b['today']:,} / {b['daily']:,}입니다."
        out.append(Item("budget", text, later, href=href, app_id=v.id))
    shared, used = b.get("shared_daily"), b.get("shared_today")
    if shared and used is not None and used >= BUDGET_WARN * shared:
        text = f"다른 앱들이 함께 쓰는 몫의 오늘 토큰이 {used:,} / {shared:,}입니다."
        out.append(Item("budget", text, later, href=href))
    return out


def attention(
    apps: list[AppView],
    cards: list[dict],
    drifts: Sequence[Any],
    *,
    now: datetime,
    titles: Mapping[str, str] | None = None,
) -> list[Item]:
    """콘솔 첫 화면의 주의할 일. 사람이 결정해야 하는 것부터(KINDS 차례), 같은 종류 안에서는 앱 차례.

    drifts는 source·key·kind·changed·compared를 가진 것(SourceDrift). 내 앱이 읽는 출처의 것만 쓴다.
    titles는 출처 id → 이름(없으면 출처 카탈로그의 이름, 그것도 없으면 id).
    """
    names = {k: s.title for k, s in CATALOG.items()} | dict(titles or {})
    by_id = {v.id: v for v in apps}
    items: list[Item] = [
        _approval(c, by_id) for c in cards if c.get("status") in ("held", "approved")
    ]
    for v in apps:
        if v.status and v.status["alerts"]["held"]:
            text = f"붙잡혀 확인을 기다리는 알림이 {v.status['alerts']['held']}개 있습니다."
            detail = f"「{v.latest.title}」의 알림입니다."
            items.append(Item("held_alerts", text, detail, href=f"apps/{v.id}#status", app_id=v.id))
    read = {u.id for v in apps for u in v.latest.sources}
    for d in drifts:
        if d.source not in read:
            continue
        verb = DRIFT_VERBS.get(d.kind, "한꺼번에 바뀌어")
        text = (
            f"{names.get(d.source, d.source)}의 {d.key} 값이 항목 {d.compared}개 중 "
            f"{d.changed}개에서 {verb} 붙잡아 두었습니다."
        )
        items.append(
            Item("drift", text, "확인 전까지 이 키의 변경은 알리지 않습니다.", href="sources")
        )
    for v in apps:
        if v.status is None:
            continue
        items += _collect_items(v)
        items += _budget_items(v)
        f = v.status["fields"]
        total, weak = sum(f.values()), f.get("needs_review", 0)
        if total and weak / total > REVIEW_WARN:
            text = f"뽑은 값 {total}개 중 {weak}개는 근거가 약해 확인이 필요합니다."
            items.append(Item("review", text, href=f"apps/{v.id}#status", app_id=v.id))
    seen: set[tuple[str, str]] = set()
    unique = []
    for i in items:
        if (i.kind, i.text) not in seen:
            seen.add((i.kind, i.text))
            unique.append(i)
    return sorted(unique, key=lambda i: KINDS.index(i.kind))


def _ratio(used: int, cap: int) -> float:
    return min(used / cap, 1) if cap else 0


def budget_view(status: dict) -> dict:
    """예산 막대에 쓸 숫자. ratio는 0~1, 공동 몫이 없으면(주 앱) shared_*는 None."""
    b = status["budget"]
    shared = b.get("shared_daily")
    return {
        "today": b["today"],
        "daily": b["daily"],
        "ratio": _ratio(b["today"], b["daily"]),
        "period": b["period"],
        "shared_today": b.get("shared_today") if shared is not None else None,
        "shared_daily": shared,
        "shared_ratio": _ratio(b.get("shared_today") or 0, shared) if shared is not None else None,
    }


def _results(move: str, names: Mapping[str, str]) -> str:
    """ "eligible→ineligible"을 앱의 표시 이름으로("해당→비해당")."""
    return "→".join(names.get(part, part) for part in move.split("→"))


def definition_view(app: AppDefinition, sheets: Mapping[str, SourceSheet]) -> dict:
    """정의를 사람이 읽는 표의 행으로."""
    label = app.labels.fields

    def source_of(f) -> tuple[str, str | None]:
        if isinstance(f.from_, MetaRef):
            return f"출처 값({f.from_.meta})", "글에서 뽑음" if f.else_ == "extract" else None
        return "글에서 뽑음", None

    fields = []
    for name, f in app.engine.fields.items():
        where, fallback = source_of(f)
        fields.append({"name": name, "label": label.get(name, name), "type": TYPE_NAMES[f.type],
                       "from": where, "fallback": fallback, "guide": f.guide or ""})  # fmt: skip
    return {
        "sources": [
            {
                "id": u.id,
                "title": sheets[u.id].title if u.id in sheets else u.id,
                "read": list(u.read),
                "attachments": u.attachments,
            }  # fmt: skip
            for u in app.sources
        ],
        "fields": fields,
        "subjects": {
            "model": SUBJECT_MODELS[app.subjects.model],
            "attributes": [
                {"name": n, "label": a.label, "type": ATTRIBUTE_TYPES.get(a.type, a.type)}
                for n, a in app.subjects.attributes.items()
            ],
        },
        "alerts": {
            "rules": [
                {
                    "on": ALERT_ON[r.on],
                    "fields": [label.get(n, n) for n in r.fields],
                    "urgent": [_results(u, app.labels.results) for u in r.urgent],
                }  # fmt: skip
                for r in app.alerts.rules
            ],
            "channels": [CHANNELS.get(c, c) for c in app.alerts.channels],
            "hold": {
                "mass_impact": app.alerts.hold.mass_impact,
                "min_confidence": app.alerts.hold.min_confidence,
            },
        },
    }


def platform_sources(
    apps: list[AppView], catalog: Mapping[str, SourceSheet], drifts: Sequence[Any]
) -> list[dict]:
    """내 앱이 읽는 카탈로그(운영자) 출처: 어느 앱이 어느 키를 읽고, 어느 키를 붙잡아 두었나."""
    rows = []
    for sid, sheet in catalog.items():
        readers = [
            {"app_id": v.id, "title": v.latest.title, "read": list(u.read)}
            for v in apps
            for u in v.latest.sources
            if u.id == sid
        ]
        if not readers:
            continue
        held = [
            {"key": d.key, "kind": d.kind, "changed": d.changed, "compared": d.compared}
            for d in drifts
            if d.source == sid
        ]
        kind = CONNECTORS.get(sheet.connector.kind, sheet.connector.kind)
        rows.append({"id": sid, "title": sheet.title, "kind": kind, "readers": readers,
                     "held": held})  # fmt: skip
    return rows


def owned_apps(session: Session, person_id: str) -> list[str]:
    return list(
        session.scalars(
            sa.select(AppMemberRow.app_id).where(
                AppMemberRow.person_id == person_id,
                AppMemberRow.role == app_registry.OWNER,
                AppMemberRow.removed_at.is_(None),
            )
        ).all()
    )


def versions_of(session: Session, app_id: str) -> list[AppDefinitionRow]:
    return list(
        session.scalars(
            sa.select(AppDefinitionRow)
            .where(AppDefinitionRow.app_id == app_id)
            .order_by(AppDefinitionRow.version)
        ).all()
    )


def collect(
    session: Session,
    person_id: str,
    *,
    now: datetime,
    root: Path | None,
    primary: str,
    daily: int,
) -> list[AppView]:
    """그 사람이 소유자인 앱마다 판과, 켠 판이 있으면 지난 7일의 상태 보고."""
    out = []
    for app_id in owned_apps(session, person_id):
        vs = versions_of(session, app_id)
        if not vs:
            continue
        current = app_registry.current(session, app_id)
        latest = current or AppDefinition.model_validate(vs[-1].body)
        status = lines = None
        if current is not None:
            status = app_status(
                session, current, root=root, since=now - WINDOW, now=now, primary=primary,
                daily=daily, today=kst_today(now),
            )  # fmt: skip
            lines = describe(status)
        out.append(AppView(app_id, current, latest, vs, status, lines or []))
    return out
