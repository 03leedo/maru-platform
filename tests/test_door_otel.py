"""LLM 문 0단계 (나) Task 4: OpenTelemetry 내보내기 (설계 9장)."""

import json
from datetime import UTC, datetime

import httpx
import pytest
from test_door_proxy import SPEC, Door

from noticedelta.door import app_secrets, otel
from noticedelta.door.record import Call
from noticedelta.door.spec import LLMSpec, llm_problems
from noticedelta.web.brand import PLATFORM_LATIN

AT = datetime(2026, 12, 11, 3, 0, tzinfo=UTC)
B = PLATFORM_LATIN.lower()
PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731


def attrs(span):
    out = {}
    for a in span["attributes"]:
        ((kind, v),) = a["value"].items()
        out[a["key"]] = int(v) if kind == "intValue" else v
    return out


def call(**kw):
    base = dict(id="01JF00000000000000000000AA", app_id="ribbon-agent", app_version=1, created_at=AT, outcome="ok",
                session="run-1", step="초안", alias="maru:default", upstream="pickle", model="pickle-general",
                input_tokens=100, cached_input_tokens=40, output_tokens=30, reasoning_tokens=10, cost_krw=1.5,
                elapsed_ms=800, user_ref="u" * 32)  # fmt: skip
    return Call(**{**base, **kw})


def test_span_attributes_do_not_double_count():
    a = attrs(otel.span(call(), bodies=False))
    assert a["gen_ai.usage.input_tokens"] == 60 and a["gen_ai.usage.cached_input_tokens"] == 40
    assert a["gen_ai.usage.output_tokens"] == 20 and a["gen_ai.usage.reasoning_tokens"] == 10
    assert a["gen_ai.operation.name"] == "chat" and a["gen_ai.request.model"] == "maru:default"
    assert a["gen_ai.response.model"] == "pickle-general" and a["session.id"] == "run-1"
    assert a[f"{B}.step"] == "초안" and a[f"{B}.outcome"] == "ok" and a[f"{B}.cost_krw"] == 1.5
    assert a["user.id"] == "u" * 32 and "gen_ai.prompt" not in a


def test_failed_call_has_error_status_and_times():
    s = otel.span(call(outcome="timeout", elapsed_ms=2000), bodies=False)
    assert s["status"]["code"] == 2
    assert int(s["endTimeUnixNano"]) - int(s["startTimeUnixNano"]) == 2_000_000_000


def test_bodies_only_when_asked_and_recorded():
    body = ("masked", {"messages": [{"role": "user", "content": "가명"}]}, {"content": "답"})
    assert "gen_ai.prompt" not in attrs(otel.span(call(body=body), bodies=False))
    assert "gen_ai.prompt" not in attrs(otel.span(call(), bodies=True))
    a = attrs(otel.span(call(body=body), bodies=True))
    assert "가명" in a["gen_ai.prompt"] and "답" in a["gen_ai.completion"]


def test_trace_id_is_stable_per_session():
    one = otel.span(call(id="01JF00000000000000000000AA"), bodies=False)
    two = otel.span(call(id="01JF00000000000000000000AB"), bodies=False)
    alone = otel.span(call(session=None), bodies=False)
    assert one["traceId"] == two["traceId"] and len(one["traceId"]) == 32
    assert one["spanId"] != two["spanId"] and len(one["spanId"]) == 16
    assert alone["traceId"] != one["traceId"]


def test_headers_parse_like_otel_env():
    assert otel.parse_headers("Authorization=Basic%20abc, x-team = ribbon") == {
        "Authorization": "Basic abc",
        "x-team": "ribbon",
    }
    assert otel.parse_headers("") == {} and otel.parse_headers("broken") == {}


