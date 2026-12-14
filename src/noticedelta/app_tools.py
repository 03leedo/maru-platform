"""앱을 만드는 조종 도구 (app-spec 3장, platform-services 5.7): 에이전트가 앱을 만들고 사람이 확인한다.

- app_schema: 앱 정의의 JSON 스키마(공짜).
- check_app(definition): 검증만 한다. 고칠 방법이 적힌 문제 목록(공짜, 아무것도 남기지 않음).
- save_app(definition): 초안 판을 등록부에 넣는다. 켜지 않는다. 플랫폼 안의 되돌릴 수 있는 효과(internal)라
  바로 반영하고 되돌릴 수 있다. 새 앱이면 부른 사람이 소유자가 된다. 있는 앱은 소유자만 판을 더한다.
- preview_app(app_id, version): 기록된 정정을 초안으로 다시 흘려 켠 판과 알림을 비교한다(녹화본만, 비용 0).
- app_status(app_id): 앱의 상태 보고(app-spec 11장). 운영자의 앱은 누구나, 다른 앱은 소유자만.
- set_app_budget(app_id, daily_tokens): 앱의 하루 LLM 한도. 예산 올리기는 사람의 확인이 필요한 순간이라
  늘 소유자의 확인을 받는다(C, confirm).
- enable_app(app_id, version): 판을 켠다. 구독자 모두의 알림이 바뀌는 일이라 밖으로 나가는 효과(C)로
  두고 늘 소유자의 확인을 받는다(confirm). 승인함에 붙잡혔다가 보류 시간 뒤에 켜진다.

부른 사람(actor)은 게이트웨이가 넣는다. 사람이 정해지지 않은 세션은 앱을 저장하거나 켤 수 없다.
운영자가 저장소에서 넣은 앱(지원사업 앱)은 소유자 행이 없어 에이전트가 고칠 수 없다.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Collection
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlencode

import sqlalchemy as sa
from pydantic import Field
from sqlalchemy.orm import Session

from noticedelta import app_registry, user_sources
from noticedelta.appspec import AppDefinition, check_app
from noticedelta.db.models import (
    AgentSessionRow,
    AppDefinitionRow,
    AppMemberRow,
    OutboxAlert,
    ToolActionRow,
)
from noticedelta.grants import APP
from noticedelta.sources import CATALOG
from noticedelta.tooling import Tool

Preview = Callable[[AppDefinition, AppDefinition | None], dict]
# 운영자가 저장소에서 넣는 앱의 id. DB에 아직 없어도 아무도 이 id로 앱을 만들 수 없다
RESERVED = frozenset({APP.id})
ACTION_MEANING = {  # get_action이 상태와 함께 주는 뜻(에이전트가 다음에 할 일을 고르게, tool_gateway의 상태)
    "held": "사람의 결정을 기다린다(승인함). decide_by까지 결정이 없으면 expired가 된다. 기다리거나 사람에게 알린다",
    "approved": "승인됐다. 보류 시간(commit_after)이 지나면 실행된다. 그 전에는 사람이 취소할 수 있다",
    "committing": "실행하는 중이다. 잠시 뒤 다시 본다",
    "committed": "실행됐다",
    "discarded": "사람이 거절했거나 보류 중에 취소했거나 세션이 닫혔다. 같은 요청을 그대로 다시 내지 않는다",
    "expired": "decide_by까지 사람이 결정하지 않아 기한이 지났다. 필요하면 다시 요청한다",
    "blocked": "고친 내용이 정책에 막혔다. reason을 보고 요청을 고쳐 다시 낸다",
    "failed": "실행하다 실패했다. reason을 보고 send_feedback으로 알리거나 다시 요청한다",
    "undone": "실행한 것을 사람이 되돌렸다",
}


FRONT_URL_ENV = "NOTICEDELTA_FRONT_URL"  # 떼어 낸 프론트(Vercel) 주소


def _iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="minutes") if value else None


def _now() -> datetime:
    return datetime.now(UTC)


def _problems(
    definition: dict, extra: dict | None = None
) -> tuple[AppDefinition | None, list[dict]]:
    """extra: 그 사람이 등록한 출처(사용자 출처는 소유자의 앱만 쓴다)."""
    sheets = {**CATALOG, **(extra or {})}
    app, problems = check_app(
        definition,
        sources={sid: s.readable_keys() for sid, s in sheets.items()},
        meta={sid: set(s.meta) for sid, s in sheets.items()},
    )
    return app, [{"where": p.path, "what": p.message, "fix": p.fix} for p in problems]


def _agent_problems(definition: dict) -> tuple[Any, list[dict]]:
    """에이전트 앱(kind: agent, LLM 문을 쓰는 앱)의 검사. 문제 모양은 _problems와 같다."""
    from noticedelta.door.apps import check_agent

    agent, problems = check_agent(definition)
    out = []
    for p in problems:
        where, _, rest = p.partition(": ")
        what, _, fix = rest.rpartition(" (") if rest.endswith(")") else (rest, "", "")
        out.append({"where": where, "what": what or rest, "fix": fix.rstrip(")")})
    return agent, out


def _person(actor: str | None) -> str | None:
    return actor.removeprefix("person:") if actor and actor.startswith("person:") else None


def owner_only(db: Session, person_id: str | None, args: dict) -> str | None:
    """있는 앱은 소유자만, 새 앱은 사람이 정해진 세션이면 누구나(그 사람이 소유자가 된다)."""
    app_id = args.get("app_id") or (args.get("definition") or {}).get("id")
    if person_id is None:
        return "사람이 정해지지 않은 세션은 앱을 만들거나 고칠 수 없다(내 링크로 접속한다)"
    if not isinstance(app_id, str):
        return "앱 id가 없다"
    if app_id in RESERVED:
        return f"{app_id}는 운영자의 앱이라 소유자만 할 수 있다(에이전트는 고칠 수 없다)"
    if app_registry.exists(db, app_id) and app_registry.OWNER not in app_registry.roles_of(
        db, app_id, person_id
    ):
        return f"{app_id}의 소유자만 할 수 있다"
    return None


def public_search_warning(app: AppDefinition, on: AppDefinition | None) -> str | None:
    """공개 검색을 새로 켜거나, 허용 사이트나 출처를 바꾸면 무엇이 누구에게 열리는지 한 줄로 알린다."""
    new = app.search.public if app.search else None
    old = on.search.public if on is not None and on.search else None
    if new is None:
        return None
    sources = [u.id for u in app.sources]
    if old is not None:
        added = [s for s in sources if s not in {u.id for u in on.sources}]
        if set(old.origins) == set(new.origins):
            if not added:
                return None
            return (f"공개 검색이 켜진 앱에 출처 {len(added)}개({', '.join(added)})를 더하면 그 글도 "
                    f"{', '.join(new.origins)}에서 누구나 검색할 수 있게 됩니다.")  # fmt: skip
    return (f"공개 검색을 켜면 이 출처 {len(sources)}개({', '.join(sources)})의 글을 "
            f"{', '.join(new.origins)}에서 누구나 검색할 수 있게 됩니다. "
            "사람·구독·판정·알림은 나오지 않습니다.")  # fmt: skip


def backtest_preview(
    cassettes: Path, factory: Callable[[], Session], *, model: str = "pickle-general"
) -> Preview:
    """기록된 정정(개발 세트)을 녹화본으로 다시 흘린다. 녹화본이 없는 정정은 '녹화본 없음'으로 센다.

    게이트웨이와 같은 DB(factory)에서 읽는다(따로 열거나 마이그레이션하지 않는다).
    """

    def preview(draft: AppDefinition, on: AppDefinition | None) -> dict:
        from noticedelta.backtest import backtest, compare
        from noticedelta.eligibility.synthetic import virtual_profiles
        from noticedelta.evaluation import load_chains, load_labels
        from noticedelta.llm import FileCassetteStore, Gateway, Mode
        from noticedelta.llm.extract import TEMPLATE_V1, LLMExtractor, spec_for
        from noticedelta.programs import api_meta

        gateway = Gateway(None, FileCassetteStore(cassettes), Mode.REPLAY)
        with factory() as s:
            chains = load_chains(s, split="dev", meta=api_meta)
            labels = load_labels(s, labeler="claude")
        profiles = {f"v{i:03d}": p for i, p in enumerate(virtual_profiles(20))}

        def run(app: AppDefinition):
            ext = LLMExtractor(gateway, model=model, template=TEMPLATE_V1, spec=spec_for(app))
            return backtest(app, chains, ext, profiles, usage=lambda: gateway.usage)

        d = run(draft)
        out: dict[str, Any] = {"draft": d.app, "events": d.events, "summary": d.summary()}
        out["missing_cassettes"] = len(d.missing)
        if on is not None:
            base = run(on)
            c = compare(base, d, labels)
            out["against"] = f"{on.id}@{on.version}"
            out["against_summary"] = base.summary()  # 나란히 보기(검증 화면)
            out["against_missing"] = len(base.missing)
            out["diff"] = {
                "new": len(c.new),
                "gone": len(c.gone),
                "changed": len(c.changed),
                "broken_tests": len(c.broken),
                "fake_new": len(c.fake_new),
                "right_new": len(c.right_new),
            }
        return out

    return preview


def existing_owner(db: Session, person_id: str | None, args: dict) -> str | None:
    """있는 앱의 소유자만(켜기·미리 돌려 보기·예산). 없는 앱이면 막는다."""
    why = owner_only(db, person_id, args)
    if why is None and not app_registry.exists(db, str(args.get("app_id"))):
        return f"없는 앱: {args.get('app_id')}. save_app으로 먼저 넣는다"
    return why


def readable(db: Session, person_id: str | None, args: dict) -> str | None:
    """상태 보고: 운영자의 앱은 누구나(사람 수만 센 숫자다), 다른 앱은 소유자만."""
    if args.get("app_id") in RESERVED:
        return None
    return existing_owner(db, person_id, args)


def app_tools(
    factory: Callable[[], Session],
    *,
    preview: Preview | None = None,
    now: Callable[[], datetime] = _now,
    snapshots: Path | None = None,
    daily: int = 200_000,
    known: Callable[[], Collection[str]] | None = None,
    front_url: str | None = None,
) -> list[Tool]:
    """known: 플랫폼이 내놓는 도구 이름(앱 정의의 agent.tools를 검사한다).

    front_url: 떼어 낸 프론트 주소. 있으면 save_app이 대시보드 주소를 준다(토큰은 넣지 않는다:
    도구 결과는 대화 기록에 남는다. 프론트가 처음 열 때 내 링크를 묻는다)."""

    def app_schema() -> dict:
        """앱 정의의 JSON 스키마. 이것을 보고 정의를 쓴 뒤 check_app으로 검사한다."""
        return {"schema": AppDefinition.model_json_schema()}

    def _unknown_tools(app: AppDefinition) -> dict | None:
        """검증을 지난 정의의 agent.tools 가운데 이 플랫폼에 없는 도구(모양은 규격이 이미 봤다)."""
        if known is None or app.agent is None:
            return None
        unknown = sorted(set(app.agent.tools) - set(known()))
        if not unknown:
            return None
        return {"where": "agent.tools", "what": f"없는 도구: {unknown}",
                "fix": f"쓸 수 있는 도구: {sorted(known())}"}  # fmt: skip

    def mine(actor: str | None) -> dict:
        """그 사람이 등록한 출처(앱 정의가 쓸 수 있다)."""
        person = _person(actor)
        if person is None:
            return {}
        with factory() as s:
            return user_sources.sheets(s, owner=person)

    def check(
        definition: Annotated[
            dict,
            Field(
                description="앱 정의(app_schema 모양의 JSON 객체). owner는 비워도 된다: 저장할 때 접속한 사람으로 채운다"
            ),
        ],
        actor: str | None = None,
    ) -> dict:
        """앱 정의를 검사만 한다. 문제마다 어디가, 무엇이, 어떻게 고치는지 준다."""
        data = copy.deepcopy(definition)
        if isinstance(data, dict):  # 소유자 칸은 저장할 때 게이트웨이가 채운다
            data.setdefault("owner", "person:check")
        if app_registry.is_agent(data):
            agent, problems = _agent_problems(data)
            return {"ok": agent is not None, "problems": problems}
        app, problems = _problems(data, mine(actor))
        if app is not None and (bad := _unknown_tools(app)):
            problems.append(bad)
            app = None
        out: dict[str, Any] = {"ok": app is not None, "problems": problems}
        if app is not None:
            with factory() as s:
                warning = public_search_warning(app, app_registry.current(s, app.id))
            if warning:
                out["warnings"] = [warning]
        return out

    def validate_definition(args: dict) -> str | None:
        if not isinstance(args.get("definition"), dict):
            return "definition은 앱 정의(JSON 객체)다"
        return None

    def may_save(db: Session, person_id: str | None, args: dict) -> str | None:
        """저장 전에 소유자와 정의를 본다(문제가 있으면 넣지 않는다. 자세한 목록은 check_app이 준다).

        그 사람이 등록한 출처를 게이트웨이의 DB 세션으로 읽는다(새 세션을 열면 SQLite에서 잠긴다).
        """
        why = owner_only(db, person_id, args)
        if why is not None:
            return why
        data = {**copy.deepcopy(args["definition"]), "owner": "person:check"}
        if app_registry.is_agent(data):
            problems = _agent_problems(data)[1]
        else:
            own = user_sources.sheets(db, owner=person_id) if person_id else {}
            app, problems = _problems(data, own)
            if app is not None and (bad := _unknown_tools(app)):
                problems.append(bad)
        if problems:
            shown = "; ".join(f"{p['where']}: {p['what']}" for p in problems[:3])
            return f"정의에 문제 {len(problems)}개(check_app으로 자세히): {shown}"
        return None

    def save_app(
        definition: Annotated[
            dict,
            Field(
                description="앱 정의(app_schema 모양의 JSON 객체). owner는 비워도 된다: 저장할 때 접속한 사람으로 채운다"
            ),
        ],
        actor: str | None,
    ) -> dict:
        """초안 판을 넣는다(켜지 않는다). 새 앱이면 부른 사람이 소유자가 된다."""
        data = copy.deepcopy(definition)
        data["owner"] = actor  # 정의의 소유자 칸은 게이트웨이가 넣은 사람으로
        if app_registry.is_agent(data):
            return save_agent(data, actor)
        app, problems = _problems(data, mine(actor))
        if app is None:  # validate를 지났으면 오지 않는다. 실패는 예외로(효과를 남기지 않게)
            raise ValueError("; ".join(f"{p['where']}: {p['what']}" for p in problems[:3]))
        person = _person(actor)
        with factory() as s:
            new = not app_registry.exists(s, app.id)
            # 같은 트랜잭션에서 다시 본다: 권한을 확인한 뒤 남이 먼저 같은 id를 만들었을 수 있다
            if not new and app_registry.OWNER not in app_registry.roles_of(s, app.id, person):
                raise PermissionError(f"{app.id}의 소유자만 판을 더한다")
            created = s.get(AppDefinitionRow, (app.id, app.version)) is None
            warning = public_search_warning(app, app_registry.current(s, app.id))
            app_registry.register(s, app, at=now())  # 같은 판·다른 내용이면 VersionConflict
            if new and person is not None:
                app_registry.add_member(s, app.id, person, app_registry.OWNER, at=now())
            s.commit()
        out = {
            "ok": True,
            "app_id": app.id,
            "version": app.version,
            "content_hash": app.content_hash(),
            "next": "preview_app으로 켠 판과 비교한 뒤 enable_app으로 켠다(소유자의 확인을 받는다)",
        }
        if warning:  # 켜기 전에 소유자가 보게 저장 응답에도 싣는다
            out["warnings"] = [warning]
        if front_url and app.dashboard is not None:
            out["dashboard_url"] = (
                f"{front_url.rstrip('/')}/dashboard#{urlencode({'app': app.id, 'v': app.version})}"
            )
        if created:  # 이번에 넣은 판만 되돌린다(같은 내용을 다시 저장한 것은 되돌릴 것이 없다)
            out["undo"] = {
                "app_id": app.id,
                "version": app.version,
                "owner": person if new else None,
            }
        return out

    def save_agent(data: dict, actor: str | None) -> dict:
        """에이전트 앱은 넣자마자 LLM 문이 쓴다(켜기 단계가 없다). 그래서 되돌리기 대신 판을 올린다."""
        from noticedelta.door.apps import register_agent

        agent, problems = _agent_problems(data)
        if agent is None:
            raise ValueError("; ".join(f"{p['where']}: {p['what']}" for p in problems[:3]))
        person = _person(actor)
        with factory() as s:
            state = register_agent(
                s, agent, by=str(person), at=now()
            )  # 남의 앱 PermissionError, 판 VersionConflict
            s.commit()
        nxt = ("모델 설정이 바뀌어 켜기 전 시험을 기다린다. gate의 모음으로 시험을 돌리면 기준을 넘을 때 켜진다"
               if state == "pending" else "콘솔의 에이전트 앱 화면에서 앱 키를 만들어 base_url과 함께 쓴다")  # fmt: skip
        return {"ok": True, "app_id": agent.id, "version": agent.version, "content_hash": agent.content_hash(),
                "status": state, "next": nxt}  # fmt: skip

    def undo_save(app_id: str, version: int, owner: str | None = None) -> None:
        with factory() as s:
            if not app_registry.drop_draft(s, app_id, version):
                raise ValueError(f"{app_id} 판 {version}은 켰거나 없어 되돌릴 수 없다")
            if owner is not None and not app_registry.exists(s, app_id):
                # 이 저장이 앱을 만들었고 남은 판이 없다: 그때 생긴 소유자 행도 지운다
                row = s.get(AppMemberRow, (app_id, owner, app_registry.OWNER))
                if row is not None:
                    s.delete(row)
            s.commit()

    def preview_app(app_id: str, version: int, actor: str | None) -> dict:
        """초안 판으로 기록된 정정을 다시 흘려 켠 판과 알림을 비교한다(녹화본만, 비용 0)."""
        with factory() as s:
            row = s.get(AppDefinitionRow, (app_id, version))
            if row is None:
                return {"error": f"{app_id} 판 {version}이 없다. save_app으로 먼저 넣는다"}
            draft = AppDefinition.model_validate(row.body)
            on = app_registry.current(s, app_id)
        if preview is None:
            return {"error": "이 서버에서는 미리 돌려 보기를 쓸 수 없다"}
        out = preview(draft, on if on is not None and on.version != version else None)
        if out.get("events") == 0:
            out["note"] = ("기록된 정정이 없어 비교할 것이 없다. 이 앱이 읽는 출처에 정정이 쌓이면 다시 돌린다"
                           "(지금은 개발 세트의 정정만 다시 흘린다)")  # fmt: skip
        return out

    def validate_version(args: dict) -> str | None:
        if not isinstance(args.get("app_id"), str) or type(args.get("version")) is not int:
            return "app_id는 글자, version은 정수다"
        return None

    def validate_enable(args: dict) -> str | None:
        if args.get("on_switch", "silent") not in ("silent", "summary"):
            return "on_switch는 silent(조용히 반영) 또는 summary(사람마다 한 번 요약)다"
        return validate_version(args)

    def enable_app(
        app_id: str,
        version: int,
        actor: str | None,
        on_switch: Annotated[
            str,
            Field(
                description="이미 켠 판을 바꿀 때 구독자에게: silent(조용히 반영) 또는 summary(사람마다 한 번 요약)"
            ),
        ] = "silent",
    ) -> dict:
        """판을 켠다. 소유자의 확인을 받고 보류 시간이 지나야 켜진다. 켜면 구독자가 있는 사업을 새 판으로
        다시 계산한다(정정 알림은 내지 않는다). on_switch: silent(조용히) 또는 summary(사람마다 한 번 요약)."""
        from noticedelta.pipeline import enqueue_rebase

        with factory() as s:  # 확정 때 다시 본다(그 사이 소유자가 바뀌었을 수 있다)
            if app_registry.OWNER not in app_registry.roles_of(s, app_id, _person(actor)):
                raise PermissionError(f"{app_id}의 소유자가 아니다")
            previous = app_registry.current(s, app_id)
            app_registry.enable(s, app_id, version, at=now())
            items = 0
            if previous is not None and previous.version != version:  # 처음 켜는 것이 아니면
                items = enqueue_rebase(s, app_id, version, on_switch, now())
            s.commit()
        return {"enabled": f"{app_id}@{version}", "rebase_items": items, "on_switch": on_switch}

    def validate_status(args: dict) -> str | None:
        days = args.get("days", 7)
        if not isinstance(args.get("app_id"), str) or type(days) is not int or not 1 <= days <= 90:
            return "app_id는 글자, days는 1~90의 정수다"
        return None

    def app_status(app_id: str, days: int = 7) -> dict:
        """앱의 상태: 수집·형식 변화·파싱·붙잡힌 알림·예산을 숫자와 사람 말로."""
        from datetime import timedelta, timezone

        from noticedelta.app_status import app_status as status
        from noticedelta.app_status import describe

        with factory() as s:
            app = app_registry.current(s, app_id) or (APP if app_id == APP.id else None)
            if app is None:
                rows = _versions(s, app_id)
                if not rows:
                    return {"error": f"없는 앱: {app_id}"}
                drafts = sum(r.enabled_at is None for r in rows)
                return {
                    "app_id": app_id,
                    "enabled": None,
                    "latest_version": rows[-1].version,
                    "drafts": drafts,
                    "summary": [
                        f"아직 켜지 않았습니다. 가장 새 판은 {rows[-1].version}이고 초안은 {drafts}개입니다. "
                        "preview_app으로 비교한 뒤 enable_app으로 켭니다."
                    ],
                }
            at = now()
            kst = timezone(timedelta(hours=9))
            today = at.astimezone(kst).replace(hour=0, minute=0, second=0, microsecond=0)
            today = today.astimezone(UTC)  # 기록은 UTC로 적혀 있다(SQLite는 글자로 비교한다)
            out = status(s, app, root=snapshots, since=at - timedelta(days=days),
                         now=at, primary=APP.id, daily=daily, today=today)  # fmt: skip
        return {**out, "summary": describe(out)}

    def _versions(s: Session, app_id: str) -> list[AppDefinitionRow]:
        return list(s.scalars(sa.select(AppDefinitionRow).where(AppDefinitionRow.app_id == app_id)
                              .order_by(AppDefinitionRow.version)))  # fmt: skip

    def list_apps(actor: str | None) -> dict:
        """내가 소유자이거나 관리자인 앱: 켠 판, 가장 새 판, 초안 수, 지난 7일 나간 알림."""
        person = _person(actor)
        if person is None:
            return {"apps": []}
        since = (now() - timedelta(days=7)).astimezone(UTC).replace(tzinfo=None)
        with factory() as s:
            roles: dict[str, set[str]] = {}
            members = sa.select(AppMemberRow.app_id, AppMemberRow.role).where(
                AppMemberRow.person_id == person, AppMemberRow.removed_at.is_(None)
            )  # 빠진 사람에게는 보이지 않는다(roles_of와 같은 규칙)
            for app_id, role in s.execute(members):
                roles.setdefault(app_id, set()).add(role)
            out = []
            for app_id in sorted(roles):
                rows = _versions(s, app_id)
                if not rows:
                    continue
                on = app_registry.current(s, app_id)
                sent = s.scalar(
                    sa.select(sa.func.count())
                    .select_from(OutboxAlert)
                    .where(
                        OutboxAlert.app_id == app_id,
                        OutboxAlert.status.in_(("sent", "corrected")),
                        OutboxAlert.sent_at >= since,
                    )
                )
                out.append({
                    "app_id": app_id,
                    "title": on.title if on else rows[-1].body.get("title"),
                    "role": app_registry.OWNER if app_registry.OWNER in roles[app_id]
                    else sorted(roles[app_id])[0],
                    "enabled_version": on.version if on else None,
                    "latest_version": rows[-1].version,
                    "drafts": sum(r.enabled_at is None for r in rows),
                    "sent_7d": sent,
                })  # fmt: skip
        return {"apps": out}

    def get_app(
        app_id: str,
        actor: str | None,
        version: Annotated[
            int, Field(description="볼 판. 0이면 켠 판, 켠 판이 없으면 가장 새 판")
        ] = 0,
    ) -> dict:
        """앱 하나의 판 목록과 한 판의 정의(내가 소유자·관리자인 앱, 또는 운영자의 앱)."""
        with factory() as s:
            if app_id not in RESERVED and not app_registry.roles_of(s, app_id, _person(actor)):
                return {"error": f"없는 앱: {app_id}"}  # 남의 앱은 있는지도 말하지 않는다
            rows = _versions(s, app_id)
            if not rows:
                return {"error": f"없는 앱: {app_id}"}
            on = app_registry.current(s, app_id)
            if version == 0:
                version = on.version if on else rows[-1].version
            row = next((r for r in rows if r.version == version), None)
            if row is None:
                return {"error": f"{app_id}에 판 {version}이 없다"}
            enabled = on.version if on else None
            return {
                "app_id": app_id,
                "version": version,
                "enabled": enabled == version,
                "versions": [
                    {
                        "version": r.version,
                        "enabled": enabled == r.version,
                        "enabled_at": _iso(r.enabled_at),
                        "created_at": _iso(r.created_at),
                    }
                    for r in rows
                ],  # fmt: skip
                "definition": row.body,
            }

    def get_action(
        action_id: Annotated[str, Field(description="요청의 id(효과 도구 결과의 action.id)")],
        actor: str | None,
    ) -> dict:
        """내 세션이 요청한 효과 하나의 상태: 승인을 기다리나, 승인됐나, 실행됐나, 버려졌나."""
        person = _person(actor)
        if person is None:
            return {"error": "사람이 정해지지 않은 세션(내 링크 없이 접속)은 요청의 상태를 볼 수 없다. "
                             "내 링크(NOTICEDELTA_MCP_LINK)를 주고 다시 접속하거나, 사람에게 승인함을 보라고 알린다"}  # fmt: skip
        with factory() as s:
            row = s.execute(
                sa.select(ToolActionRow, AgentSessionRow.person_id)
                .join(AgentSessionRow, AgentSessionRow.id == ToolActionRow.session_id)
                .where(ToolActionRow.id == action_id)
            ).first()
            if row is None or row[1] != person:
                return {"error": f"없는 요청: {action_id}"}
            a = row[0]
            return {
                "id": a.id,
                "tool": a.tool,
                "status": a.status,
                "meaning": ACTION_MEANING.get(a.status, ""),
                "reason": a.reason,
                "decide_by": _iso(a.decide_by),
                "commit_after": _iso(a.commit_after),
            }

    def validate_budget(args: dict) -> str | None:
        from noticedelta.budgets import others_cap

        tokens, cap = args.get("daily_tokens"), others_cap(daily)
        if not isinstance(args.get("app_id"), str) or type(tokens) is not int:
            return "app_id는 글자, daily_tokens는 정수다"
        if not 0 <= tokens <= cap:
            return f"daily_tokens는 0~{cap:,}다(다른 앱들이 함께 쓰는 몫. 넓히려면 운영자에게)"
        return None

    def set_app_budget(app_id: str, daily_tokens: int, actor: str | None) -> dict:
        """앱의 하루 LLM 토큰 한도를 정한다. 소유자의 확인을 받고 보류 시간 뒤에 바뀐다."""
        with factory() as s:
            if app_registry.OWNER not in app_registry.roles_of(s, app_id, _person(actor)):
                raise PermissionError(f"{app_id}의 소유자가 아니다")
            before = app_registry.set_daily_tokens(
                s, app_id, daily_tokens, by=actor or "", at=now()
            )
            s.commit()
        return {"app_id": app_id, "daily_tokens": daily_tokens, "before": before}

    return [
        Tool("app_schema", "앱 정의의 JSON 스키마를 준다.", app_schema),
        Tool(
            "list_apps",
            "내가 소유자이거나 관리자인 앱 목록: 켠 판, 가장 새 판, 초안 수, 지난 7일 나간 알림.",
            list_apps,
        ),
        Tool(
            "get_app",
            "앱 하나의 판 목록과 한 판의 정의를 준다(기본은 켠 판, 없으면 가장 새 판).",
            get_app,
        ),
        Tool(
            "get_action",
            "내가 요청한 효과(앱 켜기, 예산, 메일, 출처 등록) 하나의 상태와 뜻을 준다. 승인을 기다리는지, "
            "승인돼 보류 중인지, 실행됐는지, 버려졌는지 본다.",
            get_action,
        ),
        Tool(
            "app_status",
            "앱의 상태(수집·형식 변화·파싱·붙잡힌 알림·예산)를 숫자와 사람 말 요약으로 준다.",
            app_status,
            authorize=readable,
            validate=validate_status,
        ),
        Tool(
            "set_app_budget",
            "앱의 하루 LLM 토큰 한도를 정한다. 소유자의 확인을 받고 보류 시간 뒤에 바뀐다.",
            set_app_budget,
            frozenset({"C"}),
            effect="external",
            confirm=True,
            authorize=existing_owner,
            validate=validate_budget,
        ),
        Tool(
            "check_app",
            "앱 정의를 검사만 한다. 문제마다 어디가·무엇이·어떻게 고치는지 준다. 아무것도 남기지 않는다.",
            check,
            version="2",
        ),
        Tool(
            "save_app",
            "앱 정의의 초안 판을 넣는다(켜지 않는다). 새 앱이면 내가 소유자가 된다. 되돌릴 수 있다.",
            save_app,
            version="2",
            effect="internal",
            undo=undo_save,
            authorize=may_save,
            validate=validate_definition,
        ),
        Tool(
            "preview_app",
            "초안 판으로 기록된 정정을 다시 흘려, 켠 판과 알림이 어떻게 달라지는지 준다(비용 0).",
            preview_app,
            authorize=existing_owner,
            validate=validate_version,
        ),
        Tool(
            "enable_app",
            "앱의 판을 켠다. 구독자의 알림이 바뀌는 일이라 소유자의 확인을 받고 보류 시간 뒤에 켜진다.",
            enable_app,
            frozenset({"C"}),
            version="2",
            effect="external",
            confirm=True,
            authorize=existing_owner,
            validate=validate_enable,
        ),
    ]
