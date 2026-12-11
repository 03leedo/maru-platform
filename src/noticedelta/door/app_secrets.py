"""앱 비밀값과 이름 명단 (설계 4.3). 금고 열쇠(vault.Cipher)로 암호화해 둔다.

값은 어떤 API로도 돌려주지 않는다(listed는 이름과 바꾼 날만). 이름이 ~로 시작하는 비밀값은 플랫폼 내부용
(사람 id 소금 ~user-salt)이라 주인도 넣거나 볼 수 없다. 모듈 이름이 stdlib secrets와 겹치지 않게 app_secrets다.
"""

from __future__ import annotations

import base64
import os
import re
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta.db.models import AppNamesRow, AppSecretRow
from noticedelta.vault import Cipher

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
MAX_VALUE = 4096
SALT = "~user-salt"


def _check(name: str, value: str) -> None:
    if not NAME.match(name):
        raise ValueError("비밀값 이름은 영문 소문자·숫자·-로 63자까지다(예: elice-luna)")
    if not 0 < len(value) <= MAX_VALUE:
        raise ValueError(f"비밀값은 1~{MAX_VALUE}자다")


def _put(
    session: Session, cipher: Cipher, app_id: str, name: str, value: str, *, by: str, at: datetime
) -> None:
    row = session.get(AppSecretRow, (app_id, name))
    if row is None:
        row = AppSecretRow(app_id=app_id, name=name, created_by=by, created_at=at)
        session.add(row)
    row.ciphertext = cipher.encrypt(value)
    row.updated_at = at
    session.flush()


def put(
    session: Session, cipher: Cipher, app_id: str, name: str, value: str, *, by: str, at: datetime
) -> None:
    _check(name, value)
    _put(session, cipher, app_id, name, value, by=by, at=at)


def get(session: Session, cipher: Cipher, app_id: str, name: str) -> str | None:
    row = session.get(AppSecretRow, (app_id, name))
    return None if row is None else str(cipher.decrypt(row.ciphertext))


def delete(session: Session, app_id: str, name: str) -> bool:
    if name.startswith("~"):
        return False
    row = session.get(AppSecretRow, (app_id, name))
    if row is None:
        return False
    session.delete(row)
    session.flush()
    return True


def listed(session: Session, app_id: str) -> list[dict]:
    rows = session.scalars(
        sa.select(AppSecretRow).where(AppSecretRow.app_id == app_id).order_by(AppSecretRow.name)
    ).all()
    return [
        {"name": r.name, "updated_at": r.updated_at} for r in rows if not r.name.startswith("~")
    ]


def user_salt(session: Session, cipher: Cipher, app_id: str, *, at: datetime) -> bytes:
    """사람 id를 HMAC할 앱별 소금(32바이트). 없으면 만든다."""
    got = get(session, cipher, app_id, SALT)
    if got is not None:
        return base64.b64decode(got)
    raw = os.urandom(32)
    _put(session, cipher, app_id, SALT, base64.b64encode(raw).decode("ascii"), by="platform", at=at)
    return raw


def put_names(
    session: Session, cipher: Cipher, app_id: str, people: list[dict], *, by: str, at: datetime
) -> None:
    """이름 명단을 통째로 바꾼다. 모양 검사는 부른 쪽(door.names.parse_people)이 한다."""
    row = session.get(AppNamesRow, app_id)
    if row is None:
        row = AppNamesRow(app_id=app_id)
        session.add(row)
    row.ciphertext = cipher.encrypt(people)
    row.count = len(people)
    row.updated_by = by
    row.updated_at = at
    session.flush()


def get_names(session: Session, cipher: Cipher, app_id: str) -> list[dict]:
    row = session.get(AppNamesRow, app_id)
    return [] if row is None else list(cipher.decrypt(row.ciphertext))
