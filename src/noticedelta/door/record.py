"""LLM 문의 호출 기록 (설계 8장).

기록은 호출을 막지 않는다. put은 큐에 넣기만 하고, 쓰기 스레드가 묶어서 넣는다. DB가 잠깐 안 되면 그 묶음을
큐 앞으로 되돌리고, 큐가 cap을 넘는 만큼 오래된 것부터 버리며 센다(부산대 3팀 llm_usage 방식).
원문은 기록 수준이 masked·full일 때만 llm_body에, 보관 기한(retention_days)과 함께 넣는다.

    w = Writer(factory); w.put(Call(...))     # 막지 않음
    purge(session, now=)                       # 앱마다 보관 기한이 지난 기록과 본문
    forget(session, app_id, ref)               # 그 사람의 기록에서 user_ref를 비우고 본문을 지운다
"""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta.db.models import LlmBodyRow, LlmCallRow
from noticedelta.door import apps

DEFAULT_RETENTION = 30


@dataclass
class Call:
    id: str
    app_id: str
    app_version: int
    created_at: datetime
    outcome: str
    session: str | None = None
    user_ref: str | None = None
    step: str | None = None
    prompt_name: str | None = None
    prompt_fingerprint: str | None = None
    alias: str | None = None
    upstream: str | None = None
    model: str | None = None
    mode: str = "gateway"
    stream: bool = False
    input_tokens: int = 0
    cached_input_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cost_krw: float | None = None
    http_status: int | None = None
    elapsed_ms: int = 0
    ttft_ms: int | None = None
    fallback_from: str | None = None
    dropped_params: list = field(default_factory=list)
    mask_counts: dict = field(default_factory=dict)
    discarded: bool = False
    body: tuple[str, dict, dict] | None = None  # (수준, 요청, 응답)
    retention_days: int = DEFAULT_RETENTION

    def row(self) -> LlmCallRow:
        values = asdict(self)
        values.pop("body")
        values.pop("retention_days")
        return LlmCallRow(**values)


def user_ref(salt: bytes, user: str) -> str:
    """개발자가 준 사람 id → 앱별 소금 HMAC 앞 32자. 이메일이어도 기록에 그대로 남지 않는다."""
    return hmac.new(salt, user.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


class Writer:
    def __init__(
        self,
        factory: Callable[[], Session],
        *,
        cap: int = 10_000,
        batch: int = 200,
        interval: float = 1.0,
        autostart: bool = True,
    ):
        self.factory = factory
        self.cap = cap
        self.batch = batch
        self.interval = interval
        self.autostart = autostart
        self.dropped = 0
        self.written = 0
        self._q: deque[Call] = deque()
        self._lock = threading.Lock()
        self._flushing = threading.Lock()  # 쓰는 쪽은 하나(스레드와 시험의 flush가 겹치지 않게)
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def _trim(self) -> None:
        while len(self._q) > self.cap:
            self._q.popleft()
            self.dropped += 1

    def put(self, call: Call) -> None:
        with self._lock:
            self._q.append(call)
            self._trim()
        if self.autostart and self._thread is None:
            self.start()
        self._wake.set()

    def pending(self) -> list[Call]:
        with self._lock:
            return list(self._q)

    def _write(self, calls: list[Call]) -> None:
        with self.factory() as s:
            for c in calls:
                s.add(c.row())
                if c.body is not None:
                    level, request, response = c.body
                    s.add(LlmBodyRow(call_id=c.id, level=level, request=request, response=response,
                                     expires_at=c.created_at + timedelta(days=c.retention_days)))  # fmt: skip
            s.commit()

    def flush(self) -> int:
        """지금 큐를 써 본다. 쓴 수(실패하면 그 묶음은 큐 앞으로 돌아가고 멈춘다)."""
        written = 0
        with self._flushing:
            while True:
                with self._lock:
                    calls = [self._q.popleft() for _ in range(min(self.batch, len(self._q)))]
                if not calls:
                    break
                try:
                    self._write(calls)
                except Exception:  # 기록 실패가 호출을 막지 않는다. 다음 차례에 다시
                    with self._lock:
                        self._q.extendleft(reversed(calls))
                        self._trim()
                    break
                written += len(calls)
        self.written += written
        return written

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="door-writer", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while True:
            self._wake.wait(self.interval)
            self._wake.clear()
            self.flush()

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """큐가 빌 때까지 기다린다(시험·종료용)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self._lock:
                empty = not self._q
            if empty and not self._flushing.locked():
                return True
            time.sleep(0.01)
        return False


def purge(session: Session, *, now: datetime) -> int:
    """앱마다 보관 기한이 지난 호출과, 기한이 지난 본문을 지운다. 지운 호출 수."""
    removed = 0
    for app_id in session.scalars(sa.select(LlmCallRow.app_id).distinct()).all():
        got = apps.load(session, app_id)
        days = got.llm.retention_days if got is not None else DEFAULT_RETENTION
        old = sa.select(LlmCallRow.id).where(
            LlmCallRow.app_id == app_id, LlmCallRow.created_at < now - timedelta(days=days)
        )
        session.execute(sa.delete(LlmBodyRow).where(LlmBodyRow.call_id.in_(old)))
        removed += session.execute(
            sa.delete(LlmCallRow).where(
                LlmCallRow.app_id == app_id, LlmCallRow.created_at < now - timedelta(days=days)
            )
        ).rowcount
    session.execute(sa.delete(LlmBodyRow).where(LlmBodyRow.expires_at <= now))
    session.flush()
    return removed


def forget(session: Session, app_id: str, ref: str) -> int:
    ids = list(
        session.scalars(
            sa.select(LlmCallRow.id).where(LlmCallRow.app_id == app_id, LlmCallRow.user_ref == ref)
        )
    )
    if not ids:
        return 0
    session.execute(sa.delete(LlmBodyRow).where(LlmBodyRow.call_id.in_(ids)))
    session.execute(sa.update(LlmCallRow).where(LlmCallRow.id.in_(ids)).values(user_ref=None))
    session.flush()
    return len(ids)


def discard(session: Session, app_id: str, call_id: str) -> bool:
    row = session.get(LlmCallRow, call_id)
    if row is None or row.app_id != app_id:
        return False
    row.discarded = True
    session.flush()
    return True
