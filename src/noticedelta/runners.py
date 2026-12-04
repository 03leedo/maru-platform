"""기관 안 러너의 마루 쪽 (runner-v0 설계 5장): 러너 토큰 내기·끊기, 보고 받기.

러너 토큰은 사람 링크 토큰과 다른 표에 있다. 그래서 러너 토큰으로 콘솔을 열 수 없고, 사람 토큰으로
보고할 수 없다. 원문은 낼 때 한 번만 돌려주고 해시로만 둔다.

보고는 수와 해시만 받는다. 정한 칸 밖의 것이 오면(본문, 파일 이름 등) 통째로 거절한다.
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta.db.models import RunnerRow
from noticedelta.events import new_ulid
from noticedelta.people import hash_token

TOKEN_BYTES = 24
MAX_LABEL = 50
REPORTS_PER_MINUTE = 10  # watch는 10초보다 자주 훑지 않는다(cli.MIN_EVERY): 1분에 6번까지 + 여유
MAX_CHANGES = 20
MAX_COUNT = 10**9
DOC_REF = re.compile(r"[0-9a-f]{16}")
VERSION = re.compile(r"[0-9A-Za-z.+-]{1,20}")
COUNTS = ("documents", "segments", "failed")
CHANGE_COUNTS = ("added", "removed", "modified")


class BadReport(ValueError):
    pass


def issue(
    session: Session, app_id: str, label: str, *, by: str, at: datetime
) -> tuple[RunnerRow, str]:
    """러너 하나를 만든다. 토큰 원문은 여기서 한 번만 돌려준다."""
    token = secrets.token_urlsafe(TOKEN_BYTES)
    row = RunnerRow(id=new_ulid(at), app_id=app_id, label=label, token_hash=hash_token(token),
                    created_by=by, created_at=at)  # fmt: skip
    session.add(row)
    session.flush()
    return row, token


def of_app(session: Session, app_id: str) -> list[RunnerRow]:
    return list(
        session.scalars(
            sa.select(RunnerRow).where(RunnerRow.app_id == app_id).order_by(RunnerRow.created_at)
        )
    )


def revoke(session: Session, app_id: str, runner_id: str, *, at: datetime) -> bool:
    """끊는다. 다시 이을 수 없다(새 러너를 만든다). 그 앱의 러너가 아니면 False."""
    row = session.get(RunnerRow, runner_id)
    if row is None or row.app_id != app_id:
        return False
    if row.revoked_at is None:
        row.revoked_at = at
    return True


def resolve(session: Session, token: str) -> RunnerRow | None:
    """러너 토큰의 러너. 없거나 끊겼으면 None."""
    if not token or len(token) > 128:
        return None
    row = session.scalar(sa.select(RunnerRow).where(RunnerRow.token_hash == hash_token(token)))
    return row if row is not None and row.revoked_at is None else None


def _count(value: Any, *, low: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= MAX_COUNT:
        raise BadReport(f"수는 {low} 이상의 정수다")
    return value


def _stamp(value: Any, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    """시간대가 있는 ISO 시각만. UTC로 다시 써서 둔다(시각 칸에 다른 글을 실을 수 없게)."""
    try:
        t = datetime.fromisoformat(value) if isinstance(value, str) and len(value) <= 40 else None
    except ValueError:
        t = None
    if t is None or t.tzinfo is None:
        raise BadReport("시각은 시간대가 있는 ISO 시각이다")
    return t.astimezone(UTC).isoformat()


def _exact(got: Any, keys: set[str], what: str) -> dict:
    if not isinstance(got, dict) or set(got) != keys:
        raise BadReport(f"{what}의 칸은 {', '.join(sorted(keys))}만이다")
    return got


def clean_report(got: Any) -> dict:
    """러너 보고를 거른다. 정한 칸만, 정한 모양만. 아니면 BadReport."""
    top = _exact(got, {"runner_version", *COUNTS, "scanned_at", "changes"}, "보고")
    version = top["runner_version"]
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise BadReport("runner_version은 20자 안의 영문·숫자·.+-다")
    changes = top["changes"]
    if not isinstance(changes, list) or len(changes) > MAX_CHANGES:
        raise BadReport(f"changes는 {MAX_CHANGES}개까지다")
    out_changes = []
    for c in changes:
        c = _exact(c, {"doc", "version", *CHANGE_COUNTS, "at"}, "판 바뀜")
        if not isinstance(c["doc"], str) or not DOC_REF.fullmatch(c["doc"]):
            raise BadReport("doc은 16자 해시다(파일 이름을 보내지 않는다)")
        out_changes.append({"doc": c["doc"], "version": _count(c["version"], low=1),
                            **{k: _count(c[k]) for k in CHANGE_COUNTS}, "at": _stamp(c["at"])})  # fmt: skip
    return {"runner_version": version, **{k: _count(top[k]) for k in COUNTS},
            "scanned_at": _stamp(top["scanned_at"], optional=True), "changes": out_changes}  # fmt: skip


def record(row: RunnerRow, report: Any, *, at: datetime) -> None:
    """거른 보고를 마지막 보고로 둔다(보고 기록을 쌓지 않는다: v0)."""
    row.last_report = clean_report(report)
    row.last_seen_at = at
