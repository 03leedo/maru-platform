"""앱의 앞문: 마루가 앱 정의에서 만드는 화면의 계산 (docs/superpowers/specs/2026-12-02-app-front-design.md).

    /a/<앱>             누구나: 앱 소개, 출처 표기, 지켜볼 항목 고르기
    /p/<토큰>/a/<앱>    내 앱: 지켜보는 항목, 그만두기, 이 앱의 알림함

지켜보기 행은 파이프라인이 읽는 구독 행(SubscriptionRow: 사람, 항목, 앱, 판, 지켜볼 필드)이다.
그 항목의 필드가 바뀌면 영향 계산이 그 사람에게 알림을 만들어 알림함으로 보낸다.

구독 표의 유일 제약은 (사람, 항목)이다(앱이 빠져 있다). 그래서 한 사람이 같은 항목을 두 앱에서 지켜볼 수
없다. 다른 앱에서 이미 지켜보는 항목은 건너뛰고 그 수를 알린다(제약을 바꾸는 마이그레이션은 뒤에).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta import app_registry
from noticedelta.agent import source_attribution
from noticedelta.appspec import AppDefinition
from noticedelta.db.models import Item, Notice, OutboxAlert, SubscriptionRow

PAGE = 30  # 한 쪽에 보일 항목 수
MAX_PICK = 50  # 한 번에 고를 수 있는 항목 수


def alert_fields(app: AppDefinition) -> list[str]:
    """지켜볼 필드: 값이 바뀌면 알리는 규칙(field_changed)에 적힌 필드."""
    return list(
        dict.fromkeys(f for r in app.alerts.rules if r.on == "field_changed" for f in r.fields)
    )


def app_card(session: Session, app_id: str) -> dict | None:
    """화면 머리: 켠 판이 없으면 None."""
    app = app_registry.current(session, app_id)
    if app is None:
        return None
    labels = app.labels.fields if app.labels else {}
    fields = alert_fields(app)
    return {
        "app": app,
        "sources": [source_attribution(session, u.id) for u in app.sources],
        "fields": fields,
        "field_labels": [labels.get(f, f) for f in fields],
        # 지켜보기 앱이어도 값이 바뀌면 알리는 규칙이 없으면 알림이 오지 않으므로 받지 않는다
        "watchable": app.subjects.model == "watchlist" and bool(fields),
    }


def _source_ids(app: AppDefinition) -> list[str]:
    return [u.id for u in app.sources]


def _open_in(app: AppDefinition):
    """이 앱이 읽는 출처에 열린 게시물이 있는 항목."""
    return sa.exists().where(
        Notice.item_id == Item.id,
        Notice.source_id.in_(_source_ids(app)),
        Notice.status == "open",
    )


def _web(url: str | None) -> str | None:
    """원문 링크는 http(s)만 화면에 낸다(출처가 준 javascript: 같은 주소를 막는다)."""
    return url if url and url.lower().startswith(("http://", "https://")) else None


def items(session: Session, app: AppDefinition, *, q: str = "", limit: int = PAGE) -> list[dict]:
    """앱이 읽는 출처의 열린 항목, 최근 것부터. q는 제목 부분 일치(%, _는 글자 그대로)."""
    query = sa.select(Item).where(_open_in(app))
    if q.strip():
        query = query.where(Item.title.contains(q.strip(), autoescape=True))
    found = session.scalars(query.order_by(Item.created_at.desc(), Item.id).limit(limit)).all()
    links: dict[str, tuple[str | None, str]] = {}
    for item_id, url, source in session.execute(
        sa.select(Notice.item_id, Notice.url, Notice.source_id).where(
            Notice.item_id.in_([i.id for i in found]), Notice.source_id.in_(_source_ids(app))
        )
    ):
        if links.get(item_id, (None,))[0] is None:
            links[item_id] = (_web(url), source)
    return [{"item_id": i.id, "title": i.title, "org": i.org, "url": links.get(i.id, (None, ""))[0],
             "source": links.get(i.id, (None, ""))[1]} for i in found]  # fmt: skip


def check_items(session: Session, app: AppDefinition, item_ids: Sequence[str]) -> list[str]:
    """고른 항목이 모두 앱이 읽는 출처의 항목인지 본다. 겹침을 뺀 목록을 주고, 아니면 ValueError."""
    ids = list(dict.fromkeys(i.strip() for i in item_ids if i and i.strip()))
    if not ids:
        raise ValueError("고른 항목이 없습니다")
    if len(ids) > MAX_PICK:
        raise ValueError(f"한 번에 {MAX_PICK}개까지 고릅니다")
    known = set(session.scalars(sa.select(Item.id).where(Item.id.in_(ids), _open_in(app))))
    if missing := [i for i in ids if i not in known]:
        raise ValueError(f"이 앱이 읽는 열린 공고가 아닙니다: {', '.join(missing[:5])}")
    return ids


def watch(session: Session, app: AppDefinition, person_id: str, item_ids: Sequence[str]) -> dict:
    """지켜보기 행을 만든다. 이미 있으면 그대로 두고, 다른 앱에서 지켜보는 항목은 건너뛴다."""
    ids = check_items(session, app, item_ids)
    existing = {
        r.item_id: r
        for r in session.scalars(
            sa.select(SubscriptionRow).where(
                SubscriptionRow.person_id == person_id, SubscriptionRow.item_id.in_(ids)
            )
        )
    }
    added = elsewhere = 0
    fields = alert_fields(app)
    for item_id in ids:
        row = existing.get(item_id)
        if row is None:
            session.add(SubscriptionRow(person_id=person_id, item_id=item_id, fields=fields,
                                        app_id=app.id, app_version=app.version))  # fmt: skip
            added += 1
        elif row.app_id != app.id:
            elsewhere += 1
        else:  # 같은 앱을 다시 고르면 지금 켠 판의 필드로 고친다
            row.fields, row.app_version = fields, app.version
    session.flush()
    return {"added": added, "elsewhere": elsewhere}


def unwatch(session: Session, app_id: str, person_id: str, item_id: str) -> bool:
    row = session.scalar(
        sa.select(SubscriptionRow).where(
            SubscriptionRow.person_id == person_id,
            SubscriptionRow.item_id == item_id,
            SubscriptionRow.app_id == app_id,
        )
    )
    if row is None:
        return False
    session.delete(row)
    session.flush()
    return True


def watched(session: Session, app_id: str, person_id: str) -> list[dict]:
    rows = session.execute(
        sa.select(Item.id, Item.title, Item.org)
        .join(SubscriptionRow, SubscriptionRow.item_id == Item.id)
        .where(SubscriptionRow.person_id == person_id, SubscriptionRow.app_id == app_id)
        .order_by(Item.title)
    ).all()
    return [{"item_id": i, "title": t, "org": o} for i, t, o in rows]


def watchers(session: Session, app_id: str) -> int:
    """이 앱의 항목을 하나라도 지켜보는 사람 수(콘솔)."""
    return session.scalar(
        sa.select(sa.func.count(sa.distinct(SubscriptionRow.person_id))).where(
            SubscriptionRow.app_id == app_id
        )
    )


def app_alerts(session: Session, app_id: str, person_id: str, limit: int = 50) -> list[dict]:
    """이 앱이 이 사람에게 보낸 알림(다른 앱의 알림은 넣지 않는다)."""
    rows = session.scalars(
        sa.select(OutboxAlert)
        .where(
            OutboxAlert.person_id == person_id,
            OutboxAlert.app_id == app_id,
            OutboxAlert.status.in_(("sent", "corrected")),
        )
        .order_by(OutboxAlert.sent_at.desc())
        .limit(limit)
    )
    return [{"id": a.id, "message": a.payload.get("message", ""), "sent_at": a.sent_at,
             "status": a.status, "item_id": a.item_id} for a in rows]  # fmt: skip
