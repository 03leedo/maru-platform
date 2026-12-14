"""앱 키 (설계 4.3). 러너 토큰과 같은 방식: 만들 때 원문을 한 번만 돌려주고 해시만 둔다.

issue(session, app_id, label, kind=, by=, at=)   (행, 원문). 비밀 키 mk_..., 공개 키 mp_...
resolve(session, token, at=)                     맞는 키(끊긴 키는 None). 마지막 사용은 KST 하루 단위
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta, timezone

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta.db.models import AppKeyRow
from noticedelta.events import new_ulid
from noticedelta.people import hash_token

TOKEN_BYTES = 24
MAX_LABEL = 50
KINDS = {"secret": "mk_", "publishable": "mp_"}
KST = timezone(timedelta(hours=9))


def issue(
    session: Session, app_id: str, label: str, *, kind: str = "secret", by: str, at: datetime
) -> tuple[AppKeyRow, str]:
    if kind not in KINDS:
        raise ValueError(f"키 종류는 {', '.join(KINDS)} 중 하나다")
    token = KINDS[kind] + secrets.token_urlsafe(TOKEN_BYTES)
    row = AppKeyRow(id=new_ulid(at), app_id=app_id, label=label[:MAX_LABEL], kind=kind,
                    token_hash=hash_token(token), prefix=token[:8], created_by=by,
                    created_at=at)  # fmt: skip
    session.add(row)
    session.flush()
    return row, token


def of_app(session: Session, app_id: str) -> list[AppKeyRow]:
    return list(
        session.scalars(
            sa.select(AppKeyRow)
            .where(AppKeyRow.app_id == app_id)
            .order_by(AppKeyRow.created_at, AppKeyRow.id)
        ).all()
    )


def revoke(session: Session, app_id: str, key_id: str, *, at: datetime) -> bool:
    row = session.get(AppKeyRow, key_id)
    if row is None or row.app_id != app_id:
        return False
    if row.revoked_at is None:
        row.revoked_at = at
        session.flush()
    return True


def _kst_day(t: datetime) -> object:
    if t.tzinfo is None:  # SQLite는 시간대를 버린다. 저장한 값은 UTC다
        t = t.replace(tzinfo=UTC)
    return t.astimezone(KST).date()


def resolve(session: Session, token: str, *, at: datetime) -> AppKeyRow | None:
    if not token:
        return None
    row = session.scalar(sa.select(AppKeyRow).where(AppKeyRow.token_hash == hash_token(token)))
    if row is None or row.revoked_at is not None:
        return None
    if row.last_used_at is None or _kst_day(row.last_used_at) != _kst_day(at):
        row.last_used_at = at  # 부른 쪽이 commit한다
    return row
