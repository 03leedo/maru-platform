"""LLM 문 0단계 (가) Task 3: 사용량·금액·프롬프트 지문 (설계 5장 사용량 읽기, 8.3)."""

import json
from pathlib import Path

from noticedelta.door.spec import Price
from noticedelta.door.usage import Usage, cost_krw, estimate_input_tokens, fingerprint, read_usage

FIX = Path(__file__).parent / "fixtures" / "door"
SYS = {"role": "system", "content": "너는 상담 도우미다"}
TOOLS = [{"type": "function", "function": {"name": "notify", "parameters": {"type": "object"}}}]


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_pickle_usage():
    assert read_usage(load("usage_pickle.json")) == Usage(input=812, output=95)


def test_elice_cache_write():
    u = read_usage(load("usage_elice_cache.json"))
    assert (u.input, u.cached_input, u.cache_write, u.output) == (4096, 1024, 2048, 300)


def test_cache_write_inside_details_also_read():
    body = {"usage": {"prompt_tokens": 10, "prompt_tokens_details": {"cache_write_tokens": 7}}}
    assert read_usage(body).cache_write == 7


def test_reasoning_inside_output():
    u = read_usage(load("usage_reasoning.json"))
    assert u.reasoning == 640 and u.output == 900


def test_embedding_usage():
    assert read_usage({"usage": {"prompt_tokens": 33, "total_tokens": 33}}) == Usage(input=33)


def test_missing_usage_is_zero():
    assert read_usage({}) == Usage()
    assert read_usage(None) == Usage()
    assert read_usage({"usage": "x"}) == Usage()
    assert read_usage({"usage": {"prompt_tokens": "많음", "completion_tokens": -3}}) == Usage()


def test_cost_uses_cached_price():
    p = Price(input=304, cached_input=30, output=1827)
    want = round(500_000 * 304 / 1e6 + 500_000 * 30 / 1e6 + 100_000 * 1827 / 1e6, 4)
    assert cost_krw(Usage(input=1_000_000, cached_input=500_000, output=100_000), p) == want
    no_cache_price = Price(input=100, output=200)
    assert cost_krw(Usage(input=1_000_000, cached_input=1_000_000), no_cache_price) == 100.0
    assert cost_krw(Usage(input=10), None) is None


def test_fingerprint_ignores_user_messages_and_key_order():
    a = {"messages": [SYS, {"role": "user", "content": "가"}], "tools": TOOLS}
    b = {"tools": TOOLS, "messages": [SYS, {"role": "user", "content": "나"}]}
    assert fingerprint(a) == fingerprint(b) and len(fingerprint(a)) == 12
    assert fingerprint(a) != fingerprint({**a, "response_format": {"type": "json_object"}})
    dev = {"messages": [{"role": "developer", "content": "너는 상담 도우미다"}]}
    assert fingerprint(dev) != fingerprint({"messages": []})


def test_estimate_input_tokens():
    body = {"messages": [{"role": "user", "content": "가" * 100}]}
    n = estimate_input_tokens(body)
    assert n >= 70 and n == estimate_input_tokens(body)
    assert estimate_input_tokens({"input": "가" * 100}) >= 70
