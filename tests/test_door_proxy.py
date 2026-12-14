"""LLM 문 0단계 (가) Task 8: OpenAI 호환 통로 (설계 3·5장).

가짜 업스트림은 httpx.MockTransport다. 받은 요청을 담아 두고, 정해 둔 처리기로 답한다.
"""

import base64
import json
from datetime import UTC, datetime
from urllib.parse import quote

import httpx
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from noticedelta import people
from noticedelta.db import make_engine, models
from noticedelta.db.models import AppDefinitionRow, LlmBodyRow, LlmCallRow
from noticedelta.door import app_secrets, keys
from noticedelta.door.apps import AgentApp, register_agent
from noticedelta.door.proxy import DoorConfig
from noticedelta.door.spec import HEADER, Target
from noticedelta.vault import Cipher
from noticedelta.web.app import create_app

AT = datetime(2026, 12, 11, 3, 0, tzinfo=UTC)
PB = "https://llm.pcl.kr/v1"
CHAT = "/v1/chat/completions"
TEXT = "안녕하세요"
USAGE = {"prompt_tokens": 812, "completion_tokens": 95, "total_tokens": 907}
SPEC = {
    "models": {"maru:review": {"use": ["elice/gpt-5.6-luna", "pickle/pickle-general"]}},
    "upstreams": {
        "elice": {
            "base_url": "https://api.elice.example/v1",
            "models": {
                "gpt-5.6-luna": {
                    "key": "elice-luna",
                    "price_krw_per_m": {"input": 304, "output": 1827},
                }
            },
        }
    },
}


def answer(content=TEXT, **extra):
    msg = {"role": "assistant", "content": content}
    return {"id": "x", "object": "chat.completion", "model": "m", "usage": USAGE,
            "choices": [{"index": 0, "finish_reason": "stop", "message": msg | extra}]}  # fmt: skip


def last_user(body):
    return [m for m in body["messages"] if m["role"] == "user"][-1]["content"]


class Door:
    def __init__(self, tmp_path, *, sensitivity="personal", llm=SPEC, key_rate=120):
        engine = make_engine(f"sqlite:///{tmp_path / 'd.db'}")
        models.Base.metadata.create_all(engine)
        self.factory = sessionmaker(engine)
        self.cipher = Cipher(Cipher.new_key())
        self.sent, self.urls = [], []
        self.reply = lambda body, url: httpx.Response(200, json=answer())
        data = {"kind": "agent", "id": "ribbon-agent", "version": 1, "title": "리본", "owner": "x",
                "sensitivity": sensitivity, "llm": llm}  # fmt: skip
        with self.factory() as s:
            owner, self.owner_token = people.create(s, at=AT)
            self.owner = owner.id
            if sensitivity == "sensitive":  # 검사를 거치지 않고 넣는다(문이 막는지 본다)
                s.add(
                    AppDefinitionRow(
                        app_id="ribbon-agent", version=1, content_hash="h", body=data, enabled_at=AT
                    )
                )
            else:
                register_agent(s, AgentApp.model_validate(data), by=owner.id, at=AT)
            _, self.key = keys.issue(s, "ribbon-agent", "서버", by=owner.id, at=AT)
            _, self.pkey = keys.issue(
                s, "ribbon-agent", "웹", kind="publishable", by=owner.id, at=AT
            )
            app_secrets.put(
                s, self.cipher, "ribbon-agent", "elice-luna", "sk-elice", by=owner.id, at=AT
            )
            app_secrets.put_names(s, self.cipher, "ribbon-agent", [{"full": "김민준", "aliases": ["민준이"]}],
                                  by=owner.id, at=AT)  # fmt: skip
            s.commit()
        cfg = DoorConfig(transport=httpx.MockTransport(self._handle), resolve=lambda h: ["93.184.216.34"],
                         pickle_key="pk-test", pickle_base=PB, key_rate=key_rate, writer_thread=False)  # fmt: skip
        self.app = create_app(self.factory, cipher=self.cipher, door=cfg, now=lambda: AT)
        self.client = TestClient(self.app)

    def _handle(self, request):
        body = json.loads(request.content)
        self.sent.append(body)
        self.urls.append(str(request.url))
        return self.reply(body, str(request.url))

    def headers(self, key=None, **extra):
        values = {
            f"{HEADER}{k}": v if k == "Names" else quote(v) for k, v in extra.items()
        }  # 한글은 퍼센트 인코딩
        return {"Authorization": f"Bearer {key or self.key}"} | values

    def post(self, path=CHAT, body=None, **headers):
        body = body or {"model": "maru:default", "messages": [{"role": "user", "content": "안녕"}]}
        return self.client.post(path, json=body, headers=self.headers(**headers))

    def calls(self):
        self.app.state.door.writer.flush()
        with self.factory() as s:
            return list(s.scalars(sa.select(LlmCallRow).order_by(LlmCallRow.id)))

    def bodies(self):
        self.app.state.door.writer.flush()
        with self.factory() as s:
            return list(s.scalars(sa.select(LlmBodyRow)))


