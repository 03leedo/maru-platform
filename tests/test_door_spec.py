"""LLM 문 0단계 (가) Task 1: llm 칸과 에이전트 앱 (docs/superpowers/specs/2026-12-11-phase0-llm-door-design.md 4장)."""

from datetime import UTC, datetime

import pytest
from conftest import sqlite_engine
from sqlalchemy.orm import Session

from noticedelta import app_registry, grants, people
from noticedelta.appspec import check_app
from noticedelta.db import models
from noticedelta.door import apps
from noticedelta.door.apps import AgentApp, register_agent
from noticedelta.door.spec import LLMSpec, Target, UnknownModel, llm_problems, targets
from noticedelta.web import console

AT = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)

SPEC = {
    "models": {
        "maru:default": {"use": ["pickle/pickle-general"]},
        "maru:review": {"use": ["elice/gpt-5.6-luna", "pickle/pickle-general"]},
    },
    "upstreams": {
        "elice": {
            "base_url": "https://api.elice.example/v1",
            "models": {
                "gpt-5.6-luna": {
                    "key": "elice-luna",
                    "price_krw_per_m": {"input": 304, "cached_input": 30, "output": 1827},
                    "drop_params": ["temperature"],
                }
            },
        }
    },
}

AGENT = {
    "kind": "agent",
    "id": "ribbon-agent",
    "version": 1,
    "title": "리본 상담 도우미",
    "owner": "ignored",
    "sensitivity": "personal",
    "llm": SPEC,
}


@pytest.fixture
def session():
    engine = sqlite_engine()
    models.Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def test_default_alias_resolves_to_pickle_free():
    assert targets(LLMSpec(), "maru:default") == [Target("pickle", "pickle-general")]
    assert targets(LLMSpec(), "pickle/pickle-general") == [Target("pickle", "pickle-general")]


def test_alias_lists_fallback_in_order():
    llm = LLMSpec.model_validate(SPEC)
    assert targets(llm, "maru:review") == [
        Target("elice", "gpt-5.6-luna"),
        Target("pickle", "pickle-general"),
    ]
    assert targets(llm, "elice/gpt-5.6-luna") == [Target("elice", "gpt-5.6-luna")]
    assert targets(llm, "gpt-5.6-luna") == [Target("elice", "gpt-5.6-luna")]  # 맨 이름, 하나뿐


def test_unknown_or_ambiguous_model_is_refused():
    two = LLMSpec.model_validate(
        {
            "upstreams": {
                "a": {"base_url": "https://a.example/v1", "models": {"m": {}}},
                "b": {"base_url": "https://b.example/v1", "models": {"m": {}}},
            }
        }
    )
    with pytest.raises(UnknownModel):
        targets(LLMSpec(), "gpt-4o")
    with pytest.raises(UnknownModel):
        targets(two, "m")
    with pytest.raises(UnknownModel):
        targets(LLMSpec(), "pickle/gpt-5")  # pickle은 무료 모델만
    with pytest.raises(UnknownModel):
        targets(LLMSpec(), "maru:nope")


def test_problems_record_level_by_sensitivity():
    assert llm_problems(LLMSpec(record="full"), "personal")[0][0] == "llm.record"
    assert llm_problems(LLMSpec(record="masked"), "personal") == []
    assert llm_problems(LLMSpec(), "sensitive")[0][0] == "llm"
    assert llm_problems(LLMSpec(record="full"), "public") == []


def test_problems_alias_target_and_url():
    p = llm_problems(LLMSpec.model_validate({"models": {"maru:x": {"use": ["nope/m"]}}}), "public")
    assert p and p[0][0] == "llm.models.maru:x.use.0"
    p = llm_problems(
        LLMSpec.model_validate({"models": {"maru:x": {"use": ["pickle/gpt-5"]}}}), "public"
    )
    assert p and p[0][0] == "llm.models.maru:x.use.0"
    plain = {"upstreams": {"u": {"base_url": "http://x.example/v1", "models": {"m": {}}}}}
    p = llm_problems(LLMSpec.model_validate(plain), "public")
    assert p[0][0] == "llm.upstreams.u.base_url"  # https만
    p = llm_problems(
        LLMSpec.model_validate({"upstreams": {"pickle": plain["upstreams"]["u"]}}), "public"
    )
    assert p[0][0] == "llm.upstreams.pickle"  # 마루가 쓰는 이름


def test_app_definition_llm_is_optional_and_keeps_hash():
    assert grants.APP.llm is None
    # llm 칸을 더하기 전의 해시(2026-12-11). 기본값은 해시에 들어가지 않는다
    assert (
        grants.APP.content_hash()
        == "5770f934dff8562edd7d00c2869593edaa070b5ccc77080eca562a36a1a306f5"
    )


def test_app_definition_llm_checked_against_sensitivity():
    data = grants.APP.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    app, problems = check_app({**data, "llm": {"record": "full"}})
    assert app is None and problems[0].path == "llm.record"
    app, problems = check_app({**data, "llm": {"record": "masked"}})
    assert problems == [] and app.llm.record == "masked"


def test_check_agent_reports_problems():
    app, problems = apps.check_agent({**AGENT, "llm": {"record": "full"}})
    assert app is None and problems and problems[0].startswith("llm.record")
    app, problems = apps.check_agent({**AGENT, "title": ""})
    assert app is None and problems


def test_register_agent_then_load(session):
    owner, _ = people.create(session, at=AT)
    register_agent(session, AgentApp.model_validate(AGENT), by=owner.id, at=AT)
    got = apps.load(session, "ribbon-agent")
    assert got is not None and got.version == 1 and got.llm.record == "meta"
    assert got.sensitivity == "personal"
    assert app_registry.current(session, "ribbon-agent") is None  # 엔진 쪽은 모른다
    assert app_registry.OWNER in app_registry.roles_of(session, "ribbon-agent", owner.id)
    assert all(a.id != "ribbon-agent" for a in app_registry.enabled(session))


def test_load_engine_app_without_llm_uses_default(session):
    app_registry.seed(session, grants.APP, at=AT)
    got = apps.load(session, grants.APP.id)
    assert got is not None and got.llm == LLMSpec() and got.sensitivity == "personal"
    assert apps.load(session, "no-such-app") is None


def test_register_agent_requires_owner_and_higher_version(session):
    owner, _ = people.create(session, at=AT)
    stranger, _ = people.create(session, at=AT)
    register_agent(session, AgentApp.model_validate(AGENT), by=owner.id, at=AT)
    v2 = AgentApp.model_validate({**AGENT, "version": 2, "title": "새 이름"})
    with pytest.raises(PermissionError):
        register_agent(session, v2, by=stranger.id, at=AT)
    with pytest.raises(app_registry.VersionConflict):
        register_agent(session, AgentApp.model_validate(AGENT), by=owner.id, at=AT)
    register_agent(session, v2, by=owner.id, at=AT)
    assert apps.load(session, "ribbon-agent").version == 2


def test_owner_console_skips_agent_apps(session):
    owner, _ = people.create(session, at=AT)
    register_agent(session, AgentApp.model_validate(AGENT), by=owner.id, at=AT)
    views = console.collect(
        session, owner.id, now=AT, root=None, primary="grant-alerts", daily=1000
    )
    assert views == []
