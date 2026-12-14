"""호출 기록 읽기 (설계 10장): 실행(세션) 묶음, 요약, 흐름. DB를 읽지 않는 순수 함수다(행 목록을 받는다)."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

KST = timedelta(hours=9)
# 실패로 세는 끝난 방식. ok와 client_closed(사용자가 끊음)는 실패가 아니다.
FAIL = frozenset(
    {
        "refusal",
        "empty",
        "length",
        "invalid_json",
        "timeout",
        "upstream_error",
        "blocked_budget",
        "blocked_mask",
        "blocked_limit",
        "rejected",
    }  # fmt: skip
)
OUTCOMES = ("ok", "client_closed", *sorted(FAIL))
UNNAMED = "unnamed"
FINGERPRINTS_PER_STEP = 20  # 하루에 이보다 많으면 동적 값이 system에 섞인 것(설계 8.3)


def utc(at: datetime) -> datetime:
    """SQLite는 시간대 없이 돌려준다. 시간대가 없으면 UTC로 본다."""
    return at.replace(tzinfo=UTC) if at.tzinfo is None else at


def step_of(r: Any) -> str:
    return r.step or UNNAMED


def failed(r: Any) -> bool:
    return r.outcome in FAIL


def total_cost(rows: list[Any]) -> float | None:
    """단가를 아는 호출만 더한다. 하나도 모르면 None(0원과 다르다)."""
    known = [r.cost_krw for r in rows if r.cost_krw is not None]
    return round(sum(known), 2) if known else None


def p95(values: list[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


@dataclass(frozen=True)
class Run:
    session: str
    started_at: datetime
    ended_at: datetime
    calls: int
    cost_krw: float | None
    tokens: int
    last_outcome: str
    failed: bool
    pattern: str
    last_step: str = UNNAMED


def pattern(rows: list[Any]) -> str:
    """단계를 차례로 잇는다. 실패한 호출은 "단계(사유)", 잇달아 같은 것은 "단계×n"."""
    tokens = [f"{step_of(r)}({r.outcome})" if failed(r) else step_of(r) for r in rows]
    out: list[str] = []
    for token in tokens:
        if out and out[-1].split("×")[0] == token:
            head, _, n = out[-1].partition("×")
            out[-1] = f"{head}×{int(n or 1) + 1}"
        else:
            out.append(token)
    return "→".join(out)


def runs(rows: list[Any]) -> list[Run]:
    """세션별로 묶는다. 세션 머리 없이 부른 호출은 그 호출 하나가 실행이다. 최근에 시작한 것 먼저."""
    groups: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        groups[r.session or r.id].append(r)
    out = []
    for session, calls in groups.items():
        calls.sort(key=lambda r: (utc(r.created_at), r.id))
        last = calls[-1]
        out.append(Run(session, utc(calls[0].created_at), utc(last.created_at), len(calls), total_cost(calls),
                       sum(r.input_tokens + r.output_tokens for r in calls), last.outcome, failed(last),
                       pattern(calls), step_of(last)))  # fmt: skip
    out.sort(key=lambda x: (x.started_at, x.session), reverse=True)
    return out


def _window(rows: list[Any]) -> dict:
    return {
        "calls": len(rows),
        "cost_krw": total_cost(rows),
        "tokens": sum(r.input_tokens + r.output_tokens for r in rows),
        "failure_rate": round(sum(failed(r) for r in rows) / len(rows), 4) if rows else None,
        "p95_ms": p95([r.elapsed_ms for r in rows]),
    }


def kst_midnight(now: datetime) -> datetime:
    local = utc(now) + KST
    return local.replace(hour=0, minute=0, second=0, microsecond=0) - KST


def summary(rows: list[Any], now: datetime, *, days: int = 7, daily_krw: float | None) -> dict:
    """오늘(한국 날짜)과 지난 days일. 실패율은 호출 단위다."""
    start = kst_midnight(now)
    today = [r for r in rows if utc(r.created_at) >= start]
    period = [r for r in rows if utc(r.created_at) >= utc(now) - timedelta(days=days)]
    t = _window(today)
    seen: dict[str, set] = defaultdict(set)
    for r in today:
        if r.prompt_fingerprint and not r.prompt_name:
            seen[step_of(r)].add(r.prompt_fingerprint)
    modes = Counter(r.mode for r in period)
    return {
        "today": t,
        "period": {**_window(period), "days": days},
        "modes": {"gateway": modes.get("gateway", 0), "side": modes.get("side", 0)},
        "budget_ratio": round(t["cost_krw"] / daily_krw, 4)
        if daily_krw and t["cost_krw"] is not None
        else None,
        "fingerprint_warnings": sorted(
            s for s, fps in seen.items() if len(fps) > FINGERPRINTS_PER_STEP
        ),
    }


def flows(items: list[Run]) -> list[dict]:
    """같은 흐름(pattern)끼리: 실행 수, 평균 금액, 실패 비율. 많은 순."""
    groups: dict[str, list[Run]] = defaultdict(list)
    for r in items:
        groups[r.pattern].append(r)
    out = []
    for p, rs in groups.items():
        costs = [r.cost_krw for r in rs if r.cost_krw is not None]
        out.append({"pattern": p, "runs": len(rs), "avg_cost_krw": round(sum(costs) / len(costs), 2) if costs else None,
                    "failure_rate": round(sum(r.failed for r in rs) / len(rs), 4), "failed": rs[0].failed})  # fmt: skip
    out.sort(key=lambda f: (-f["runs"], f["pattern"]))
    return out