@pytest.fixture
def door(tmp_path):
    return Door(tmp_path)


def test_chat_passthrough_records_meta_only(door):
    r = door.post(Session="run-1", Step="초안")
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == TEXT
    assert door.sent[0]["model"] == "pickle-general" and door.urls[0] == PB + "/chat/completions"
    (row,) = door.calls()
    assert (row.session, row.step, row.outcome, row.upstream, row.input_tokens) == (
        "run-1",
        "초안",
        "ok",
        "pickle",
        812,
    )
    assert (row.output_tokens, row.cost_krw, row.alias, row.http_status) == (
        95,
        0.0,
        "maru:default",
        200,
    )
    assert row.prompt_fingerprint and len(row.prompt_fingerprint) == 12
    assert r.headers[f"{HEADER}Call".lower()] == row.id and door.bodies() == []


def test_publishable_key_and_bad_key_refused(door):
    r = door.post(key=door.pkey)
    assert r.status_code == 401 and r.json()["error"]["code"] == "publishable_key"
    r = door.post(key="mk_wrong")
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_api_key"
    r = door.client.post(CHAT, json={})
    assert r.status_code == 401
    assert door.sent == []


def test_sensitive_app_refused(tmp_path):
    d = Door(tmp_path, sensitivity="sensitive")
    r = d.post()
    assert r.status_code == 403 and r.json()["error"]["code"] == "sensitive_app" and d.sent == []


def test_unknown_model_404_openai_shape(door):
    r = door.post(body={"model": "gpt-4o", "messages": []})
    err = r.json()["error"]
    assert (
        r.status_code == 404 and err["code"] == "model_not_found" and err["type"] and err["message"]
    )


