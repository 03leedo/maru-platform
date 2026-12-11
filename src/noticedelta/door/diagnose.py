"""자동 진단 (설계 10장). 이번 기간을 앞 같은 길이와 비교한 규칙 결과다. AI를 부르지 않는다.

기준값은 전남대 4팀(느링고)의 초기값이다. 기록이 쌓이면 다시 맞춘다.
- 표본: 실행 20건·호출 10번 미만이면 판단하지 않는다. 앞 기간 실행이 20건 미만이면 비교(상승·새 흐름·급증·1.5배)는 하지 않는다.
- 실패율(실행 단위, 마지막 호출이 실패면 실패한 실행): 경고 0.30·심각 0.50, 앞 기간보다 0.05·0.15 오르면 경고·심각.
- 새 실패 흐름: 앞 기간에 없던, 실패로 끝난 흐름.
- 단계 막힘(호출 단위, 호출 10번 이상인 단계): 실패 비율 0.20 경고·0.40 심각.
- 사유 급증: 같은 (단계, 사유)로 끝난 실행이 5건 이상이고, 실행 수로 나눈 비율이 앞 기간의 2배 이상. 단계 막힘이 짚은 단계·사유는 겹쳐 내지 않는다.
- 지연(호출 p95): 시간 한도 이상 심각, 0.8 이상 경고, 앞 기간 p95의 1.5배 이상이고 한도의 0.5 이상이면 경고.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from noticedelta.door.insight import Run, failed, p95, runs, step_of

MIN_RUNS = 20
MIN_CALLS = 10
MAX_FINDINGS = 8
FAILURE_RATE = (0.30, 0.50)
FAILURE_RISE = (0.05, 0.15)
STEP_BLOCKED = (0.20, 0.40)
REASON_MIN_RUNS = 5
REASON_SURGE = 2.0
LATENCY_WARN = 0.8
LATENCY_RISE = 1.5
ORDER = ("failure_rate", "step_blocked", "latency", "new_failure_flow", "reason_surge")


@dataclass(frozen=True)
class Finding:
    kind: str
    severity: str  # critical / warning
    step: str | None = None
    outcome: str | None = None
    value: float | None = None
    previous: float | None = None
    threshold: float | None = None
    samples: list[str] = field(default_factory=list)
    text: str = ""


def _rate(items: list[Run]) -> float:
    return round(sum(r.failed for r in items) / len(items), 4) if items else 0.0


def _level(value: float, warn: float, crit: float) -> str | None:
    return "critical" if value >= crit else "warning" if value >= warn else None


def _failure_rate(now: list[Run], before: list[Run] | None) -> list[Finding]:
    rate = _rate(now)
    prev = _rate(before) if before is not None else None
    rise = rate - prev if prev is not None else 0.0
    sev = "critical" if rate >= FAILURE_RATE[1] or rise >= FAILURE_RISE[1] else (
        "warning" if rate >= FAILURE_RATE[0] or rise >= FAILURE_RISE[0] else None)  # fmt: skip
    if sev is None:
        return []
    samples = [r.session for r in now if r.failed][:3]
    tail = f" (앞 기간 {prev:.0%})" if prev is not None else ""
    return [Finding("failure_rate", sev, value=rate, previous=prev, threshold=FAILURE_RATE[0], samples=samples,
                    text=f"실행의 {rate:.0%}가 실패로 끝났습니다{tail}.")]  # fmt: skip


def _new_failure_flows(now: list[Run], before: list[Run]) -> list[Finding]:
    old = {r.pattern for r in before}
    fresh = Counter(r.pattern for r in now if r.failed and r.pattern not in old)
    out = []
    for p, n in fresh.most_common(3):
        samples = [r.session for r in now if r.pattern == p][:3]
        out.append(Finding("new_failure_flow", "warning", value=float(n), samples=samples,
                           text=f"앞 기간에 없던 실패 흐름: {p} ({n}건)"))  # fmt: skip
    return out


def _step_blocked(rows: list[Any]) -> list[Finding]:
    calls, bad = Counter(), Counter()
    worst: dict[str, Counter] = {}
    for r in rows:
        s = step_of(r)
        calls[s] += 1
        if failed(r):
            bad[s] += 1
            worst.setdefault(s, Counter())[r.outcome] += 1
    out = []
    for s, n in calls.items():
        if n < MIN_CALLS:
            continue
        rate = round(bad[s] / n, 4)
        sev = _level(rate, *STEP_BLOCKED)
        if sev:
            reason = worst[s].most_common(1)[0][0]
            out.append(Finding("step_blocked", sev, step=s, outcome=reason, value=rate, threshold=STEP_BLOCKED[0],
                               text=f"'{s}' 단계 호출의 {rate:.0%}가 실패합니다(주로 {reason})."))  # fmt: skip
    return out


def _reason_surges(now: list[Run], before: list[Run], covered: set) -> list[Finding]:
    cur = Counter((r.last_step, r.last_outcome) for r in now if r.failed)
    prev = Counter((r.last_step, r.last_outcome) for r in before if r.failed)
    out = []
    for (s, reason), n in cur.items():
        if n < REASON_MIN_RUNS or (s, reason) in covered:
            continue
        rate, earlier = n / len(now), prev.get((s, reason), 0)
        if earlier and rate < (earlier / len(before)) * REASON_SURGE:
            continue
        out.append(Finding("reason_surge", "warning", step=s, outcome=reason, value=float(n),
                           previous=float(earlier), threshold=REASON_SURGE,
                           text=f"'{s}' 단계가 {reason}로 끝난 실행이 {n}건입니다(앞 기간 {earlier}건)."))  # fmt: skip
    return out


def _latency(rows_now: list[Any], rows_before: list[Any] | None, timeout_ms: int) -> list[Finding]:
    cur = p95([r.elapsed_ms for r in rows_now])
    prev = p95([r.elapsed_ms for r in rows_before]) if rows_before else None
    if cur is None or timeout_ms <= 0:
        return []
    sev = "critical" if cur >= timeout_ms else (
        "warning" if cur >= timeout_ms * LATENCY_WARN or (prev and cur >= prev * LATENCY_RISE and cur >= timeout_ms * 0.5)
        else None)  # fmt: skip
    if sev is None:
        return []
    return [Finding("latency", sev, value=float(cur), previous=float(prev) if prev else None, threshold=timeout_ms * LATENCY_WARN,
                    text=f"호출 p95가 {cur / 1000:.1f}초로 시간 한도 {timeout_ms / 1000:.0f}초에 가깝습니다.")]  # fmt: skip


def diagnose(now_rows: list[Any], before_rows: list[Any], *, timeout_ms: int) -> dict:
    now, before = runs(now_rows), runs(before_rows)
    if len(now) < MIN_RUNS or len(now_rows) < MIN_CALLS:
        return {"judged": False, "findings": [],
                "reason": f"실행 {MIN_RUNS}건·호출 {MIN_CALLS}번이 안 돼 판단하지 않습니다(실행 {len(now)}건, 호출 {len(now_rows)}번)."}  # fmt: skip
    comparable = len(before) >= MIN_RUNS
    found = _failure_rate(now, before if comparable else None)
    blocked = _step_blocked(now_rows)
    found += blocked
    found += _latency(now_rows, before_rows if comparable else None, timeout_ms)
    if comparable:
        found += _new_failure_flows(now, before)
        found += _reason_surges(now, before, {(f.step, f.outcome) for f in blocked})
    found.sort(key=lambda f: (f.severity != "critical", ORDER.index(f.kind), -(f.value or 0)))
    return {"judged": True, "reason": None, "findings": found[:MAX_FINDINGS]}
