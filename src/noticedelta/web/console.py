"""플랫폼 콘솔의 계산 (docs/superpowers/specs/2026-11-30-platform-console-design.md).

화면이 아니라 계산만 둔다. DB에서 모으는 것(collect)과, 모은 것을 주의할 일·예산·정의 표로 바꾸는
순수 함수를 나눈다.

    apps = collect(session, person_id, now=..., root=스냅샷 폴더, primary=주 앱, daily=하루 한도)
    items = attention(apps, gate.inbox(session, person_id=...), drift.pending(session), now=...)
"""

from __future__ import annotations

import json
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta import app_registry
from noticedelta.app_status import GAP_WARN, app_status, describe, runs_in
from noticedelta.appspec import AppDefinition, MetaRef
from noticedelta.catalog import SourceSheet
from noticedelta.db.models import AppDefinitionRow, AppMemberRow, OutboxAlert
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
# 승인함(web/app.py, web/console_api.py)
FLAG_NAMES = {"A": "외부 글을 읽음", "B": "내 정보를 읽음", "C": "밖으로 보낸 적 있음"}
ACTION_STATUS_NAMES = {
    "held": "승인 기다림",
    "approved": "보류 중(취소 가능)",
    "committing": "보내는 중",
    "committed": "보냄",
    "discarded": "거절·취소함",
    "expired": "기한 지남",
    "blocked": "막힘",
    "failed": "실패",
    "undoing": "되돌리는 중",
    "undone": "되돌림",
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
    apps: tuple[str, ...] = ()  # 이 일이 닿는 내 앱(같은 출처의 문제는 여러 앱에 닿는다)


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
        return Item("approval" if held else "outgoing", text, when, href="approvals",
                    apps=(v.id,) if v else ())  # fmt: skip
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
    return Item(kind, text, detail, before, after, "approvals", (v.id,))


def _collect_items(v: AppView) -> list[Item]:
    c = v.status.get("collect")
    href, mine = f"apps/{v.id}#status", (v.id,)
    if c is None:  # 스냅샷 폴더가 없다: 수집이 멈춘 것을 묻지 않게 볼 수 없다고 알린다
        detail = "스냅샷 폴더(NOTICEDELTA_SNAPSHOTS)가 이 서버에 없거나 다른 곳을 가리킵니다."
        return [Item("collect", "이 서버에서는 수집 기록을 볼 수 없습니다.", detail, href=href,
                     apps=mine)]  # fmt: skip
    out: list[Item] = []
    if c["runs"] == 0:
        out.append(
            Item("collect", "이 기간에 수집이 한 번도 돌지 않았습니다.", href=href, apps=mine)
        )
    else:
        missing = [src for src, s in c["sources"].items() if not s.get("runs")]
        failed = {src: s["failed"] for src, s in c["sources"].items() if s.get("failed")}
        if missing:
            text = f"이 기간에 수집되지 않은 출처가 있습니다: {', '.join(missing)}."
            out.append(Item("collect", text, href=href, apps=mine))
        if failed:
            what = ", ".join(f"{src} {n}번" for src, n in failed.items())
            text = f"수집 {c['runs']}번 중 출처가 멈춘 적이 있습니다({what})."
            out.append(Item("collect", text, "다음 수집에서 다시 받습니다.", href=href, apps=mine))
    if c["longest_gap_hours"] > GAP_WARN.total_seconds() / 3600:
        text = f"수집 사이가 가장 길게는 {c['longest_gap_hours']}시간 비었습니다."
        detail = "그 사이의 중간 판은 놓쳤을 수 있습니다."
        out.append(Item("collect", text, detail, href=href, apps=mine))
    att = sum(int(s.get("attachment_errors") or 0) for s in c["sources"].values())
    if att:
        text = f"첨부를 받지 못한 적이 {att}번 있습니다."
        out.append(Item("collect", text, "다음 수집에서 다시 받습니다.", href=href, apps=mine))
    return out


def _budget_items(v: AppView) -> list[Item]:
    b = v.status["budget"]
    href, mine = f"apps/{v.id}#budget", (v.id,)
    later = "다 쓰면 새 정정의 영향 계산은 내일로 미뤄집니다(수집은 계속합니다)."
    out = []
    if b["daily"] and b["today"] >= BUDGET_WARN * b["daily"]:
        text = f"「{v.latest.title}」의 오늘 토큰이 {b['today']:,} / {b['daily']:,}입니다."
        out.append(Item("budget", text, later, href=href, apps=mine))
    shared, used = b.get("shared_daily"), b.get("shared_today")
    if shared and used is not None and used >= BUDGET_WARN * shared:
        text = f"다른 앱들이 함께 쓰는 몫의 오늘 토큰이 {used:,} / {shared:,}입니다."
        out.append(Item("budget", text, later, href=href, apps=mine))
    total, cap = b.get("all_today") or 0, b.get("all_daily") or 0
    if cap and total >= BUDGET_WARN * cap:
        text = f"하루 전체 한도의 오늘 토큰이 {total:,} / {cap:,}입니다."
        detail = "다 쓰면 모든 앱의 영향 계산이 내일로 미뤄집니다(수집은 계속합니다)."
        out.append(Item("budget", text, detail, href=href, apps=mine))
    return out


def _review_items(v: AppView) -> list[Item]:
    href, mine, out = f"apps/{v.id}#status", (v.id,), []
    f = v.status["fields"]
    total, weak = sum(f.values()), f.get("needs_review", 0)
    if total and weak / total > REVIEW_WARN:
        text = f"뽑은 값 {total}개 중 {weak}개는 근거가 약해 확인이 필요합니다."
        out.append(Item("review", text, href=href, apps=mine))
    a = v.status["attachments"]
    total, bad = sum(a.values()), a.get("needs_review", 0) + a.get("unsupported", 0)
    if total and bad / total > REVIEW_WARN:
        text = f"새 첨부 {total}개 중 {bad}개는 읽지 못했거나 확인이 필요합니다."
        out.append(Item("review", text, href=href, apps=mine))
    return out


MERGE = ("drift", "collect", "budget")  # 같은 출처·같은 몫의 문제는 한 줄로 모으고 닿는 앱을 잇는다


def _merged(items: list[Item]) -> list[Item]:
    out: list[Item] = []
    at: dict[tuple[str, str], int] = {}
    for i in items:
        key = (i.kind, i.text)
        if i.kind in MERGE and key in at:
            j = at[key]
            out[j] = replace(out[j], apps=tuple(dict.fromkeys(out[j].apps + i.apps)))
            continue
        if i.kind in MERGE:
            at[key] = len(out)
        out.append(i)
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
    항목마다 닿는 내 앱(apps)을 붙인다. 같은 출처·같은 몫의 문제만 한 줄로 모은다(MERGE).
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
            items.append(Item("held_alerts", text, detail, href=f"apps/{v.id}#status",
                              apps=(v.id,)))  # fmt: skip
    for d in drifts:
        readers = tuple(v.id for v in apps if d.source in {u.id for u in v.latest.sources})
        if not readers:
            continue
        verb = DRIFT_VERBS.get(d.kind, "한꺼번에 바뀌어")
        text = (
            f"{names.get(d.source, d.source)}의 {d.key} 값이 항목 {d.compared}개 중 "
            f"{d.changed}개에서 {verb} 붙잡아 두었습니다."
        )
        detail = "확인 전까지 이 키의 변경은 알리지 않습니다."
        items.append(Item("drift", text, detail, href="sources", apps=readers))
    for v in apps:
        if v.status is None:
            continue
        items += _collect_items(v) + _budget_items(v) + _review_items(v)
    return sorted(_merged(items), key=lambda i: KINDS.index(i.kind))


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
        if not vs or app_registry.is_agent(vs[-1].body):  # 에이전트 앱은 LLM 탭에서 본다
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


# --- 그림 자료 (docs/superpowers/specs/2026-12-01-console-look-design.md) ---

BADGE_COLORS: tuple[str, ...] = ("#2B59C3", "#F2A93B", "#12A39A", "#6A4BC4", "#D2457A", "#1E8A55")


def badge(app_id: str) -> str:
    """앱 배지 색. 같은 id는 늘 같은 색이다(hash()는 실행마다 달라 crc32를 쓴다)."""
    return BADGE_COLORS[zlib.crc32(app_id.encode()) % len(BADGE_COLORS)]


@dataclass(frozen=True)
class RunGrid:
    """지난 기간의 수집 실행을 출처마다 칸으로. 칸 값: ok(성공), fail(오류), none(그 실행에 없음).

    none은 실패가 아니다: 사용자 RSS·게시판 출처는 every_hours가 지났을 때만 받으므로 빠진 실행이
    흔하다. 실행 하나는 오류가 있으면 fail, 내 출처가 하나도 없으면(안 읽히는 파일 포함) none,
    그 밖에는 ok다. ok·failed는 그 수다."""

    times: list[datetime]
    rows: dict[str, list[str]]
    ok: int
    total: int
    last: datetime | None  # 마지막 실행, 시간대 있음

    def overall(self) -> list[str]:
        """실행마다 칸 하나: 오류가 있으면 fail, 내 출처가 하나도 없으면 none, 그 밖에는 ok."""
        return [_run_cell([r[i] for r in self.rows.values()]) for i in range(len(self.times))]

    @property
    def failed(self) -> int:
        return self.overall().count("fail")


def _run_cell(cells: list[str]) -> str:
    if "fail" in cells:
        return "fail"
    if cells and all(c == "none" for c in cells):
        return "none"
    return "ok"


def run_grid(
    root: Path | None, sources: Sequence[str], *, since: datetime, now: datetime
) -> RunGrid | None:
    if root is None:
        return None
    runs = runs_in(root, since, now)
    rows: dict[str, list[str]] = {s: [] for s in sources}
    ok = 0
    for _, data in runs:
        got = data.get("sources")
        got = got if isinstance(got, dict) else {}
        cells = []
        for src in sources:
            r = got.get(src)
            cell = "none" if not isinstance(r, dict) else ("fail" if r.get("error") else "ok")
            rows[src].append(cell)
            cells.append(cell)
        ok += _run_cell(cells) == "ok"
    times = [at for at, _ in runs]  # 실행 파일의 시각은 시간대 없는 로컬 시각이다
    last = times[-1].astimezone() if times else None  # 화면(kst)에는 시간대를 붙여 넘긴다
    return RunGrid(times, rows, ok, len(runs), last)


def _utc(t: datetime) -> datetime:
    """시간대 없는 DB 시각은 UTC로 본다(app_status._naive와 같은 규칙)."""
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


@dataclass(frozen=True)
class AlertDays:
    """앱마다의 칸(per_app)과 모두 더한 칸(total). 합계를 앱 id와 같은 사전에 두지 않는다
    (앱 id가 'all'일 수 있다)."""

    per_app: dict[str, list[int]]
    total: list[int]


def alerts_by_day(
    session: Session, app_ids: Sequence[str], *, now: datetime, days: int = 7
) -> AlertDays:
    """나간 알림을 24시간 칸 days개에. 칸 i는 [now-(days-i)일, now-(days-1-i)일)이고 마지막 칸은
    now 뒤도 받는다. 그래서 합이 상태 보고의 '나간 알림'(sent_at >= now-days일)과 같다."""
    out = {a: [0] * days for a in app_ids}
    total = [0] * days
    if app_ids:
        start = _utc(now) - timedelta(days=days)
        floor = (start - timedelta(days=1)).replace(
            tzinfo=None
        )  # 시간대가 어긋나도 넉넉히, 정확한 경계는 아래에서
        rows = session.execute(
            sa.select(OutboxAlert.app_id, OutboxAlert.sent_at).where(
                OutboxAlert.app_id.in_(list(app_ids)),
                OutboxAlert.status.in_(("sent", "corrected")),
                OutboxAlert.sent_at.is_not(None),
                OutboxAlert.sent_at >= floor,
            )
        ).all()
        for app_id, at in rows:
            since = _utc(at) - start
            if since < timedelta(0):
                continue
            i = min(int(since // timedelta(days=1)), days - 1)
            out[app_id][i] += 1
            total[i] += 1
    return AlertDays(out, total)


def severity_counts(items: Sequence[Item]) -> dict[str, int]:
    out = {"hold": 0, "block": 0, "info": 0}
    for i in items:
        out[SEVERITY[i.kind]] += 1
    return out


def next_deadline(cards: Sequence[dict], *, now: datetime) -> dict | None:
    """기다리는 결정 가운데 마감이 가장 이른 것. hours는 남은 시간(내림, 0 이상)."""
    held = [c for c in cards if c.get("status") == "held" and c.get("decide_by")]
    if not held:
        return None
    first = min(held, key=lambda c: _utc(datetime.fromisoformat(c["decide_by"])))
    left = _utc(datetime.fromisoformat(first["decide_by"])) - _utc(now)
    return {
        "id": first["id"],
        "what": first["what"],
        "at": first["decide_by"],
        "hours": max(0, int(left // timedelta(hours=1))),
    }
