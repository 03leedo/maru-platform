"""LLM 문 0단계 (나) Task 1: 기록 읽기와 진단 (설계 10장)."""

from datetime import UTC, datetime, timedelta

from noticedelta.db.models import LlmCallRow
from noticedelta.door import diagnose, insight

NOW = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)
_n = 0


def row(
    session="s1",
    step="초안",
    outcome="ok",
    *,
    at=None,
    cost=10.0,
    elapsed=500,
    fp="aaaaaaaaaaaa",
    mode="gateway",
):
    global _n
    _n += 1
    return LlmCallRow(id=f"c{_n:025d}", app_id="a", app_version=1, session=session, step=step, outcome=outcome,
                      created_at=at or NOW - timedelta(minutes=10), cost_krw=cost, elapsed_ms=elapsed,
                      input_tokens=100, output_tokens=20, prompt_fingerprint=fp, mode=mode)  # fmt: skip


def many_runs(n, *, failed=0, at=None, fail_outcome="timeout", step="초안"):
    rows = []
    for i in range(n):
        bad = i < failed
        rows.append(row(f"r{i}-{id(rows)}", step, fail_outcome if bad else "ok", at=at))
    return rows


def test_runs_group_by_session_and_compress_repeats():
    rows = [row("s1", "초안"), row("s1", "초안"), row("s1", "검토", "timeout")]
    (r,) = insight.runs(rows)
    assert (
        r.pattern == "초안×2→검토(timeout)"
        and r.failed
        and r.calls == 3
        and r.last_outcome == "timeout"
    )
    assert r.cost_krw == 30.0 and r.tokens == 360


def test_call_without_session_is_its_own_run():
    rows = [row(None), row(None)]
    assert len(insight.runs(rows)) == 2


def test_client_closed_is_not_failure():
    (r,) = insight.runs([row("s", outcome="client_closed")])
    assert not r.failed


def test_summary_empty_rows():
    s = insight.summary([], NOW, daily_krw=None)
    assert (
        s["today"]["calls"] == 0
        and s["today"]["failure_rate"] is None
        and s["today"]["p95_ms"] is None
    )
    assert s["budget_ratio"] is None and s["fingerprint_warnings"] == []


def test_summary_budget_ratio_and_fingerprint_warning():
    rows = [row(f"s{i}", "검색", cost=50.0, fp=f"{i:012d}") for i in range(30)]
    s = insight.summary(rows, NOW, daily_krw=3000)
    assert (
        s["today"]["calls"] == 30 and s["today"]["cost_krw"] == 1500.0 and s["budget_ratio"] == 0.5
    )
    assert s["fingerprint_warnings"] == ["검색"]
    assert s["modes"] == {"gateway": 30, "side": 0}


def test_summary_unknown_cost_stays_none():
    s = insight.summary([row(cost=None)], NOW, daily_krw=1000)
    assert s["today"]["cost_krw"] is None and s["budget_ratio"] is None


def test_flows_rank_by_count():
    rows = [row("a", "초안"), row("b", "초안"), row("c", "초안"), row("c", "검토", "timeout")]
    flows = insight.flows(insight.runs(rows))
    assert (
        flows[0]["pattern"] == "초안" and flows[0]["runs"] == 2 and flows[0]["failure_rate"] == 0.0
    )
    assert flows[1]["pattern"] == "초안→검토(timeout)" and flows[1]["failure_rate"] == 1.0


def test_diagnose_needs_samples():
    d = diagnose.diagnose(many_runs(19), [], timeout_ms=120_000)
    assert not d["judged"] and "20" in d["reason"] and d["findings"] == []


def test_failure_rate_levels():
    d = diagnose.diagnose(many_runs(20, failed=10), [], timeout_ms=120_000)
    kinds = {f.kind: f for f in d["findings"]}
    assert d["judged"] and kinds["failure_rate"].severity == "critical"
    before = many_runs(50, failed=5)  # 0.10
    now = many_runs(50, failed=8)  # 0.16, 상승 0.06
    f = {x.kind: x for x in diagnose.diagnose(now, before, timeout_ms=120_000)["findings"]}[
        "failure_rate"
    ]
    assert f.severity == "warning" and f.previous == 0.1


def test_new_failure_flow_and_reason_surge():
    before = many_runs(30, failed=2)  # 초안(timeout) 2건
    now = many_runs(30, failed=6) + [row("x1", "초안"), row("x1", "검토", "invalid_json")]
    kinds = {f.kind for f in diagnose.diagnose(now, before, timeout_ms=120_000)["findings"]}
    assert "new_failure_flow" in kinds and "reason_surge" in kinds


def test_step_blocked_and_latency():
    now = many_runs(20) + [
        row(f"q{i}", "검색", "rejected" if i < 4 else "ok", elapsed=100_000) for i in range(10)
    ]
    found = {f.kind: f for f in diagnose.diagnose(now, [], timeout_ms=120_000)["findings"]}
    assert found["step_blocked"].severity == "critical" and found["step_blocked"].step == "검색"
    assert found["latency"].severity == "warning"


def test_findings_capped_and_critical_first():
    now = many_runs(20, failed=12) + [
        row(f"q{i}", f"단계{i}", "rejected") for i in range(10) for _ in range(10)
    ]
    fs = diagnose.diagnose(now, [], timeout_ms=120_000)["findings"]
    assert len(fs) <= 8 and fs[0].severity == "critical"