def test_exporter_retries_then_drops():
    hits = []
    ex = otel.Exporter(httpx.MockTransport(lambda r: hits.append(r) or httpx.Response(500)), resolve=PUBLIC,
                       backoff=(0, 0, 0), sleep=lambda s: None, autostart=False)  # fmt: skip
    ex.put(
        "ribbon-agent", "https://collector.example/v1/traces", {}, otel.span(call(), bodies=False)
    )
    assert ex.flush() == 0 and ex.dropped == 1 and len(hits) == 4  # 처음 + 다시 3번


def test_exporter_sends_otlp_json():
    got = []
    ex = otel.Exporter(httpx.MockTransport(lambda r: got.append(r) or httpx.Response(200)), resolve=PUBLIC,
                       autostart=False)  # fmt: skip
    ex.put(
        "ribbon-agent",
        "https://collector.example/v1/traces",
        {"Authorization": "Basic abc"},
        otel.span(call(), bodies=False),
    )
    ex.put(
        "ribbon-agent",
        "https://collector.example/v1/traces",
        {"Authorization": "Basic abc"},
        otel.span(call(id="01JF00000000000000000000AB"), bodies=False),
    )
    assert ex.flush() == 2 and len(got) == 1
    req = got[0]
    assert (
        req.headers["content-type"] == "application/json"
        and req.headers["authorization"] == "Basic abc"
    )
    rs = json.loads(req.content)["resourceSpans"][0]
    assert rs["resource"]["attributes"][0] == {
        "key": "service.name",
        "value": {"stringValue": "ribbon-agent"},
    }
    assert len(rs["scopeSpans"][0]["spans"]) == 2


def test_exporter_blocks_private_address():
    got = []
    ex = otel.Exporter(httpx.MockTransport(lambda r: got.append(r) or httpx.Response(200)), resolve=lambda h: ["10.0.0.5"],
                       sleep=lambda s: None, autostart=False)  # fmt: skip
    ex.put(
        "ribbon-agent", "https://collector.internal/v1/traces", {}, otel.span(call(), bodies=False)
    )
    assert ex.flush() == 0 and ex.dropped == 1 and got == []


def test_export_spec_rejects_http_endpoint():
    bad = LLMSpec.model_validate(
        {"export": {"otlp": {"endpoint": "http://collector.example/v1/traces"}}}
    )
    assert any(p[0] == "llm.export.otlp.endpoint" for p in llm_problems(bad, "personal"))
    ok = LLMSpec.model_validate(
        {
            "export": {
                "otlp": {
                    "endpoint": "https://collector.example/v1/traces",
                    "headers_key": "otlp-auth",
                }
            }
        }
    )
    assert llm_problems(ok, "personal") == []
    with pytest.raises(ValueError):
        LLMSpec.model_validate({"export": {"otlp": {"endpoint": "https://x", "extra": 1}}})


def test_proxy_exports_when_configured(tmp_path):
    spec = {
        **SPEC,
        "export": {
            "otlp": {"endpoint": "https://collector.example/v1/traces", "headers_key": "otlp-auth"}
        },
    }
    d = Door(tmp_path, llm=spec)
    with d.factory() as s:
        app_secrets.put(
            s, d.cipher, "ribbon-agent", "otlp-auth", "Authorization=Basic%20abc", by=d.owner, at=AT
        )
        s.commit()
    got = []
    door = d.app.state.door
    door.exporter.client = httpx.Client(
        transport=httpx.MockTransport(lambda r: got.append(r) or httpx.Response(200))
    )
    assert d.post(Session="run-9", Step="초안").status_code == 200
    assert (
        d.post(body={"model": "nope", "messages": [{"role": "user", "content": "x"}]}).status_code
        == 404
    )
    assert door.exporter.flush() >= 1
    spans = [
        sp
        for r in got
        for sp in json.loads(r.content)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    ]
    assert got[0].headers["authorization"] == "Basic abc"
    first = attrs(spans[0])
    assert first["session.id"] == "run-9" and first[f"{B}.step"] == "초안"
    assert len(d.calls()) == len(spans)  # 막힌 호출도 기록과 같이 내보낸다
