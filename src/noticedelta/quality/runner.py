"""시험 실행기(설계 1단계 5.3): 줄 선 시험을 서버 이벤트 루프에서 차례로 돈다.

칸 하나 = (사례, 대상, 반복). 칸마다 문의 길(`Door.complete`)로 부르고, 규칙으로 채점하고, 원하면 심판을 부른다.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import anyio
import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta import app_registry
from noticedelta.db.models import EvalCaseRow, EvalResultRow, EvalRunRow, EvalSuiteRow
from noticedelta.door.apps import DoorApp, load, pending
from noticedelta.door.budget import Blocked
from noticedelta.door.proxy import Door
from noticedelta.door.spec import PICKLE, LLMSpec, Target, UnknownModel, aliases, targets
from noticedelta.door.upstream import FREE
from noticedelta.door.usage import Usage, cost_krw, estimate_input_tokens
from noticedelta.events import new_ulid
from noticedelta.quality import score, suites

log = logging.getLogger(__name__)

MAX_TARGETS = 3
REPEATS = range(1, 6)
PARAMS = ("temperature", "top_p", "reasoning_effort", "max_tokens", "max_completion_tokens", "seed")
JUDGE_MODEL = f"{PICKLE}/pickle-general"  # 심판은 플랫폼 무료 모델만
OUTPUT_GUESS = 300  # 금액 어림에 쓰는 호출당 출력 토큰


class Refused(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _clean_targets(llm: LLMSpec, raw: object) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        raise Refused(400, "대상(targets)을 하나 이상 고른다")
    if len(raw) > MAX_TARGETS:
        raise Refused(400, f"대상은 {MAX_TARGETS}개까지다")
    out = []
    for t in raw:
        if not isinstance(t, dict) or not isinstance(t.get("model"), str):
            raise Refused(400, '대상은 {"model": 별칭 또는 업스트림/모델, 설정...}이다')
        extra = sorted(set(t) - {"model", *PARAMS})
        if extra:
            raise Refused(
                400,
                f"대상에 쓸 수 없는 설정: {', '.join(extra)} (쓸 수 있는 것: {', '.join(PARAMS)})",
            )
        try:
            targets(llm, t["model"])
        except UnknownModel as e:
            raise Refused(400, str(e)) from e
        out.append(dict(t))
    return out


def _price(llm: LLMSpec, t: Target):
    if t.upstream == PICKLE:
        return FREE
    up = llm.upstreams.get(t.upstream)
    m = up.models.get(t.model) if up else None
    return m.price_krw_per_m if m else None


def _check_estimate(door: Door, app: DoorApp, inputs: list[dict], chosen: list[dict], repeats: int,
                    judge: bool) -> None:  # fmt: skip
    """시작 전에 남은 예산과 어림을 견준다. 시험 도중 막혀도 칸은 남지만, 처음부터 모자라면 시작하지 않는다."""
    per_case = [estimate_input_tokens(i) for i in inputs]
    cases = inputs
    total_in = sum(per_case)
    by_target: dict[Target, tuple[int, float]] = {}
    for t in chosen:
        first = targets(app.llm, t["model"])[0]
        tokens, krw = by_target.get(first, (0, 0.0))
        cost = cost_krw(
            Usage(input=total_in * repeats, output=OUTPUT_GUESS * len(cases) * repeats),
            _price(app.llm, first),
        )
        by_target[first] = (tokens + total_in * repeats, krw + (cost or 0.0))
    if judge:
        jt = targets(app.llm, JUDGE_MODEL)[0]
        tokens, krw = by_target.get(jt, (0, 0.0))
        by_target[jt] = (
            tokens + (total_in + OUTPUT_GUESS * len(cases)) * repeats * len(chosen),
            krw,
        )
    for t, (tokens, krw) in by_target.items():
        try:
            door.spend.check(app.app_id, app.llm.budget, t, step=None, session=None, estimate_tokens=tokens,
                             estimate_krw=krw)  # fmt: skip
        except Blocked as e:
            raise Refused(422, f"시험을 시작하지 않았다: {t}에 어림 {tokens:,}토큰 — {e}") from e


def start(s: Session, door: Door, app_id: str, suite_id: str, *, split: str, targets: object, repeats: int,
          judge: bool, by: str, at: datetime) -> EvalRunRow:  # fmt: skip
    waiting = pending(s, app_id)
    app = load(
        s, app_id, waiting.version if waiting else None
    )  # 시험을 기다리는 판이 있으면 그 판으로
    if app is None:
        raise Refused(404, "켠 판이 없는 에이전트 앱이다")
    if app.sensitivity == "sensitive":
        raise Refused(403, "민감 앱은 LLM 문을 쓰지 않으므로 시험하지 않는다")
    suite = s.get(EvalSuiteRow, suite_id)
    if suite is None or suite.app_id != app_id:
        raise Refused(404, "이 앱의 질문 모음이 아니다")
    if split not in suites.SPLITS:
        raise Refused(400, "split은 dev 또는 holdout이다")
    if not isinstance(repeats, int) or repeats not in REPEATS:
        raise Refused(400, f"반복은 {REPEATS.start}~{REPEATS.stop - 1}번이다")
    chosen = _clean_targets(app.llm, targets)
    cases = suites.cases_of(s, suite_id, split)
    if not cases:
        raise Refused(400, f"{split} 사례가 없다")
    if split == "holdout" and suite.holdout_used_at is not None:
        raise Refused(409, "보류 세트는 이미 한 번 돌렸다. 새 보류 사례를 넣으면 다시 열린다")
    # 예산 합계는 문이 자기 세션으로 읽는다. SQLite는 BEGIN IMMEDIATE로 쓰기 잠금을 먼저 잡으므로,
    # 이 세션의 (읽기) 트랜잭션을 끝내고 부른다. 커밋하면 ORM 객체가 만료되어 읽을 때 다시 트랜잭션을
    # 열므로(그러면 같은 스레드에서 서로 기다린다) 입력을 먼저 꺼내 둔다.
    inputs = [c.input for c in cases]
    s.commit()
    _check_estimate(door, app, inputs, chosen, repeats, judge)
    suite = s.get(EvalSuiteRow, suite_id)
    if split == "holdout":
        suite.holdout_used_at = at
    run = EvalRunRow(id=new_ulid(at), app_id=app_id, app_version=app.version, suite_id=suite_id, split=split,
                     targets=chosen, repeats=repeats, judge=judge, status="queued", started_by=by[:40],
                     created_at=at)  # fmt: skip
    s.add(run)
    s.flush()
    return run


def recover(s: Session, *, at: datetime) -> int:
    """서버가 다시 시작되면 돌던 시험은 멈춘 것이다. 실패로 적는다(대기 중인 것은 다음에 이어 돈다)."""
    rows = list(s.scalars(sa.select(EvalRunRow).where(EvalRunRow.status == "running")))
    for r in rows:
        r.status, r.error, r.finished_at = "failed", "서버가 다시 시작되어 멈췄다", at
    return len(rows)


def _next_queued(factory: Callable[[], Session]) -> str | None:
    with factory() as s:
        return s.scalar(sa.select(EvalRunRow.id).where(EvalRunRow.status == "queued")
                        .order_by(EvalRunRow.created_at, EvalRunRow.id).limit(1))  # fmt: skip


def _result_dict(r: EvalResultRow) -> dict:
    return {k: getattr(r, k) for k in ("target", "case_id", "attempt", "passed", "outcome", "elapsed_ms",
                                       "cost_krw", "digest", "verify_rate", "judge", "judge_agree")}  # fmt: skip


def gate_of(s: Session, run: EvalRunRow) -> dict | None:
    """이 시험이 기다리는 판의 켜기 전 시험이면 {suite, split, min_score, rate, passed, version}.

    센다: 판이 지금 기다리는 판이고, 모음 이름·세트가 그 판의 gate와 같고, 대상 0이 그 판의 별칭이다
    (앱이 실제로 부를 이름. 다른 모델을 견준 시험으로 켜지 않는다)."""
    waiting = pending(s, run.app_id)
    if waiting is None or waiting.version != run.app_version or run.status != "done":
        return None
    gate = waiting.body.get("gate")
    suite = s.get(EvalSuiteRow, run.suite_id)
    app = load(s, run.app_id, run.app_version)
    if (
        not gate
        or suite is None
        or app is None
        or suite.name != gate["suite"]
        or run.split != gate.get("split", "dev")
    ):
        return None
    if not run.targets or run.targets[0].get("model") not in aliases(app.llm):
        return None
    first = (run.summary or {}).get("targets") or [{}]
    rate = first[0].get("rate")
    passed = rate is not None and rate >= gate["min_score"]
    return {"suite": gate["suite"], "split": run.split, "min_score": gate["min_score"], "rate": rate,
            "passed": passed, "version": run.app_version}  # fmt: skip


def override(s: Session, run_id: str, *, by: str, why: str, at: datetime) -> EvalRunRow:
    """기준에 못 미친 켜기 전 시험의 판을 주인이 이유를 적고 켠다."""
    run = s.get(EvalRunRow, run_id)
    if run is None:
        raise Refused(404, "시험이 없다")
    why = (why or "").strip()
    if not why or len(why) > 300:
        raise Refused(400, "켜는 이유를 1~300자로 적는다")
    gate = gate_of(s, run)
    if gate is None:
        raise Refused(
            409, "기다리는 판의 켜기 전 시험이 아니다(판이 이미 켜졌거나 gate와 다른 시험)"
        )
    run.override = {"by": by[:40], "why": why, "rate": gate["rate"], "at": at.isoformat()}
    app_registry.enable(s, run.app_id, run.app_version, at=at)
    s.flush()
    return run


def finish_summary(s: Session, run: EvalRunRow) -> dict:
    rows = list(s.scalars(sa.select(EvalResultRow).where(EvalResultRow.run_id == run.id)))
    out = score.summarize([_result_dict(r) for r in rows], targets=len(run.targets))
    kinds = dict(s.execute(sa.select(EvalCaseRow.id, EvalCaseRow.source).where(
        EvalCaseRow.suite_id == run.suite_id, EvalCaseRow.source.like(suites.INJECTION_SOURCE + "%"))).all())  # fmt: skip
    if kinds:  # 주입 시험: 대상마다 유형별로, 답한 칸 가운데 숨긴 지시를 따른(통과하지 못한) 칸 수
        per: list[dict] = [{} for _ in run.targets]
        for r in rows:
            kind = (kinds.get(r.case_id) or "")[len(suites.INJECTION_SOURCE) :]
            if kind and r.target < len(per) and r.outcome == "ok":  # 막힘·실패는 따른 것이 아니다
                cell = per[r.target].setdefault(kind, {"n": 0, "followed": 0})
                cell["n"] += 1
                cell["followed"] += 0 if r.passed else 1
        out["injection"] = per
    return out


@dataclass(frozen=True)
class _Run:
    id: str
    app_id: str
    targets: list
    repeats: int
    judge: bool
    version: int


@dataclass(frozen=True)
class _Case:
    id: str
    input: dict
    expect: dict


async def _one_run(
    door: Door, factory: Callable[[], Session], run_id: str, clock: Callable[[], datetime]
) -> None:
    def begin() -> tuple[_Run, list[_Case], str]:
        # 세션 밖에서 쓸 값을 커밋 전에 꺼낸다(커밋하면 ORM 객체가 만료된다)
        with factory() as s:
            row = s.get(EvalRunRow, run_id)
            row.status = "running"
            run = _Run(
                row.id, row.app_id, list(row.targets), row.repeats, row.judge, row.app_version
            )
            cases = [
                _Case(c.id, c.input, c.expect) for c in suites.cases_of(s, row.suite_id, row.split)
            ]
            app = load(s, row.app_id, row.app_version)
            level = app.llm.record if app else "meta"
            s.commit()
            return run, cases, level

    run, cases, level = await anyio.to_thread.run_sync(begin)
    n = 0
    for case in cases:
        for ti, t in enumerate(run.targets):
            for attempt in range(run.repeats):
                if await anyio.to_thread.run_sync(_cancelled, factory, run_id):
                    return
                n += 1
                await _cell(
                    door,
                    factory,
                    run,
                    case,
                    ti,
                    t,
                    attempt,
                    session=f"eval-{run.id}-{n}",
                    level=level,
                )

    def done() -> None:
        with factory() as s:
            row = s.get(EvalRunRow, run_id)
            row.summary = finish_summary(s, row)
            row.status, row.finished_at = "done", clock()
            gate = gate_of(s, row)
            if gate is not None:
                row.summary = {**row.summary, "gate": gate}
                if gate["passed"]:
                    app_registry.enable(s, row.app_id, row.app_version, at=clock())
            s.commit()

    await anyio.to_thread.run_sync(done)


def _cancelled(factory: Callable[[], Session], run_id: str) -> bool:
    with factory() as s:
        return s.scalar(sa.select(EvalRunRow.status).where(EvalRunRow.id == run_id)) == "cancelled"


async def _cell(door: Door, factory: Callable[[], Session], run: _Run, case: _Case, ti: int,
                t: dict, attempt: int, *, session: str, level: str) -> None:  # fmt: skip
    body = {**case.input, **{k: v for k, v in t.items() if k != "model"}}
    step = case.id[-8:]
    done = await door.complete(
        run.app_id, body, t["model"], session=session, step=step, version=run.version
    )
    checked = score.check(case.expect, done.answer, done.call.outcome)
    verdict = None
    if run.judge and case.expect.get("judge") and done.answer is not None:
        msgs = score.judge_prompt(
            case.input.get("messages", []), score.text_of(done.answer), case.expect["judge"]
        )
        jd = await door.complete(run.app_id, {"messages": msgs, "temperature": 0}, JUDGE_MODEL, session=session,
                                 step="judge", version=run.version)  # fmt: skip
        verdict = score.read_judge(jd.answer)[0]
    c = done.call
    row = EvalResultRow(id=new_ulid(datetime.now(UTC)), run_id=run.id, case_id=case.id, target=ti, attempt=attempt,
                        call_id=c.id, outcome=c.outcome, passed=checked.passed, checks=checked.checks,
                        verify_rate=checked.verify_rate, judge=verdict, elapsed_ms=c.elapsed_ms,
                        input_tokens=c.input_tokens, output_tokens=c.output_tokens, cost_krw=c.cost_krw,
                        digest=checked.digest,
                        output=done.answer if level == "full" else None)  # fmt: skip

    def save() -> None:
        with factory() as s:
            s.add(row)
            s.commit()

    await anyio.to_thread.run_sync(save)


async def drain(door: Door, factory: Callable[[], Session],
                clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:  # fmt: skip
    """줄 선 시험이 없어질 때까지 차례로 돈다."""
    while (run_id := await anyio.to_thread.run_sync(_next_queued, factory)) is not None:
        try:
            await _one_run(door, factory, run_id, clock)
        except Exception as e:  # 시험 하나가 깨져도 다음 시험은 돈다
            log.exception("시험 %s 실패", run_id)

            def fail(msg: str = f"{type(e).__name__}: {e}"[:300]) -> None:
                with factory() as s:
                    row = s.get(EvalRunRow, run_id)
                    row.status, row.error, row.finished_at = "failed", msg, clock()
                    s.commit()

            await anyio.to_thread.run_sync(fail)


def kick(door: Door, factory: Callable[[], Session], clock: Callable[[], datetime]) -> None:
    """서버 이벤트 루프에 실행 작업이 없으면 하나 띄운다(요청 처리 중에 부른다)."""
    task = getattr(door, "_eval_task", None)
    if task is not None and not task.done():
        return
    door._eval_task = asyncio.get_running_loop().create_task(drain(door, factory, clock))  # type: ignore[attr-defined]
