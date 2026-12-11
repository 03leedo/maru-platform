"""LLM 문 0단계 (가) Task 9: 스트리밍 통로 (설계 5장 스트리밍)."""

import json

import httpx
import pytest
from test_door_proxy import USAGE, Door, last_user

from noticedelta.door.mask import Masker
from noticedelta.door.names import Person, Pseudonyms
from noticedelta.door.stream import Relay


def chunk(content=None, finish=None, tool_args=None):
    delta = {}
    if content is not None:
        delta["content"] = content
    if tool_args is not None:
        delta["tool_calls"] = [{"index": 0, "function": {"arguments": tool_args}}]
    return {
        "id": "x",
        "object": "chat.completion.chunk",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


def sse(*chunks, usage=True):
    out = [f"data: {json.dumps(c, ensure_ascii=False)}\n\n" for c in chunks]
    if usage:
        out.append(f"data: {json.dumps({'id': 'x', 'choices': [], 'usage': USAGE})}\n\n")
    out.append("data: [DONE]\n\n")
    return httpx.Response(
        200, content="".join(out).encode(), headers={"content-type": "text/event-stream"}
    )


def events(r):
    out = []
    for line in r.text.splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            out.append(json.loads(line[6:]))
    return out


def text_of(evs):
    return "".join(c["choices"][0]["delta"].get("content") or "" for c in evs if c.get("choices"))


STREAM = {
    "model": "maru:default",
    "stream": True,
    "messages": [{"role": "user", "content": "안녕"}],
}


@pytest.fixture
def door(tmp_path):
    return Door(tmp_path)


def test_stream_passthrough_and_usage_recorded(door):
    door.reply = lambda body, url: sse(chunk("안녕"), chunk("하세요", finish="stop"))
    r = door.post(body=STREAM)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evs = events(r)
    assert text_of(evs) == "안녕하세요" and all(e.get("choices") for e in evs)  # 사용량 조각은 빼고
    assert r.text.rstrip().endswith("data: [DONE]")
    assert door.sent[0]["stream_options"] == {"include_usage": True}
    (row,) = door.calls()
    assert (row.output_tokens, row.stream, row.outcome) == (
        95,
        True,
        "ok",
    ) and row.ttft_ms is not None


def test_stream_keeps_usage_when_client_asked(door):
    door.reply = lambda body, url: sse(chunk("a", finish="stop"))
    r = door.post(body={**STREAM, "stream_options": {"include_usage": True}})
    assert any(e.get("usage") and not e.get("choices") for e in events(r))


def test_stream_unmasks_pseudonym_split_across_chunks(door):
    def split(body, url):
        masked = last_user(body)
        return sse(*[chunk(ch) for ch in masked], chunk("", finish="stop"))

    door.reply = split
    r = door.post(
        body={**STREAM, "messages": [{"role": "user", "content": "민준이가 왔다"}]}, Session="s1"
    )
    assert "민준" not in json.dumps(door.sent[0], ensure_ascii=False)
    assert text_of(events(r)) == "민준이가 왔다"


def test_stream_unmasks_tool_call_arguments(door):
    def tool(body, url):
        masked = last_user(body)
        args = json.dumps({"to": masked}, ensure_ascii=False)
        return sse(chunk(tool_args=args[:5]), chunk(tool_args=args[5:]), chunk(finish="tool_calls"))

    door.reply = tool
    r = door.post(body={**STREAM, "messages": [{"role": "user", "content": "김민준"}]})
    args = "".join(
        tc["function"]["arguments"]
        for e in events(r)
        for tc in e["choices"][0]["delta"].get("tool_calls") or []
    )
    assert json.loads(args) == {"to": "김민준"}
    assert door.calls()[0].outcome == "ok"


def test_stream_without_usage_chunk(door):
    door.reply = lambda body, url: sse(chunk("a", finish="stop"), usage=False)
    r = door.post(body=STREAM)
    assert r.status_code == 200
    row = door.calls()[0]
    assert (row.input_tokens, row.output_tokens, row.outcome) == (0, 0, "ok")


def test_stream_length_finish(door):
    door.reply = lambda body, url: sse(chunk("a", finish="length"))
    door.post(body=STREAM)
    assert door.calls()[0].outcome == "length"


def test_stream_upstream_error_passed_through(door):
    door.reply = lambda body, url: httpx.Response(400, json={"error": {"message": "no"}})
    r = door.post(body=STREAM)
    assert r.status_code == 400 and r.json() == {"error": {"message": "no"}}
    assert door.calls()[0].outcome == "rejected"


def test_stream_budget_block(door):
    from noticedelta.door.spec import Target

    door.app.state.door.spend.add(
        "ribbon-agent", Target("pickle", "pickle-general"), tokens=20_000, krw=None, session=None
    )
    r = door.post(body=STREAM)
    assert r.status_code == 429 and door.sent == []


def test_relay_unit_flushes_on_finish():
    m = Masker(Pseudonyms([Person("김민준")], seed=b"s"), [])
    masked = m.mask_text("김민준")
    relay = Relay(m, keep_usage=False, started=0.0)
    out = []
    for ch in masked:
        out += relay.feed_line("data: " + json.dumps(chunk(ch), ensure_ascii=False))
    out += relay.finish()
    got = "".join(
        json.loads(line[6:])["choices"][0]["delta"].get("content") or ""
        for line in out
        if line.startswith("data: {")
    )
    assert got == "김민준" and out[-1] == "data: [DONE]\n\n"


def test_leaked_slots_heal_after_stale_time(door):
    """스트림이 시작되기 전에 끊기면 생성기의 finally가 돌지 않는다. 자리는 시간이 지나면 저절로 풀린다."""
    from noticedelta.door.proxy import Fail

    d = door.app.state.door
    clock = [1000.0]
    d.now = lambda: clock[0]

    class C:
        def __init__(self, i):
            self.call_id = f"c{i}"
            self.app = type("A", (), {"app_id": "ribbon-agent"})()

    for i in range(d.cfg.app_concurrency):
        d.acquire(C(i), stream=True)  # release 없이(끊김)
    with pytest.raises(Fail):
        d.acquire(C(99))
    clock[0] += d.STALE_S + 1
    d.acquire(C(100), stream=True)
    assert d.open_streams() == 1
