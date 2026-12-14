"""LLM 문 0단계 (나) Task 5: OpenTelemetry 받기 — 옆에서 기록 모드 (설계 9장)."""

import struct

import pytest
from test_door_proxy import SPEC, Door

from noticedelta.door import otlp_pb
from noticedelta.web.brand import PLATFORM_LATIN

B = PLATFORM_LATIN.lower()
T0 = 1_765_418_400_000_000_000  # 2025-12-11 02:00 UTC, 나노초
TRACE = "0af7651916cd43dd8448eb211c80319c"


# --- 시험용 작은 protobuf 인코더 (otlp_pb가 거꾸로 읽는지 본다) ---
def varint(n):
    n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def field(num, wt, data):
    head = varint(num << 3 | wt)
    if wt == 0:
        return head + varint(data)
    if wt == 1:
        return head + data
    return head + varint(len(data)) + data


def anyvalue(v):
    if isinstance(v, str):
        return field(1, 2, v.encode())
    if isinstance(v, bool):
        return field(2, 0, int(v))
    if isinstance(v, int):
        return field(3, 0, v)
    return field(4, 1, struct.pack("<d", v))


def kv(k, v):
    return field(1, 2, k.encode()) + field(2, 2, anyvalue(v))


def pb_span(attrs, *, name="chat", code=0, span="00f067aa0ba902b7"):
    body = (
        field(1, 2, bytes.fromhex(TRACE))
        + field(2, 2, bytes.fromhex(span))
        + field(5, 2, name.encode())
    )
    body += (
        field(6, 0, 3)
        + field(7, 1, struct.pack("<Q", T0))
        + field(8, 1, struct.pack("<Q", T0 + 1_500_000_000))
    )
    for k, v in attrs.items():
        body += field(9, 2, kv(k, v))
    if code:
        body += field(15, 2, field(3, 0, code))
    return body


def pb_request(spans, service="ribbon-agent"):
    resource = field(1, 2, kv("service.name", service))
    scope = b"".join(field(2, 2, s) for s in spans)
    return field(1, 2, field(1, 2, resource) + field(2, 2, scope))


def js_value(v):
    if isinstance(v, str):
        return {"stringValue": v}
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    return {"doubleValue": v}


def js_span(attrs, *, name="chat", code=0, span="00f067aa0ba902b7"):
    return {"traceId": TRACE, "spanId": span, "name": name, "kind": 3, "startTimeUnixNano": str(T0),
            "endTimeUnixNano": str(T0 + 1_500_000_000), "status": {"code": code},
            "attributes": [{"key": k, "value": js_value(v)} for k, v in attrs.items()]}  # fmt: skip


def js_request(spans):
    return {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "ribbon-agent"}}]},
                               "scopeSpans": [{"spans": spans}]}]}  # fmt: skip


GENAI = {"gen_ai.system": "elice", "gen_ai.request.model": "gpt-5.6-luna", "gen_ai.response.model": "gpt-5.6-luna",
         "gen_ai.usage.input_tokens": 1000, "gen_ai.usage.output_tokens": 200, "session.id": "run-7",
         "user.id": "student@example.com", f"{B}.step": "요약", "gen_ai.prompt": "한가람 학생 상담"}  # fmt: skip


@pytest.fixture
def door(tmp_path):
    return Door(tmp_path, llm={**SPEC, "record": "masked"})


def send_json(d, payload, key=None):
    return d.client.post(
        "/v1/traces", json=payload, headers={"Authorization": f"Bearer {key or d.key}"}
    )


def send_pb(d, data):
    return d.client.post("/v1/traces", content=data,
                         headers={"Authorization": f"Bearer {d.key}", "content-type": "application/x-protobuf"})  # fmt: skip


def test_json_genai_span_becomes_side_call(door):
    r = send_json(door, js_request([js_span(GENAI)]))
    assert r.status_code == 200 and r.json() == {"partialSuccess": {}}
    (c,) = door.calls()
    assert c.mode == "side" and c.outcome == "ok" and c.session == "run-7" and c.step == "요약"
    assert (
        c.upstream == "elice"
        and c.model == "gpt-5.6-luna"
        and c.input_tokens == 1000
        and c.output_tokens == 200
    )
    assert c.elapsed_ms == 1500 and c.user_ref and "example" not in c.user_ref
    assert c.cost_krw == pytest.approx((1000 * 304 + 200 * 1827) / 1e6)
    assert door.bodies() == []  # 받은 본문은 가릴 수 없어 full 앱이 아니면 버린다


