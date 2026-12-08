"""대시보드 블록 데이터 (docs/superpowers/specs/2026-12-03-home-dashboard-design.md).

    build(session, app, now=, root=)   앱 정의의 dashboard 칸을 블록마다 {type, title, width, data}로

모든 블록은 이 앱이 읽는 출처 안의 항목과 이 앱 이름으로 계산한 값만 읽는다. 사람 단위 값은 숫자로만 낸다
(구독자 목록이나 알림 내용은 내지 않는다). 대시보드 API(web/dashboard_api.py)와 데모 자료가 같은 함수를 쓴다.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta.appspec import (
    AlertsTrendBlock,
    AppDefinition,
    ChangesBlock,
    DeadlinesBlock,
    ItemsBlock,
    MetricBlock,
    SearchBlock,
    SourcesBlock,
)
from noticedelta.db import repo
from noticedelta.db.models import ChangeEvent, FieldValueRow, Item, ItemVersion, Notice, Source
from noticedelta.values import parse_kst_datetime
from noticedelta.web import console as calc
from noticedelta.web import front

METRIC_LABELS = {
    "open_items": "열린 항목",
    "changed_7d": "7일 안에 바뀐 항목",
    "alerts_7d": "7일 동안 보낸 알림",
    "watchers": "지켜보는 사람",
}
DEFAULT_TITLES = {
    "deadlines": "다가오는 마감",
    "changes": "최근 바뀐 항목",
    "items": "열린 항목",
    "alerts_trend": "알림 추이",
    "sources": "출처 수집 상태",
    "search": "문서 조각 검색",
}
TREND_DAYS = 7
MAX_ROWS = 50  # 바뀐 항목 블록이 내는 줄 수의 상한


def _sources(app: AppDefinition) -> list[str]:
    return [u.id for u in app.sources]


def _labels(app: AppDefinition) -> dict[str, str]:
    return dict(app.labels.fields) if app.labels else {}


def _naive_floor(at: datetime) -> datetime:
    """DB의 시간대 없는 시각과 견줄 넉넉한 아래 경계. 정확한 경계는 _utc로 다시 본다."""
    return (calc._utc(at) - timedelta(days=1)).replace(tzinfo=None)


def _links(session: Session, app: AppDefinition, item_ids: Iterable[str]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for item_id, url in session.execute(
        sa.select(Notice.item_id, Notice.url).where(
            Notice.item_id.in_(list(item_ids)), Notice.source_id.in_(_sources(app))
        )
    ):
        if out.get(item_id) is None:
            out[item_id] = front._web(url)
    return out


def _open_items(session: Session, app: AppDefinition, limit: int | None = None) -> list[Item]:
    q = sa.select(Item).where(front._open_in(app)).order_by(Item.created_at.desc(), Item.id)
    return list(session.scalars(q if limit is None else q.limit(limit)))


def _in_sources(app: AppDefinition):
    """이 앱이 읽는 출처에 게시물이 있는 항목(열림·닫힘 모두)."""
    return sa.exists().where(Notice.item_id == Item.id, Notice.source_id.in_(_sources(app)))


def _values(session: Session, app: AppDefinition, version_ids: Iterable[str],
            names: Iterable[str]) -> dict[tuple[str, str], Any]:  # fmt: skip
    """{(판 id, 필드): 값}. 이 앱이 계산한 값만. 같은 판·필드에 앱의 여러 판 값이 있으면
    보는 판(app.version)의 값, 없으면 그보다 앞선 판 가운데 가장 새 것(repo.for_version)."""
    ids, wanted = list(version_ids), list(names)
    if not ids or not wanted:
        return {}
    rows = session.execute(
        sa.select(
            FieldValueRow.item_version_id,
            FieldValueRow.name,
            FieldValueRow.value,
            FieldValueRow.app_version,
        ).where(  # fmt: skip
            FieldValueRow.app_id == app.id,
            FieldValueRow.item_version_id.in_(ids),
            FieldValueRow.name.in_(wanted),
        )
    ).all()
    groups: dict[tuple[str, str], list] = {}
    for row in rows:
        groups.setdefault((row.item_version_id, row.name), []).append(row)
    return {key: repo.for_version(group, app.version)[0].value for key, group in groups.items()}


def _current_versions(session: Session, items: list[Item]) -> dict[str, str]:
    """{항목 id: 지금 판의 id}."""
    if not items:
        return {}
    numbers = {i.id: i.current_version_no for i in items}
    out = {}
    for vid, item_id, no in session.execute(
        sa.select(ItemVersion.id, ItemVersion.item_id, ItemVersion.version_no).where(
            ItemVersion.item_id.in_(list(numbers))
        )
    ):
        if numbers.get(item_id) == no:
            out[item_id] = vid
    return out


def _shown(value: Any) -> str:
    return "" if value is None else calc.show(value)


def _changed_events(session: Session, app: AppDefinition, *, now: datetime, days: int, limit: int):
    """기간 안의 바뀜 기록을 최근 순으로 limit개까지. 넉넉한 아래 경계로 읽고 정확한 경계로 거른다.

    최근 순이라 경계 밖 줄은 기간 안 줄을 다 지난 뒤에만 나온다. 그래서 limit으로 자른 뒤 걸러도 빠지는 줄이 없다.
    """
    since = calc._utc(now) - timedelta(days=days)
    rows = session.execute(
        sa.select(ChangeEvent, Item)
        .join(Item, Item.id == ChangeEvent.item_id)
        .where(_in_sources(app), ChangeEvent.created_at >= _naive_floor(since))
        .order_by(ChangeEvent.created_at.desc(), ChangeEvent.id)
        .limit(limit)
    ).all()
    return [(e, i) for e, i in rows if calc._utc(e.created_at) >= since]


def _changed_count(session: Session, app: AppDefinition, *, now: datetime, days: int) -> int:
    """기간 안에 바뀐 항목 수. 항목마다 마지막 바뀐 시각 하나만 읽는다(바뀜 기록 전체를 읽지 않는다)."""
    since = calc._utc(now) - timedelta(days=days)
    last = session.execute(
        sa.select(ChangeEvent.item_id, sa.func.max(ChangeEvent.created_at))
        .join(Item, Item.id == ChangeEvent.item_id)
        .where(_in_sources(app), ChangeEvent.created_at >= _naive_floor(since))
        .group_by(ChangeEvent.item_id)
    ).all()
    return sum(1 for _, at in last if calc._utc(at) >= since)


def _metric(session: Session, app: AppDefinition, b: MetricBlock, *, now: datetime) -> dict:
    if b.what == "open_items":
        value = session.scalar(
            sa.select(sa.func.count()).select_from(Item).where(front._open_in(app))
        )
    elif b.what == "changed_7d":
        value = _changed_count(session, app, now=now, days=7)
    elif b.what == "alerts_7d":
        value = sum(calc.alerts_by_day(session, [app.id], now=now, days=7).per_app[app.id])
    else:
        value = front.watchers(session, app.id)
    return {"value": int(value or 0), "label": METRIC_LABELS[b.what]}


def _deadlines(session: Session, app: AppDefinition, b: DeadlinesBlock, *, now: datetime) -> dict:
    items = _open_items(session, app)
    current = _current_versions(session, items)
    values = _values(session, app, current.values(), [b.field])
    today = now.astimezone(calc.KST).date()
    rows = []
    for item in items:
        raw = values.get((current.get(item.id, ""), b.field))
        at = parse_kst_datetime(str(raw)) if raw is not None else None
        if at is None or at < now:
            continue
        left = (at.astimezone(calc.KST).date() - today).days
        if left <= b.days:
            rows.append((at, {"item_id": item.id, "title": item.title, "value": _shown(raw),
                              "days_left": left}))  # fmt: skip
    rows.sort(key=lambda r: (r[0], r[1]["item_id"]))
    links = _links(session, app, [r["item_id"] for _, r in rows])
    out = [r | {"url": links.get(r["item_id"])} for _, r in rows]
    return {"field": b.field, "label": _labels(app).get(b.field, b.field), "rows": out}


CHANGED_LISTS = ("added", "removed", "modified", "unknown")


def _paragraphs(c: dict | None) -> int:
    """바뀐 문단 수. 수집이 남기는 모양(목록마다 문단 id)이면 바뀐 목록만 더하고, 옛 모양({문단: 종류})은 키 수."""
    c = c or {}
    if any(k in c for k in CHANGED_LISTS):
        return sum(len(c.get(k) or ()) for k in CHANGED_LISTS)
    return len(c)


def _changes(session: Session, app: AppDefinition, b: ChangesBlock, *, now: datetime) -> dict:
    events = _changed_events(session, app, now=now, days=b.days, limit=MAX_ROWS)
    versions = [v for e, _ in events for v in (e.from_version_id, e.to_version_id) if v]
    values = _values(session, app, versions, b.fields)
    labels = _labels(app)
    links = _links(session, app, [i.id for _, i in events])
    rows = []
    for e, item in events:
        fields = []
        for name in b.fields:
            before = values.get((e.from_version_id or "", name))
            after = values.get((e.to_version_id, name))
            if before != after:
                fields.append({"name": name, "label": labels.get(name, name),
                               "before": _shown(before), "after": _shown(after)})  # fmt: skip
        rows.append({"item_id": item.id, "title": item.title, "url": links.get(item.id),
                     "at": calc._utc(e.created_at).isoformat(),
                     "paragraphs": _paragraphs(e.changed_lineages), "fields": fields})  # fmt: skip
    return {"rows": rows}


def _items(session: Session, app: AppDefinition, b: ItemsBlock) -> dict:
    items = _open_items(session, app, b.limit)
    current = _current_versions(session, items)
    values = _values(session, app, current.values(), b.fields)
    labels = _labels(app)
    links = _links(session, app, [i.id for i in items])
    rows = [{"item_id": i.id, "title": i.title, "url": links.get(i.id),
             "values": [_shown(values.get((current.get(i.id, ""), n))) for n in b.fields]}
            for i in items]  # fmt: skip
    return {"columns": [{"name": n, "label": labels.get(n, n)} for n in b.fields], "rows": rows}


def _trend(session: Session, app: AppDefinition, *, now: datetime) -> dict:
    days = calc.alerts_by_day(session, [app.id], now=now, days=TREND_DAYS).per_app[app.id]
    ends = [now - timedelta(days=TREND_DAYS - 1 - i) for i in range(TREND_DAYS)]
    return {"days": days, "labels": [e.astimezone(calc.KST).strftime("%m/%d") for e in ends]}


def _source_state(
    session: Session, app: AppDefinition, *, now: datetime, root: Path | None
) -> dict:
    grid = calc.run_grid(root, _sources(app), since=now - calc.WINDOW, now=now)
    if grid is None:
        return {"available": False}
    names = dict(
        session.execute(sa.select(Source.id, Source.name).where(Source.id.in_(_sources(app)))).all()
    )
    return {
        "available": True,
        "ok": grid.ok,
        "total": grid.total,
        "last": grid.last.isoformat() if grid.last else None,
        "rows": [
            {"id": sid, "name": names.get(sid, sid), "cells": cells}
            for sid, cells in grid.rows.items()
        ],
    }


def _block_data(
    session: Session, app: AppDefinition, b, *, now: datetime, root: Path | None
) -> dict:
    if isinstance(b, MetricBlock):
        return _metric(session, app, b, now=now)
    if isinstance(b, DeadlinesBlock):
        return _deadlines(session, app, b, now=now)
    if isinstance(b, ChangesBlock):
        return _changes(session, app, b, now=now)
    if isinstance(b, ItemsBlock):
        return _items(session, app, b)
    if isinstance(b, AlertsTrendBlock):
        return _trend(session, app, now=now)
    if isinstance(b, SourcesBlock):
        return _source_state(session, app, now=now, root=root)
    assert isinstance(b, SearchBlock)
    return {}  # 검색은 /api/apps/<앱>/search로 따로 부른다


def _title(b) -> str:
    if b.title:
        return b.title
    if isinstance(b, MetricBlock):
        return METRIC_LABELS[b.what]
    return DEFAULT_TITLES[b.type]


def build(session: Session, app: AppDefinition, *, now: datetime, root: Path | None) -> dict:
    """대시보드 정의와 블록 데이터. 대시보드가 없는 판이면 blocks가 비어 있다."""
    spec = app.dashboard
    blocks = [] if spec is None else [
        {"type": b.type, "title": _title(b), "width": b.width,
         "data": _block_data(session, app, b, now=now, root=root)}
        for b in spec.blocks
    ]  # fmt: skip
    return {
        "app": {"id": app.id, "title": app.title, "version": app.version},
        "dashboard": None if spec is None else {"title": spec.title},
        "generated_at": now.isoformat(),
        "blocks": blocks,
    }
