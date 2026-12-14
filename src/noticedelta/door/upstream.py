"""업스트림으로 보내기 (설계 5장).

- 주소 검사(SSRF): 개발자가 적은 주소로 서버가 요청을 보내므로 https만, 풀린 주소가 모두 공인 주소일 때만
  보낸다. 보낼 때마다 다시 푼다. httpx가 연결할 때 한 번 더 풀기 때문에 그 사이에 이름이 바뀌는 틈
  (DNS rebinding)은 남는다 — 연결을 푼 주소에 고정하려면 전송층을 바꿔야 한다(다음에).
- 재시도: 모델에 닿지 못한 실패(연결 실패·연결 시간 초과)만 같은 대상에 한 번 더(강원대 2팀 규칙).
- 대체: 닿은 뒤의 실패(5xx·읽기 시간 초과)는 다음 대상이 있을 때만 넘긴다. 4xx는 그대로 돌려준다.
- 리다이렉트는 따르지 않는다.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import anyio
import httpx

from noticedelta.door.spec import PICKLE, LLMSpec, Price, Target

Resolve = Callable[[str], list[str]]
FREE = Price(input=0, output=0)  # 피클 학교 모델은 돈이 들지 않는다(0원으로 센다)


class BadAddress(ValueError):
    pass


class MissingSecret(ValueError):
    pass


def system_resolve(host: str) -> list[str]:
    try:
        return sorted(
            {str(ai[4][0]) for ai in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)}
        )
    except (socket.gaierror, UnicodeError):
        return []


def _global(address: str) -> bool:
    try:
        return ipaddress.ip_address(address.split("%")[0]).is_global
    except ValueError:
        return False


def check_address(url: str, resolve: Resolve) -> None:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise BadAddress("https 주소만 받는다")
    host = parts.hostname
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        addresses = resolve(host)
    if not addresses or not all(map(_global, addresses)):
        raise BadAddress("공인 주소로 풀리지 않는 업스트림이다")


@dataclass(frozen=True)
class Endpoint:
    target: Target
    url: str
    key: str
    timeout_s: float
    drop: tuple[str, ...] = ()
    price: Price | None = None


def endpoint(
    llm: LLMSpec,
    target: Target,
    *,
    secret: Callable[[str], str | None],
    pickle_key: str,
    pickle_base: str,
) -> Endpoint:
    if target.upstream == PICKLE:
        if not pickle_key:
            raise MissingSecret("플랫폼 무료 모델의 키가 서버에 없다")
        return Endpoint(target, pickle_base.rstrip("/"), pickle_key, 120.0, (), FREE)
    up = llm.upstreams[target.upstream]
    m = up.models[target.model]
    key = secret(m.key) if m.key else None
    if not key:
        raise MissingSecret(f"{target}의 키(앱 비밀값 {m.key or '이름 없음'})가 없다")
    return Endpoint(
        target, up.base_url.rstrip("/"), key, m.timeout_s, tuple(m.drop_params), m.price_krw_per_m
    )


def prepare(body: dict, ep: Endpoint) -> tuple[dict, list[str]]:
    out = {k: v for k, v in body.items() if k not in ep.drop}
    out["model"] = ep.target.model
    return out, [k for k in ep.drop if k in body]


@dataclass
class Sent:
    response: httpx.Response | None
    endpoint: Endpoint
    dropped: list[str] = field(default_factory=list)
    fallback_from: list[str] = field(default_factory=list)
    error: str | None = None  # bad_address / connect / timeout


async def send(
    client: httpx.AsyncClient,
    eps: list[Endpoint],
    path: str,
    body: dict,
    *,
    resolve: Resolve,
    stream: bool,
    trusted: set[str],
) -> Sent:
    """대상을 차례로 시도한다. 스트림이면 열린 응답을 돌려준다(닫는 일은 부른 쪽)."""
    fallback: list[str] = []
    last: Sent | None = None
    for i, ep in enumerate(eps):
        more = i < len(eps) - 1
        payload, dropped = prepare(body, ep)
        response: httpx.Response | None = None
        error: str | None = None
        if ep.target.upstream not in trusted:
            try:
                await anyio.to_thread.run_sync(check_address, ep.url, resolve)
            except BadAddress:
                error = "bad_address"
        if error is None:
            timeout = httpx.Timeout(connect=10.0, read=ep.timeout_s, write=30.0, pool=10.0)
            for attempt in range(2):
                request = client.build_request("POST", ep.url + path, json=payload, timeout=timeout,
                                               headers={"Authorization": f"Bearer {ep.key}"})  # fmt: skip
                try:
                    response = await client.send(request, stream=stream, follow_redirects=False)
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    error = "connect"
                    if attempt == 0:
                        continue
                except httpx.TimeoutException:
                    error = "timeout"
                else:
                    error = None
                break
        if response is not None and response.status_code >= 500 and more:
            await response.aclose()
            response, error = None, "upstream_5xx"
        if response is None:
            last = Sent(None, ep, dropped, list(fallback), error)
            if more:
                fallback.append(str(ep.target))
                continue
            return last
        return Sent(response, ep, dropped, list(fallback), None)
    assert last is not None
    return last
