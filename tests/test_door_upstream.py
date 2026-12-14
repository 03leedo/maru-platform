"""LLM 문 0단계 (가) Task 7: 업스트림 보내기 (설계 5장)."""

import json

import httpx
import pytest

from noticedelta.door.spec import LLMSpec, Target
from noticedelta.door.upstream import (
    BadAddress,
    MissingSecret,
    check_address,
    endpoint,
    prepare,
    send,
)

pytestmark = pytest.mark.anyio

LLM = LLMSpec.model_validate(
    {
        "upstreams": {
            "elice": {
                "base_url": "https://api.elice.example/v1",
                "models": {"gpt-5.6-luna": {"key": "elice-luna", "drop_params": ["temperature"]}},
            }
        }
    }
)
ELICE = Target("elice", "gpt-5.6-luna")
PICKLE = Target("pickle", "pickle-general")
PB = "https://llm.pcl.kr/v1"
PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731


@pytest.fixture
def anyio_backend():
    return "asyncio"


def eps(*targets):
    secret = {"elice-luna": "sk-test"}.get
    return [endpoint(LLM, t, secret=secret, pickle_key="pk-test", pickle_base=PB) for t in targets]


class Upstream:
    """정해 둔 응답을 차례로 준다. "connect"면 연결 실패를 낸다."""

    def __init__(self, *plan):
        self.plan = list(plan)
        self.seen = []

    def __call__(self, request: httpx.Request):
        self.seen.append(
            (str(request.url), json.loads(request.content), request.headers.get("authorization"))
        )
        step = self.plan.pop(0)
        if step == "connect":
            raise httpx.ConnectError("refused", request=request)
        if step == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(step, json={"ok": step})

    def client(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


def test_check_address_rules():
    check_address("https://api.example.com/v1", PUBLIC)
    for url, ips in [
        ("http://api.example.com/v1", ["93.184.216.34"]),
        ("https://x.example/v1", ["10.0.0.5"]),
        ("https://127.0.0.1/v1", []),
        ("https://x.example/v1", ["93.184.216.34", "169.254.169.254"]),
        ("https://x.example/v1", []),
        ("https:///v1", ["93.184.216.34"]),
    ]:
        with pytest.raises(BadAddress):
            check_address(url, lambda h, ips=ips: ips)


def test_endpoint_uses_secret_and_pickle_key():
    e, p = eps(ELICE, PICKLE)
    assert (e.url, e.key, e.drop) == ("https://api.elice.example/v1", "sk-test", ("temperature",))
    assert (p.url, p.key) == (PB, "pk-test") and p.price is not None and p.price.input == 0


def test_missing_secret():
    with pytest.raises(MissingSecret):
        endpoint(LLM, ELICE, secret=lambda n: None, pickle_key="p", pickle_base=PB)
    with pytest.raises(MissingSecret):
        endpoint(LLM, PICKLE, secret=lambda n: None, pickle_key="", pickle_base=PB)


def test_prepare_drops_listed_params():
    (e,) = eps(ELICE)
    body, dropped = prepare({"model": "maru:review", "temperature": 0, "messages": []}, e)
    assert body == {"model": "gpt-5.6-luna", "messages": []} and dropped == ["temperature"]


async def test_sends_with_key_and_path():
    up = Upstream(200)
    async with up.client() as c:
        sent = await send(
            c,
            eps(ELICE),
            "/chat/completions",
            {"model": "x"},
            resolve=PUBLIC,
            stream=False,
            trusted={"pickle"},
        )
    assert sent.response.status_code == 200 and sent.error is None
    url, body, auth = up.seen[0]
    assert (
        url == "https://api.elice.example/v1/chat/completions" and body["model"] == "gpt-5.6-luna"
    )
    assert auth == "Bearer sk-test"


async def test_connect_error_retried_once_same_target():
    up = Upstream("connect", 200)
    async with up.client() as c:
        sent = await send(
            c,
            eps(ELICE, PICKLE),
            "/chat/completions",
            {},
            resolve=PUBLIC,
            stream=False,
            trusted={"pickle"},
        )
    assert (
        sent.response.status_code == 200
        and sent.fallback_from == []
        and sent.endpoint.target == ELICE
    )
    assert len(up.seen) == 2


async def test_5xx_falls_back_to_next_target():
    up = Upstream(503, 200)
    async with up.client() as c:
        sent = await send(
            c,
            eps(ELICE, PICKLE),
            "/chat/completions",
            {},
            resolve=PUBLIC,
            stream=False,
            trusted={"pickle"},
        )
    assert sent.endpoint.target == PICKLE and sent.fallback_from == ["elice/gpt-5.6-luna"]
    assert up.seen[1][2] == "Bearer pk-test"


async def test_timeout_falls_back_and_last_timeout_reported():
    up = Upstream("timeout", "timeout")
    async with up.client() as c:
        sent = await send(
            c,
            eps(ELICE, PICKLE),
            "/chat/completions",
            {},
            resolve=PUBLIC,
            stream=False,
            trusted={"pickle"},
        )
    assert (
        sent.response is None
        and sent.error == "timeout"
        and sent.fallback_from == ["elice/gpt-5.6-luna"]
    )


async def test_4xx_is_returned_without_fallback():
    up = Upstream(400)
    async with up.client() as c:
        sent = await send(
            c,
            eps(ELICE, PICKLE),
            "/chat/completions",
            {},
            resolve=PUBLIC,
            stream=False,
            trusted={"pickle"},
        )
    assert sent.response.status_code == 400 and len(up.seen) == 1


async def test_last_target_5xx_returned_as_is():
    up = Upstream(502)
    async with up.client() as c:
        sent = await send(
            c, eps(ELICE), "/chat/completions", {}, resolve=PUBLIC, stream=False, trusted={"pickle"}
        )
    assert sent.response.status_code == 502


async def test_private_upstream_refused_before_send():
    up = Upstream()
    async with up.client() as c:
        sent = await send(
            c,
            eps(ELICE),
            "/chat/completions",
            {},
            resolve=lambda h: ["10.0.0.1"],
            stream=False,
            trusted={"pickle"},
        )
    assert sent.response is None and sent.error == "bad_address" and up.seen == []


async def test_trusted_pickle_skips_address_check():
    up = Upstream(200)
    async with up.client() as c:
        sent = await send(
            c,
            eps(PICKLE),
            "/chat/completions",
            {},
            resolve=lambda h: [],
            stream=False,
            trusted={"pickle"},
        )
    assert sent.response.status_code == 200
