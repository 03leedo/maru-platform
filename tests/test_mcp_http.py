"""원격 MCP: 웹 앱의 /mcp에 링크 토큰으로 붙는다 (docs/superpowers/specs/2026-12-02-remote-mcp-design.md)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import sessionmaker

from noticedelta import app_registry, people, vault
from noticedelta.db import make_engine, models
from noticedelta.grants import APP

pytest.importorskip("fastapi")
pytest.importorskip("mcp")

T0 = datetime(2026, 12, 2, 0, tzinfo=UTC)
ACCEPT = "application/json, text/event-stream"


def definition(app_id="my-watch"):
    data = APP.model_dump(mode="json", by_alias=True, exclude_none=True)
    data.update(id=app_id, version=1, title="(가상) 지킴이", owner="person:x")
    return data


@pytest.fixture
def env(tmp_path):
    from fastapi.testclient import TestClient

    from noticedelta.agent import build_gateway
    from noticedelta.web.app import create_app

    engine = make_engine(f"sqlite:///{tmp_path / 'm.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as s:
        owner, owner_token = people.create(s, at=T0)
        nobody, nobody_token = people.create(s, at=T0)
        invited, invited_token = people.create(s, at=T0)
        app_registry.register(s, app_registry_definition(), at=T0)
        app_registry.add_member(s, "my-watch", owner.id, app_registry.OWNER, at=T0)
        s.commit()
        ids = {"owner": owner.id, "nobody": nobody.id, "invited": invited.id}
    gate = build_gateway(factory)

    def client(**kw):
        app = create_app(factory, now=lambda: T0, cipher=vault.Cipher(vault.Cipher.new_key()),
                         gateway=gate, mcp=True, mcp_allow={ids["invited"]}, **kw)  # fmt: skip
        return TestClient(app)

    tokens = {"owner": owner_token, "nobody": nobody_token, "invited": invited_token}
    return factory, gate, client, tokens, ids


def app_registry_definition():
    from noticedelta.appspec import AppDefinition

    return AppDefinition.model_validate(definition())


def rpc(c, token, method, params=None, *, sid=None, rid=1, client="test-agent"):
    headers = {"Accept": ACCEPT, "Content-Type": "application/json", "X-Maru-Client": client}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if sid:
        headers["Mcp-Session-Id"] = sid
    body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if rid is not None:
        body["id"] = rid
    return c.post("/mcp", headers=headers, json=body)


def connect(c, token, **kw):
    """initialize → notifications/initialized. MCP 세션 id를 준다."""
    import mcp.types as t

    r = rpc(c, token, "initialize", {"protocolVersion": t.LATEST_PROTOCOL_VERSION, "capabilities": {},
                                     "clientInfo": {"name": "test", "version": "0"}}, **kw)  # fmt: skip
    assert r.status_code == 200, r.text
    sid = r.headers.get("mcp-session-id")
    rpc(c, token, "notifications/initialized", sid=sid, rid=None, **kw)
    return sid


def call_tool(c, token, sid, name, arguments=None, **kw):
    r = rpc(
        c, token, "tools/call", {"name": name, "arguments": arguments or {}}, sid=sid, rid=7, **kw
    )
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    return json.loads(result["content"][0]["text"])


def test_mcp_is_off_by_default(env):
    from fastapi.testclient import TestClient

    from noticedelta.web.app import create_app

    factory, gate, _, tokens, _ = env
    app = create_app(
        factory, now=lambda: T0, cipher=vault.Cipher(vault.Cipher.new_key()), gateway=gate
    )
    with TestClient(app) as c:
        assert rpc(c, tokens["owner"], "initialize").status_code == 404


def test_mcp_http_rejects_missing_and_wrong_tokens(env):
    *_, client, tokens, _ = env
    with client() as c:
        for token in (None, "wrong-token", ""):
            r = rpc(c, token, "initialize")
            assert r.status_code == 401 and "Bearer" in r.headers.get("www-authenticate", "")
            assert "wrong-token" not in r.text  # 토큰을 되돌려 말하지 않는다


def test_a_person_without_apps_is_forbidden(env):
    *_, client, tokens, _ = env
    with client() as c:
        assert rpc(c, tokens["nobody"], "initialize").status_code == 403


def test_owner_connects_and_lists_tools(env):
    *_, client, tokens, _ = env
    with client() as c:
        sid = connect(c, tokens["owner"])
        r = rpc(c, tokens["owner"], "tools/list", sid=sid, rid=2)
        names = {t["name"] for t in r.json()["result"]["tools"]}
        assert {"search_chunks", "list_apps", "get_action", "save_app"} <= names
        apps = call_tool(c, tokens["owner"], sid, "list_apps")["apps"]
        assert [a["app_id"] for a in apps] == ["my-watch"]


def test_allow_list_lets_a_person_without_apps_in(env):
    *_, client, tokens, _ = env
    with client() as c:
        sid = connect(c, tokens["invited"])
        assert call_tool(c, tokens["invited"], sid, "list_apps")["apps"] == []


def test_mcp_http_removed_member_is_forbidden(env):
    factory, _, client, tokens, ids = env
    with factory() as s:
        row = s.get(models.AppMemberRow, ("my-watch", ids["owner"], app_registry.OWNER))
        row.removed_at = T0
        s.commit()
    with client() as c:
        assert rpc(c, tokens["owner"], "initialize").status_code == 403


def test_remote_session_is_named_and_reused(env):
    factory, _, client, tokens, ids = env
    with client() as c:
        sid = connect(c, tokens["owner"])
        call_tool(c, tokens["owner"], sid, "list_apps")
        call_tool(c, tokens["owner"], sid, "app_schema")
    with factory() as s:
        rows = s.query(models.AgentSessionRow).filter_by(person_id=ids["owner"]).all()
        assert [r.agent for r in rows] == ["remote"]  # 다시 불러도 같은 세션


def test_remote_tool_resolves_the_caller_each_call(env):
    *_, client, tokens, _ = env
    with client() as c:
        sid = connect(c, tokens["owner"])
        # 같은 MCP 세션에 다른 사람의 토큰을 끼워도 그 사람으로 확인한다(여기서는 자격이 없어 막힌다)
        r = rpc(
            c,
            tokens["nobody"],
            "tools/call",
            {"name": "list_apps", "arguments": {}},
            sid=sid,
            rid=3,
        )
        assert r.status_code == 403


def test_mcp_http_rate_limit_is_per_person(env):
    *_, client, tokens, _ = env
    with client(mcp_rate=3) as c:
        sid = connect(c, tokens["owner"])  # initialize와 initialized로 두 번
        assert rpc(c, tokens["owner"], "tools/list", sid=sid, rid=2).status_code == 200
        assert rpc(c, tokens["owner"], "tools/list", sid=sid, rid=3).status_code == 429
        assert rpc(c, tokens["invited"], "initialize").status_code == 200  # 다른 사람은 따로 센다


def test_changing_the_client_header_does_not_reset_the_taint(env):
    factory, _, client, tokens, ids = env
    with client() as c:
        sid = connect(c, tokens["owner"], client="one")
        call_tool(c, tokens["owner"], sid, "list_apps", client="one")
        call_tool(c, tokens["owner"], sid, "list_apps", client="two")  # 헤더만 바꿔도 같은 세션
    with factory() as s:
        rows = s.query(models.AgentSessionRow).filter_by(person_id=ids["owner"]).all()
        assert [r.agent for r in rows] == ["remote"]


def test_the_tool_checks_the_token_again(env):
    from noticedelta.web.mcp_http import remote_call

    factory, gate, _, tokens, _ = env
    fn = remote_call(gate, factory, gate.tools["list_apps"], allow=frozenset(), clock=lambda: T0)

    class Ctx:  # 앞단을 지난 뒤 헤더가 바뀐 경우를 흉내 낸다
        def __init__(self, token):
            self.headers = {"Authorization": f"Bearer {token}"}

    assert fn(ctx=Ctx(tokens["nobody"]))["blocked"]["step"] == "auth"
    assert [a["app_id"] for a in fn(ctx=Ctx(tokens["owner"]))["apps"]] == ["my-watch"]


def test_failed_auth_is_rate_limited_too(env):
    *_, client, _, _ = env
    with client(mcp_rate=3) as c:
        codes = [rpc(c, "wrong-token", "initialize").status_code for _ in range(5)]
        assert codes[:3] == [401, 401, 401] and codes[-1] == 429


def test_the_web_gateway_can_parse_files_and_log_usage(tmp_path, monkeypatch):
    from noticedelta.web import app as web_app

    seen = {}
    real = web_app.build_gateway
    monkeypatch.setattr(
        web_app, "build_gateway", lambda *a, **kw: seen.update(kw) or real(*a, **kw)
    )
    engine = make_engine(f"sqlite:///{tmp_path / 'g.db'}")
    models.Base.metadata.create_all(engine)
    web_app.create_app(sessionmaker(engine), cipher=vault.Cipher(vault.Cipher.new_key()))
    assert seen.get("parser") is not None and seen.get("usage") is not None
