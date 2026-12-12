"""LLM 문의 예산 (설계 7장). 보내기 전에 막는다.

- 금액(개발자 업스트림): llm.budget.daily_krw·monthly_krw(KST 날짜). 쓴 금액 + 이번 어림이 넘으면 막는다.
- 선택 단계(optional_steps): 상한의 80%에서 먼저 막고, 쓴 금액을 모를 때(DB에서 못 읽음)도 막는다.
  필수 단계는 상한에서만 막는다(모를 때는 보낸다).
- 마루 무료 모델(pickle): 돈은 안 들지만 마루 키의 하루 토큰을 나눠 쓴다. 앱별 하루 토큰
  (app_budget, 없으면 20,000)과 문 전체 하루 토큰(NOTICEDELTA_DOOR_DAILY_TOKENS)을 넘을 어림이면 막는다.
- 실행당 호출 수(max_calls_per_session): 세션이 있을 때만. 새는 반복문을 막는다.

쓴 양은 메모리에 두고 호출마다 더한다. 앱을 처음 볼 때(그리고 KST 날·달이 바뀔 때) 기록 표에서 다시 읽는다.
**서버 프로세스가 하나라는 가정이다**(uvicorn 기본). 여럿 띄우면 합계가 프로세스마다 갈린다 — 그때는 DB 합계나
공유 저장소로 바꾼다.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta import app_registry
from noticedelta.db.models import LlmCallRow
from noticedelta.door.spec import PICKLE, DoorBudget, Target

KST = timezone(timedelta(hours=9))
OPTIONAL_SHARE = 0.8
MAX_SESSIONS = 10_000


class Blocked(Exception):
    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


@dataclass
class _Totals:
    day: date
    month: tuple[int, int]
    known: bool = False
    krw_day: float = 0.0
    krw_month: float = 0.0
    pickle_day: int = 0
    pickle_limit: int = app_registry.DEFAULT_DAILY_TOKENS


def _bounds(now: datetime) -> tuple[date, tuple[int, int], datetime, datetime]:
    local = now.astimezone(KST)
    day_start = datetime(local.year, local.month, local.day, tzinfo=KST)
    month_start = datetime(local.year, local.month, 1, tzinfo=KST)
    return local.date(), (local.year, local.month), day_start, month_start


class Spend:
    def __init__(
        self,
        factory: Callable[[], Session],
        *,
        door_daily_tokens: int,
        clock: Callable[[], datetime],
    ):
        self.factory = factory
        self.door_daily_tokens = door_daily_tokens
        self.clock = clock
        self._lock = threading.Lock()
        self._apps: dict[str, _Totals] = {}
        self._door: tuple[date, int] | None = None  # (KST 날, 피클 토큰)
        self._sessions: OrderedDict[tuple[str, str], int] = OrderedDict()

    # --- 합계 읽기 ---

    def _load(self, app_id: str, now: datetime) -> _Totals:
        day, month, day_start, month_start = _bounds(now)
        t = _Totals(day=day, month=month)
        try:
            with self.factory() as s:
                cost = sa.func.coalesce(sa.func.sum(LlmCallRow.cost_krw), 0.0)
                mine = LlmCallRow.app_id == app_id
                t.krw_month = float(
                    s.scalar(sa.select(cost).where(mine, LlmCallRow.created_at >= month_start)) or 0
                )
                t.krw_day = float(
                    s.scalar(sa.select(cost).where(mine, LlmCallRow.created_at >= day_start)) or 0
                )
                tokens = sa.func.coalesce(
                    sa.func.sum(LlmCallRow.input_tokens + LlmCallRow.output_tokens), 0
                )
                pickle_today = sa.and_(  # 옆에서 기록(mode=side)은 마루의 피클 키를 쓰지 않았다
                    LlmCallRow.upstream == PICKLE,
                    LlmCallRow.created_at >= day_start,
                    LlmCallRow.mode != "side",
                )
                t.pickle_day = int(s.scalar(sa.select(tokens).where(mine, pickle_today)) or 0)
                limit = app_registry.daily_tokens(s, app_id)
                t.pickle_limit = limit if limit is not None else app_registry.DEFAULT_DAILY_TOKENS
                if self._door is None or self._door[0] != day:
                    self._door = (day, int(s.scalar(sa.select(tokens).where(pickle_today)) or 0))
            t.known = True
        except Exception:  # 모름: 선택 단계만 막고, 다음 호출에 다시 읽는다
            t.known = False
        return t

    def _totals(self, app_id: str) -> _Totals:
        now = self.clock()
        day, month, _, _ = _bounds(now)
        t = self._apps.get(app_id)
        if t is None or not t.known or t.day != day or t.month != month:
            t = self._load(app_id, now)
            self._apps[app_id] = t
        if self._door is not None and self._door[0] != day:
            self._door = (day, 0)
        return t

    # --- 막기 ---

    def check(
        self,
        app_id: str,
        b: DoorBudget,
        target: Target,
        *,
        step: str | None,
        session: str | None,
        estimate_tokens: int,
        estimate_krw: float | None,
    ) -> None:
        with self._lock:
            t = self._totals(app_id)
            optional = step is not None and step in b.optional_steps
            if b.max_calls_per_session and session is not None:
                used = self._sessions.get((app_id, session), 0)
                if used >= b.max_calls_per_session:
                    raise Blocked(
                        "session_calls", f"이 실행(세션)은 호출 {b.max_calls_per_session}번까지다"
                    )
            if optional and not t.known:
                raise Blocked(
                    "optional_step", "쓴 금액을 지금 알 수 없어 선택 단계는 보내지 않는다"
                )
            if target.upstream == PICKLE and t.known:
                if t.pickle_day + estimate_tokens > t.pickle_limit:
                    raise Blocked(
                        "app_daily_tokens", f"앱의 하루 무료 토큰 {t.pickle_limit:,}을 넘는다"
                    )
                door = self._door[1] if self._door is not None else 0
                if door + estimate_tokens > self.door_daily_tokens:
                    raise Blocked("door_daily_tokens", "플랫폼 무료 모델의 오늘 토큰을 다 썼다")
            if not t.known:
                return
            est = estimate_krw or 0.0
            for name, limit, spent in (
                ("daily_krw", b.daily_krw, t.krw_day),
                ("monthly_krw", b.monthly_krw, t.krw_month),
            ):
                if limit is None:
                    continue
                if optional and spent + est > limit * OPTIONAL_SHARE:
                    raise Blocked(
                        "optional_step",
                        f"예산의 {int(OPTIONAL_SHARE * 100)}%를 넘어 선택 단계는 보내지 않는다",
                    )
                if spent + est > limit:
                    raise Blocked(name, f"예산 {limit:,.0f}원 중 {spent:,.0f}원을 썼다")

    def add(
        self, app_id: str, target: Target, *, tokens: int, krw: float | None, session: str | None
    ) -> None:
        with self._lock:
            t = self._totals(app_id)
            if krw:
                t.krw_day += krw
                t.krw_month += krw
            if target.upstream == PICKLE:
                t.pickle_day += tokens
                day = _bounds(self.clock())[0]
                self._door = (
                    day,
                    (self._door[1] if self._door and self._door[0] == day else 0) + tokens,
                )
            if session is not None:
                key = (app_id, session)
                self._sessions[key] = self._sessions.get(key, 0) + 1
                self._sessions.move_to_end(key)
                while len(self._sessions) > MAX_SESSIONS:
                    self._sessions.popitem(last=False)