def test_protobuf_same_as_json(door):
    decoded = otlp_pb.decode_traces(pb_request([pb_span(GENAI)]))
    span = decoded["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    assert span["traceId"] == TRACE and span["startTimeUnixNano"] == str(T0) and span["kind"] == 3
    r = send_pb(door, pb_request([pb_span(GENAI)]))
    assert r.status_code == 200 and r.headers["content-type"] == "application/x-protobuf"
    send_json(door, js_request([js_span(GENAI, span="00f067aa0ba902b8")]))
    a, b = door.calls()
    for name in (
        "session",
        "step",
        "upstream",
        "model",
        "input_tokens",
        "output_tokens",
        "elapsed_ms",
        "cost_krw",
        "user_ref",
    ):
        assert getattr(a, name) == getattr(b, name), name


def test_non_genai_spans_are_counted_not_recorded(door):
    http = js_span(
        {"http.method": "GET", "url.path": "/health"}, name="GET /health", span="00f067aa0ba902b9"
    )
    r = send_json(door, js_request([js_span(GENAI), http]))
    assert r.json()["partialSuccess"]["rejectedSpans"] == "1"
    assert len(door.calls()) == 1


def test_error_status_and_old_token_names(door):
    attrs = {"gen_ai.system": "pickle", "gen_ai.request.model": "pickle-general", "gen_ai.usage.prompt_tokens": 50,
             "gen_ai.usage.completion_tokens": 5}  # fmt: skip
    send_json(door, js_request([js_span(attrs, code=2)]))
    (c,) = door.calls()
    assert (
        c.outcome == "upstream_error"
        and c.input_tokens == 50
        and c.output_tokens == 5
        and c.cost_krw == 0.0
    )
    assert c.session == TRACE and c.step == "chat"  # 세션이 없으면 trace, 단계가 없으면 span 이름


def test_bad_protobuf_400(door):
    r = send_pb(door, b"\x0a\xff\xff\xff\xff\x0f")
    assert r.status_code == 400 and door.calls() == []
    assert send_json(door, {"resourceSpans": "x"}).status_code == 400


def test_publishable_key_refused(door):
    assert send_json(door, js_request([js_span(GENAI)]), key=door.pkey).status_code in (401, 403)


def test_full_level_keeps_bodies(tmp_path):
    d = Door(tmp_path, sensitivity="public", llm={**SPEC, "record": "full"})
    send_json(d, js_request([js_span({**GENAI, "gen_ai.completion": "답"})]))
    (b,) = d.bodies()
    assert (
        b.level == "full"
        and b.request == {"prompt": "한가람 학생 상담"}
        and b.response == {"completion": "답"}
    )


def test_double_with_wrong_length_is_value_error():
    bad_double = field(4, 2, b"\x00\x01")  # double인데 길이 구분 2바이트
    span = field(9, 2, field(1, 2, b"k") + field(2, 2, bad_double))
    with pytest.raises(ValueError):
        otlp_pb.decode_traces(field(1, 2, field(2, 2, field(2, 2, span))))


def test_side_pickle_tokens_stay_out_of_the_free_quota(door):
    """옆에서 기록한 피클 호출은 마루의 피클 키를 쓰지 않았다: 무료 토큰 한도(앱·문 전체)에 넣지 않는다.

    넣으면 앱 키 하나로 토큰 수를 크게 적은 span을 보내 모든 앱의 maru:default를 그날 막을 수 있다(최종 리뷰).
    """
    from test_door_proxy import AT

    from noticedelta.door.budget import Spend
    from noticedelta.door.spec import DoorBudget, Target

    now = int(AT.timestamp()) * 1_000_000_000
    huge = {"gen_ai.system": "pickle", "gen_ai.request.model": "pickle-general",
            "gen_ai.usage.input_tokens": 50_000_000, "gen_ai.usage.output_tokens": 1, "session.id": "run-9"}  # fmt: skip
    span = js_span(huge) | {"startTimeUnixNano": str(now), "endTimeUnixNano": str(now + 10**9)}
    assert send_json(door, js_request([span])).status_code == 200
    assert door.post().status_code == 200  # 띄운 채로(메모리 합계)
    assert [c.mode for c in door.calls()] == ["side", "gateway"]
    fresh = Spend(
        door.factory, door_daily_tokens=300_000, clock=lambda: AT
    )  # 다시 띄워 DB에서 읽어도
    fresh.check("ribbon-agent", DoorBudget(), Target("pickle", "pickle-general"), step=None,
                session=None, estimate_tokens=100, estimate_krw=0.0)  # fmt: skip
