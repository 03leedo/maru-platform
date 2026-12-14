"""에이전트 앱과 문이 쓰는 앱 설정 (설계 4.1).

에이전트 앱은 출처·엔진·구독자 없이 LLM 문만 쓰는 앱이다(리본 같은 상담 도우미). 엔진 앱의 정의
(appspec.AppDefinition)와 같은 표(app_definition)에 판으로 쌓되 kind가 "agent"다. 엔진 쪽
(app_registry.current·enabled, 콘솔, 대시보드)은 이 본문을 건너뛴다. 나중 단계에서 같은 앱에 검색·기억을
더한다.

    register_agent(session, app, by=, at=)   판을 넣고 켠다("enabled"). 처음이면 by가 소유자.
                                             gate가 있고 모델 설정이 바뀌었으면 켜지 않는다("pending").
    load(session, app_id, version=None)      켠 판(또는 그 판)의 문 설정(엔진 앱이면 llm 칸, 없으면 기본)
    pending(session, app_id)                 켠 판보다 새, 시험을 기다리는 판(없으면 None)
    model_fingerprint(llm)                   llm.models·llm.upstreams의 정규화 해시
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from noticedelta import app_registry
from noticedelta.db.models import AppDefinitionRow
from noticedelta.door.spec import DEFAULT, LLMSpec, llm_problems


class Gate(BaseModel):
    """켜기 전 시험: 모델 설정이 바뀐 판은 이 모음의 통과율이 min_score 이상이어야 켜진다."""

    model_config = ConfigDict(extra="forbid")

    suite: str = Field(min_length=1, max_length=80)
    min_score: float = Field(ge=0.0, le=1.0)
    split: Literal["dev", "holdout"] = "dev"


class AgentApp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["agent"]
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,62}$")]
    version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=100)
    owner: str
    sensitivity: Literal["public", "personal", "sensitive"]
    llm: LLMSpec
    gate: Gate | None = None

    def content_hash(self) -> str:
        """appspec.AppDefinition.content_hash와 같은 방식."""
        body = self.model_dump(mode="json", by_alias=True, exclude_defaults=True)
        canonical = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def check_agent(data: dict) -> tuple[AgentApp | None, list[str]]:
    """(앱 또는 None, "경로: 문제 (고치는 법)" 목록)."""
    try:
        app = AgentApp.model_validate(data)
    except ValidationError as e:
        return None, [
            f"{'.'.join(str(x) for x in err['loc']) or '(맨 위)'}: {err['msg']}"
            for err in e.errors()
        ]
    problems = [
        f"{path}: {msg} ({fix})" for path, msg, fix in llm_problems(app.llm, app.sensitivity)
    ]
    return (None if problems else app), problems


@dataclass(frozen=True)
class DoorApp:
    app_id: str
    version: int
    sensitivity: str
    llm: LLMSpec
    title: str = ""


def _enabled_row(session: Session, app_id: str) -> AppDefinitionRow | None:
    return session.scalars(
        sa.select(AppDefinitionRow)
        .where(AppDefinitionRow.app_id == app_id, AppDefinitionRow.enabled_at.is_not(None))
        .order_by(AppDefinitionRow.enabled_at.desc(), AppDefinitionRow.version.desc())
        .limit(1)
    ).first()


def model_fingerprint(llm: dict | LLMSpec | None) -> str:
    """모델 설정 지문: 별칭과 업스트림만 본다(예산·기록·가리기를 바꾼 판은 같은 지문)."""
    spec = (
        llm if isinstance(llm, LLMSpec) else LLMSpec.model_validate(llm or {})
    )  # 저장 꼴과 같게 맞춘다
    body = spec.model_dump(mode="json", by_alias=True)
    part = {"models": body.get("models") or {}, "upstreams": body.get("upstreams") or {}}
    canonical = json.dumps(part, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def pending(session: Session, app_id: str) -> AppDefinitionRow | None:
    """켠 판보다 새 판 가운데 가장 새 것(켜지 않은 것). 없으면 None."""
    cur = _enabled_row(session, app_id)
    q = sa.select(AppDefinitionRow).where(
        AppDefinitionRow.app_id == app_id, AppDefinitionRow.enabled_at.is_(None)
    )
    if cur is not None:
        q = q.where(AppDefinitionRow.version > cur.version)
    return session.scalars(q.order_by(AppDefinitionRow.version.desc()).limit(1)).first()


def load(session: Session, app_id: str, version: int | None = None) -> DoorApp | None:
    row = (
        _enabled_row(session, app_id)
        if version is None
        else session.get(AppDefinitionRow, (app_id, version))
    )
    if row is None:
        return None
    body = row.body
    llm = body.get("llm")
    return DoorApp(
        app_id=app_id,
        version=row.version,
        sensitivity=str(body.get("sensitivity", "sensitive")),  # 모르면 가장 엄하게
        llm=LLMSpec.model_validate(llm) if llm is not None else DEFAULT,
        title=str(body.get("title", app_id)),
    )


def register_agent(session: Session, app: AgentApp, *, by: str, at: datetime) -> str:
    exists = session.scalar(
        sa.select(sa.func.count())
        .select_from(AppDefinitionRow)
        .where(AppDefinitionRow.app_id == app.id)
    )
    if exists:
        if app_registry.OWNER not in app_registry.roles_of(session, app.id, by):
            raise PermissionError("앱 주인만 판을 올린다")
        cur = _enabled_row(session, app.id)
        if cur is not None and app.version <= cur.version:
            raise app_registry.VersionConflict(
                f"{app.id}의 켠 판은 {cur.version}이다. version을 {cur.version + 1} 이상으로 올린다"
            )
    wait = False
    if exists and app.gate is not None:
        cur = _enabled_row(session, app.id)
        wait = cur is not None and model_fingerprint(cur.body.get("llm")) != model_fingerprint(
            app.llm
        )
    app_registry.register(session, app.model_copy(update={"owner": by}), at=at)
    if not wait:
        app_registry.enable(session, app.id, app.version, at=at)
    if not exists:
        app_registry.add_member(session, app.id, by, app_registry.OWNER, at=at)
    session.flush()
    return "pending" if wait else "enabled"