def test_bad_body_400(door):
    r = door.client.post(CHAT, content=b"{not json", headers=door.headers())
    assert r.status_code == 400
    r = door.post(body={"model": "maru:default"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request"


def test_header_limits(door):
    r = door.post(Step="가" * 65)
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_header"
    many = base64.urlsafe_b64encode(json.dumps([{"full": "이지수"}] * 51).encode()).decode()
    r = door.post(Names=many)
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_header"
    r = door.post(Names="!!!")
    assert r.status_code == 400
    assert door.sent == []


def test_names_masked_upstream_and_unmasked_back(door):
    door.reply = lambda body, url: httpx.Response(
        200, json=answer(f"{last_user(body)} 안내문입니다")
    )
    body = {
        "model": "maru:default",
        "messages": [{"role": "user", "content": "김민준에게 안내문을 써 줘"}],
    }
    r = door.post(body=body, Session="s1")
    assert "김민준" not in json.dumps(door.sent[0], ensure_ascii=False)
    assert r.json()["choices"][0]["message"]["content"] == "김민준에게 안내문을 써 줘 안내문입니다"
    assert door.calls()[0].mask_counts == {"names": 1}


def test_names_header_merges_with_app_list(door):
    door.reply = lambda body, url: httpx.Response(200, json=answer(last_user(body)))
    names = base64.urlsafe_b64encode(json.dumps([{"full": "이지수"}]).encode()).decode().rstrip("=")
    body = {"model": "maru:default", "messages": [{"role": "user", "content": "김민준과 이지수"}]}
    r = door.post(body=body, Names=names)
    sent = json.dumps(door.sent[0], ensure_ascii=False)
    assert "김민준" not in sent and "이지수" not in sent
    assert r.json()["choices"][0]["message"]["content"] == "김민준과 이지수"


def test_ambiguous_name_blocks_with_422(door):
    names = base64.urlsafe_b64encode(json.dumps([{"full": "박민준"}]).encode()).decode()
    body = {"model": "maru:default", "messages": [{"role": "user", "content": "민준은 왔다"}]}
    r = door.post(body=body, Names=names)
    assert r.status_code == 422 and r.json()["error"]["code"] == "blocked_mask" and door.sent == []
    assert door.calls()[0].outcome == "blocked_mask"


def test_budget_block_is_recorded_and_not_sent(door):
    door.app.state.door.spend.add("ribbon-agent", Target("pickle", "pickle-general"), tokens=20_000,
                                  krw=None, session=None)  # fmt: skip
    r = door.post()
    assert (
        r.status_code == 429 and r.json()["error"]["code"] == "blocked_budget" and door.sent == []
    )
    row = door.calls()[0]
    assert row.outcome == "blocked_budget" and row.input_tokens == 0


def test_upstream_400_passed_through(door):
    door.reply = lambda body, url: httpx.Response(
        400, json={"error": {"message": "bad temperature"}}
    )
    r = door.post()
    assert r.status_code == 400 and r.json() == {"error": {"message": "bad temperature"}}
    assert door.calls()[0].outcome == "rejected"


def test_upstream_down_502(door):
    def down(body, url):
        raise httpx.ConnectError("refused")

    door.reply = down
    r = door.post()
    assert r.status_code == 502 and r.json()["error"]["code"] == "upstream_error"
    assert door.calls()[0].outcome == "upstream_error"


def test_fallback_recorded_and_cost_in_krw(door):
    door.reply = lambda body, url: (
        httpx.Response(503) if "elice" in url else httpx.Response(200, json=answer())
    )
    r = door.post(body={"model": "maru:review", "messages": [{"role": "user", "content": "x"}]})
    assert r.status_code == 200
    row = door.calls()[0]
    assert (row.upstream, row.fallback_from, row.cost_krw) == ("pickle", "elice/gpt-5.6-luna", 0.0)
    door.reply = lambda body, url: httpx.Response(200, json=answer())
    door.post(body={"model": "elice/gpt-5.6-luna", "messages": [{"role": "user", "content": "x"}]})
    assert door.calls()[1].cost_krw == round((812 * 304 + 95 * 1827) / 1e6, 4)


def test_invalid_json_and_length_outcomes(door):
    door.reply = lambda body, url: httpx.Response(200, json=answer("아니요"))
    door.post(
        body={"model": "maru:default", "messages": [], "response_format": {"type": "json_object"}}
    )
    long = answer()
    long["choices"][0]["finish_reason"] = "length"
    door.reply = lambda body, url: httpx.Response(200, json=long)
    door.post()
    assert [c.outcome for c in door.calls()] == ["invalid_json", "length"]


def test_masked_record_keeps_masked_body(tmp_path):
    d = Door(tmp_path, llm={**SPEC, "record": "masked"})
    d.reply = lambda body, url: httpx.Response(200, json=answer(last_user(body)))
    d.post(body={"model": "maru:default", "messages": [{"role": "user", "content": "김민준"}]})
    (b,) = d.bodies()
    assert b.level == "masked" and "김민준" not in json.dumps(
        [b.request, b.response], ensure_ascii=False
    )


def test_full_record_downgraded_for_personal_app(door):
    with door.factory() as s:
        row = s.get(AppDefinitionRow, ("ribbon-agent", 1))
        row.body = {**row.body, "llm": {**row.body["llm"], "record": "full"}}
        s.commit()
    door.post()
    assert door.bodies()[0].level == "masked"


def test_user_ref_hashed(door):
    door.post(User="a@b.kr")
    ref = door.calls()[0].user_ref
    assert len(ref) == 32 and "a@b" not in ref


def test_discard_and_forget_with_app_key(door):
    r = door.post(User="a@b.kr")
    call_id = r.headers[f"{HEADER}Call".lower()]
    base = f"/v1/{HEADER[2:-1].lower()}"
    assert (
        door.client.post(f"{base}/calls/{call_id}/discard", headers=door.headers()).status_code
        == 200
    )
    assert door.calls()[0].discarded
    r = door.client.post(f"{base}/forget", json={"user": "a@b.kr"}, headers=door.headers())
    assert r.status_code == 200 and r.json() == {"forgotten": 1}
    assert door.calls()[0].user_ref is None
    assert (
        door.client.post(
            f"{base}/forget", json={"user": "a@b.kr"}, headers=door.headers(door.pkey)
        ).status_code
        == 401
    )


def test_models_lists_aliases(door):
    r = door.client.get("/v1/models", headers=door.headers())
    ids = [m["id"] for m in r.json()["data"]]
    assert ids == ["maru:review", "maru:default", "elice/gpt-5.6-luna", "pickle/pickle-general"]


def test_embeddings_passthrough_not_masked(door):
    door.reply = lambda body, url: httpx.Response(
        200, json={"data": [{"embedding": [0.1]}], "usage": {"prompt_tokens": 5}}
    )
    r = door.post("/v1/embeddings", body={"model": "maru:default", "input": "김민준"})
    assert (
        r.status_code == 200
        and door.sent[0]["input"] == "김민준"
        and door.urls[0] == PB + "/embeddings"
    )
    row = door.calls()[0]
    assert (row.outcome, row.input_tokens) == ("ok", 5)


def test_key_rate_limit(tmp_path):
    d = Door(tmp_path, key_rate=2)
    assert [d.post().status_code for _ in range(3)] == [200, 200, 429]
    assert d.post().json()["error"]["code"] == "blocked_limit"
    assert [c.outcome for c in d.calls()].count("blocked_limit") == 1  # 1분에 한 줄만


def test_door_off_by_default(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'o.db'}")
    models.Base.metadata.create_all(engine)
    client = TestClient(create_app(sessionmaker(engine)))
    assert client.post(CHAT, json={}).status_code == 404


def test_verify_with_app_key_uses_app_names_and_records_nothing(door):
    base = f"/v1/{HEADER[2:-1].lower()}"
    body = {
        "text": "반품은 7일 이내에 신청합니다 [e1]. 담당자는 김민준입니다 [e1].",
        "evidence": [
            {"id": "e1", "text": "반품은 7일 이내에 신청합니다. 담당자는 고객지원팀입니다."}
        ],
    }
    r = door.client.post(f"{base}/verify", json=body, headers=door.headers())
    assert r.status_code == 200
    got = r.json()
    assert [s["status"] for s in got["sentences"]] == ["supported", "unsupported"]
    assert any("김민준" in x for x in got["sentences"][1]["reasons"])  # 앱 이름 명단으로 본다
    assert got["unsupported_rate"] == 0.5
    assert door.sent == [] and door.calls() == []  # LLM을 부르지 않고 기록도 없다
    bad = door.client.post(f"{base}/verify", json={"text": "글"}, headers=door.headers())
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_request"
    assert (
        door.client.post(f"{base}/verify", json=body, headers=door.headers(door.pkey)).status_code
        == 401
    )
