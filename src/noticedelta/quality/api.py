"""품질 시험 API(설계 1단계 8·9장): 콘솔(질문 모음·시험)과 앱 키(CI)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from noticedelta import app_registry
from noticedelta.db.models import EvalCaseRow, EvalResultRow, EvalRunRow, EvalSuiteRow, LlmCallRow
from noticedelta.door.apps import Gate, pending
from noticedelta.door.budget import _bounds
from noticedelta.door.proxy import OWN, Door, Fail, oai_error
from noticedelta.door.spec import DEFAULT_ALIAS
from noticedelta.quality import EVAL_MODE, runner, suites
from noticedelta.web.console_api import iso, json_body
from noticedelta.web.dashboard_api import PREFIX, Guard, error

RECENT = 20
OWNER_ONLY = "질문 모음과 시험은 앱 주인만 바꾼다"
NO_NAV: dict = {}
MAX_UPLOAD = 2_000_000


def _ok(body: dict) -> JSONResponse:
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


def suite_json(s: Session, r: EvalSuiteRow) -> dict:
    return {"id": r.id, "name": r.name, "kind": r.kind, "judge": r.judge, "created_at": iso(r.created_at),
            "dev": suites.count(s, r.id, "dev"), "holdout": suites.count(s, r.id, "holdout"),
            "holdout_used_at": iso(r.holdout_used_at) if r.holdout_used_at else None}  # fmt: skip


def case_json(c: EvalCaseRow) -> dict:
    return {"id": c.id, "split": c.split, "input": c.input, "expect": c.expect, "source": c.source,
            "created_at": iso(c.created_at)}  # fmt: skip


def run_json(r: EvalRunRow, suite_name: str | None = None) -> dict:
    return {"id": r.id, "suite_id": r.suite_id, "suite": suite_name, "split": r.split, "targets": r.targets,
            "repeats": r.repeats, "judge": r.judge, "status": r.status, "app_version": r.app_version,
            "started_by": r.started_by, "created_at": iso(r.created_at),
            "finished_at": iso(r.finished_at) if r.finished_at else None, "error": r.error,
            "summary": r.summary, "override": r.override, "gate": (r.summary or {}).get("gate")}  # fmt: skip


def result_json(x: EvalResultRow) -> dict:
    return {"id": x.id, "case_id": x.case_id, "target": x.target, "attempt": x.attempt, "call_id": x.call_id,
            "outcome": x.outcome, "passed": x.passed, "checks": x.checks, "verify_rate": x.verify_rate,
            "judge": x.judge, "judge_agree": x.judge_agree, "elapsed_ms": x.elapsed_ms,
            "cost_krw": x.cost_krw, "output": x.output}  # fmt: skip


def run_detail(s: Session, run: EvalRunRow) -> dict:
    suite = s.get(EvalSuiteRow, run.suite_id)
    cases = {c.id: c for c in suites.cases_of(s, run.suite_id, run.split)}
    results = list(s.scalars(sa.select(EvalResultRow).where(EvalResultRow.run_id == run.id)
                             .order_by(EvalResultRow.case_id, EvalResultRow.target, EvalResultRow.attempt)))  # fmt: skip
    done = len(results)
    total = len(cases) * len(run.targets) * run.repeats
    gate = runner.gate_of(s, run)  # 판이 아직 기다리면(통과했으면 켜졌다)
    return {**run_json(run, suite.name if suite else None), "progress": {"done": done, "total": total},
            "can_override": gate is not None and not gate["passed"],
            "cases": [case_json(c) for c in cases.values()], "results": [result_json(x) for x in results]}  # fmt: skip


def overview(s: Session, app_id: str, now: datetime, limit: int = 10) -> dict:
    """앱 화면에 싣는 질문 모음, 최근 시험, 기다리는 판, 오늘(한국 날짜) 시험 호출 금액(예산에 들어간다)."""
    day_start = _bounds(now)[2]
    today_krw = float(s.scalar(sa.select(sa.func.coalesce(sa.func.sum(LlmCallRow.cost_krw), 0.0)).where(
        LlmCallRow.app_id == app_id, LlmCallRow.mode == EVAL_MODE, LlmCallRow.created_at >= day_start)) or 0)  # fmt: skip
    rows = s.scalars(
        sa.select(EvalSuiteRow).where(EvalSuiteRow.app_id == app_id).order_by(EvalSuiteRow.name)
    )
    listed = [suite_json(s, r) for r in rows]
    names = {x["id"]: x["name"] for x in listed}
    runs = s.scalars(sa.select(EvalRunRow).where(EvalRunRow.app_id == app_id)
                     .order_by(EvalRunRow.created_at.desc(), EvalRunRow.id.desc()).limit(limit))  # fmt: skip
    waiting = pending(s, app_id)
    raw = waiting.body.get("gate") if waiting is not None else None
    gate = Gate.model_validate(raw).model_dump() if raw else None  # 저장 본문은 기본값을 뺀다
    return {"suites": listed, "evals": [run_json(r, names.get(r.suite_id)) for r in runs],
            "pending": {"version": waiting.version, "gate": gate} if waiting is not None else None,
            "today_krw": round(today_krw, 4)}  # fmt: skip


def attach(app: FastAPI, factory: Callable[[], Session], guard: Guard, door: Door, *,
           clock: Callable[[], datetime], nav: Callable[[Session, str], dict] | None = None) -> None:  # fmt: skip
    with factory() as s:
        runner.recover(s, at=clock())  # 서버가 다시 떴다: 돌던 시험은 멈춘 것이다
        s.commit()

    def kick() -> None:
        if door.cfg.eval_autorun:
            runner.kick(door, factory, clock)

    base = PREFIX + "console/apps/{app_id}/llm"

    def member(request: Request, app_id: str, *, write: bool) -> tuple[Response | None, str | None]:
        status, person = guard.check(request, app_id, write=write)
        if status != 200:
            return error(status), person
        if write:
            with factory() as s:
                if app_registry.OWNER not in app_registry.roles_of(s, app_id, person):
                    return error(403, OWNER_ONLY), person
        return None, person

    def mine(s: Session, model, row_id: str, app_id: str):
        row = s.get(model, row_id)
        return row if row is not None and getattr(row, "app_id", app_id) == app_id else None

    # --- 질문 모음 ---

    @app.get(base + "/suites")
    def list_suites(request: Request, app_id: str):
        fail, _ = member(request, app_id, write=False)
        if fail:
            return fail
        with factory() as s:
            rows = s.scalars(
                sa.select(EvalSuiteRow)
                .where(EvalSuiteRow.app_id == app_id)
                .order_by(EvalSuiteRow.name)
            )
            return _ok({"suites": [suite_json(s, r) for r in rows]})

    @app.post(base + "/suites")
    async def make_suite(request: Request, app_id: str):
        fail, person = member(request, app_id, write=True)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with factory() as s:
            try:
                row = suites.create(s, app_id, str(got.get("name") or ""), by=str(person), at=clock(),
                                    judge=bool(got.get("judge")))  # fmt: skip
            except suites.BadUpload as e:
                return error(400, str(e))
            s.commit()
            return _ok(suite_json(s, row))

    @app.post(base + "/suites/injection")
    def add_injection(request: Request, app_id: str):
        fail, person = member(request, app_id, write=True)
        if fail:
            return fail
        with factory() as s:
            try:
                row = suites.add_injection(s, app_id, by=str(person), at=clock())
            except suites.BadUpload as e:
                return error(409, str(e))
            s.commit()
            return _ok(suite_json(s, row))

    @app.get(base + "/suites/{suite_id}")
    def show_suite(request: Request, app_id: str, suite_id: str):
        fail, _ = member(request, app_id, write=True)  # 사례 입력은 개발자 자료라 주인만 본다
        if fail:
            return fail
        with factory() as s:
            row = mine(s, EvalSuiteRow, suite_id, app_id)
            if row is None:
                return error(404, "없는 질문 모음이다")
            return _ok(
                {
                    **suite_json(s, row),
                    "cases": [case_json(c) for c in suites.cases_of(s, suite_id)],
                }
            )

    @app.post(base + "/suites/{suite_id}/upload")
    async def upload(request: Request, app_id: str, suite_id: str):
        fail, _ = member(request, app_id, write=True)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        text, name = got.get("text"), got.get("filename")
        if not isinstance(text, str) or not isinstance(name, str) or len(text) > MAX_UPLOAD:
            return error(
                400,
                f'{{"filename": "cases.json|.jsonl|.csv", "text": 내용}}을 준다({MAX_UPLOAD:,}자까지)',
            )
        with factory() as s:
            row = mine(s, EvalSuiteRow, suite_id, app_id)
            if row is None:
                return error(404, "없는 질문 모음이다")
            try:
                ids = suites.add_cases(s, row, suites.parse_upload(text.encode("utf-8"), name), source="upload",
                                       at=clock())  # fmt: skip
            except suites.BadUpload as e:
                return error(400, str(e))
            s.commit()
            return _ok({"added": len(ids), **suite_json(s, row)})

    @app.post(base + "/suites/{suite_id}/from-call")
    async def from_call(request: Request, app_id: str, suite_id: str):
        fail, _ = member(request, app_id, write=True)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with factory() as s:
            row = mine(s, EvalSuiteRow, suite_id, app_id)
            if row is None:
                return error(404, "없는 질문 모음이다")
            try:
                case = suites.case_from_call(s, app_id, str(got.get("call_id") or ""))
                expect = suites.check_expect(got.get("expect"))
                split = got.get("split") or "dev"
                if split not in suites.SPLITS:
                    raise suites.BadUpload("split은 dev 또는 holdout이다")
                ids = suites.add_cases(s, row, [suites.CaseIn(case.input, expect, split)],
                                       source=f"record:{got['call_id']}", at=clock())  # fmt: skip
            except suites.BadUpload as e:
                return error(400, str(e))
            s.commit()
            return _ok({"id": ids[0], **suite_json(s, row)})

    @app.delete(base + "/suites/{suite_id}/cases/{case_id}")
    def drop_case(request: Request, app_id: str, suite_id: str, case_id: str):
        fail, _ = member(request, app_id, write=True)
        if fail:
            return fail
        with factory() as s:
            suite = mine(s, EvalSuiteRow, suite_id, app_id)
            case = s.get(EvalCaseRow, case_id)
            if suite is None or case is None or case.suite_id != suite_id:
                return error(404, "없는 사례다")
            s.delete(case)
            s.commit()
            return _ok(suite_json(s, suite))

    # --- 시험 ---

    def start_run(app_id: str, got: dict, by: str) -> EvalRunRow:
        with factory() as s:
            run = runner.start(s, door, app_id, str(got.get("suite_id") or ""), split=got.get("split") or "dev",
                               targets=got.get("targets"), repeats=got.get("repeats", 3),
                               judge=bool(got.get("judge")), by=by, at=clock())  # fmt: skip
            s.commit()
            s.refresh(run)
            s.expunge(run)
            return run

    @app.post(base + "/evals")
    async def start_eval(request: Request, app_id: str):
        fail, person = member(request, app_id, write=True)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        try:
            run = start_run(app_id, got, str(person))
        except runner.Refused as e:
            return error(e.status, str(e))
        kick()
        return _ok(run_json(run))

    @app.get(base + "/evals")
    def list_evals(request: Request, app_id: str):
        fail, _ = member(request, app_id, write=False)
        if fail:
            return fail
        with factory() as s:
            rows = list(s.scalars(sa.select(EvalRunRow).where(EvalRunRow.app_id == app_id)
                                  .order_by(EvalRunRow.created_at.desc(), EvalRunRow.id.desc()).limit(RECENT)))  # fmt: skip
            names = {
                r.id: r.name
                for r in s.scalars(sa.select(EvalSuiteRow).where(EvalSuiteRow.app_id == app_id))
            }
            queued = any(r.status == "queued" for r in rows)
            out = [run_json(r, names.get(r.suite_id)) for r in rows]
        if queued:
            kick()
        return _ok({"evals": out})

    @app.get(base + "/evals/{run_id}")
    def show_eval(request: Request, app_id: str, run_id: str):
        fail, person = member(request, app_id, write=False)
        if fail:
            return fail
        with factory() as s:
            run = mine(s, EvalRunRow, run_id, app_id)
            if run is None:
                return error(404, "없는 시험이다")
            out = {
                **run_detail(s, run),
                "nav": nav(s, str(person)) if nav else NO_NAV,
                "owner": app_registry.OWNER in app_registry.roles_of(s, app_id, person),
            }
            if app_registry.OWNER not in app_registry.roles_of(s, app_id, person):
                out["cases"] = [{"id": c["id"], "split": c["split"]} for c in out["cases"]]
                for x in out["results"]:
                    x["output"] = None
        return _ok(out)

    @app.post(base + "/evals/{run_id}/cancel")
    def cancel_eval(request: Request, app_id: str, run_id: str):
        fail, _ = member(request, app_id, write=True)
        if fail:
            return fail
        with factory() as s:
            run = mine(s, EvalRunRow, run_id, app_id)
            if run is None:
                return error(404, "없는 시험이다")
            if run.status in ("queued", "running"):
                run.status, run.finished_at = "cancelled", clock()
                run.summary = runner.finish_summary(s, run)
                s.commit()
            return _ok(run_json(run))

    @app.post(base + "/evals/{run_id}/override")
    async def override_gate(request: Request, app_id: str, run_id: str):
        fail, person = member(request, app_id, write=True)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        with factory() as s:
            if mine(s, EvalRunRow, run_id, app_id) is None:
                return error(404, "없는 시험이다")
            try:
                run = runner.override(
                    s, run_id, by=str(person), why=str(got.get("why") or ""), at=clock()
                )
            except runner.Refused as e:
                return error(e.status, str(e))
            s.commit()
            return _ok(run_json(run))

    @app.post(base + "/evals/{run_id}/results/{result_id}/agree")
    async def agree(request: Request, app_id: str, run_id: str, result_id: str):
        fail, _ = member(request, app_id, write=True)
        if fail:
            return fail
        got = await json_body(request)
        if isinstance(got, JSONResponse):
            return got
        value = got.get("agree")
        if value not in (True, False, None):
            return error(400, '{"agree": true | false | null}')
        with factory() as s:
            run = mine(s, EvalRunRow, run_id, app_id)
            x = s.get(EvalResultRow, result_id)
            if run is None or x is None or x.run_id != run_id or x.judge is None:
                return error(404, "심판이 본 결과가 아니다")
            x.judge_agree = value
            if run.status in ("done", "cancelled"):
                run.summary = runner.finish_summary(s, run)
            s.commit()
            return _ok(result_json(x))

    # --- CI(앱 키) ---

    async def by_key(request: Request) -> tuple[str, str]:
        ctx = await door.identify(request)
        return ctx.app.app_id, f"key:{ctx.key_id}"

    @app.post(OWN + "/evals")
    async def ci_start(request: Request):
        try:
            app_id, who = await by_key(request)
            got = await door.read_body_any(request)
            if not isinstance(got, dict) or not isinstance(got.get("suite"), str):
                raise Fail(
                    400,
                    "invalid_request",
                    '{"suite": 모음 이름, "split"?, "targets"?, "repeats"?}를 준다',
                )
            with factory() as s:
                suite_id = s.scalar(sa.select(EvalSuiteRow.id).where(EvalSuiteRow.app_id == app_id,
                                                                     EvalSuiteRow.name == got["suite"]))  # fmt: skip
            if suite_id is None:
                raise Fail(404, "not_found", "그런 이름의 질문 모음이 없다")
            body = {"targets": [{"model": DEFAULT_ALIAS}], **got, "suite_id": suite_id}
            try:
                run = start_run(app_id, body, who)
            except runner.Refused as e:
                raise Fail(e.status, "eval_refused", str(e)) from e
        except Fail as e:
            return oai_error(e.status, e.code, e.message)
        kick()
        return JSONResponse(run_json(run))

    @app.get(OWN + "/evals/{run_id}")
    async def ci_show(request: Request, run_id: str):
        try:
            app_id, _ = await by_key(request)
        except Fail as e:
            return oai_error(e.status, e.code, e.message)
        with factory() as s:
            run = mine(s, EvalRunRow, run_id, app_id)
            if run is None:
                return oai_error(404, "not_found", "이 앱의 시험이 아니다")
            names = s.get(EvalSuiteRow, run.suite_id)
            out = run_json(run, names.name if names else None)
        if run.status == "queued":
            kick()
        return JSONResponse(out)
