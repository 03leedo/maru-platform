"""러너 → 마루 보고 (runner-v0 설계 5장).

NOTICEDELTA_RUNNER_URL(마루 주소)과 NOTICEDELTA_RUNNER_TOKEN(콘솔에서 받은 러너 토큰)이 둘 다 있으면
훑기마다 store.report()를 보낸다. 보고에는 수와 해시만 있다. 토큰은 출력·오류 글에 남기지 않는다.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

TIMEOUT = 10.0
LOCAL = ("localhost", "127.0.0.1", "::1")
REFUSED = "보고가 거절됐습니다(401): 토큰이 틀렸거나 끊긴 러너입니다. 콘솔에서 새 토큰을 받아 러너를 다시 띄웁니다"


class BadLink(ValueError):
    pass


@dataclass(frozen=True)
class Link:
    url: str
    token: str = field(repr=False)  # repr·로그에 나오지 않게


def from_env() -> Link | None:
    url = os.environ.get("NOTICEDELTA_RUNNER_URL", "").strip().rstrip("/")
    token = os.environ.get("NOTICEDELTA_RUNNER_TOKEN", "").strip()
    if not (url and token):
        return None
    u = httpx.URL(url)
    if u.scheme != "https" and not (u.scheme == "http" and u.host in LOCAL):
        raise BadLink(
            "NOTICEDELTA_RUNNER_URL은 https 주소다(토큰이 평문으로 나가지 않게, 이 PC만 http)"
        )
    return Link(url, token)


def send(link: Link, report: dict, *, post: Callable = httpx.post) -> str:
    """보고를 보내고 한 줄 결과를 돌려준다. 실패해도 예외를 내지 않는다(다음 훑기에 다시 보낸다)."""
    try:
        r = post(link.url + "/api/runner/report", json=report,
                 headers={"Authorization": f"Bearer {link.token}"}, timeout=TIMEOUT)  # fmt: skip
    except Exception as e:  # noqa: BLE001 — 오류 글에 토큰이 섞일 수 있어 종류만 남긴다
        return f"보고를 보내지 못했습니다({type(e).__name__}). 다음 훑기에 다시 보냅니다"
    if r.status_code == 200:
        return "보고를 보냈습니다"
    if r.status_code == 401:
        return REFUSED
    if 300 <= r.status_code < 400:
        return f"보고가 다른 주소로 넘겨졌습니다({r.status_code}). NOTICEDELTA_RUNNER_URL을 콘솔이 알려 준 https 주소로 고칩니다"
    return f"보고가 거절됐습니다({r.status_code}). 다음 훑기에 다시 보냅니다"
