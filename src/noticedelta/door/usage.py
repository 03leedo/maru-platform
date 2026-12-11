"""공급자 사용량을 한 모양으로, 원 단위 금액, 프롬프트 지문 (설계 5장 사용량 읽기, 8.3).

공급자마다 이름이 다르다. input은 공급자가 보고한 prompt_tokens 그대로(캐시 입력·캐시 쓰기를 포함),
reasoning은 output 안에 들어 있다. 엘리스는 캐시 미스면 cache_write_tokens의 25%를 입력에 더해
보고한다(충남대 2팀 실측) — 그 값도 그대로 둔다(공급자가 청구하는 수와 맞춘다).
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any

from noticedelta.door.spec import Price
from noticedelta.llm.gateway import TOKENS_PER_CHAR


@dataclass(frozen=True)
class Usage:
    input: int = 0
    cached_input: int = 0
    cache_write: int = 0
    output: int = 0
    reasoning: int = 0

    @property
    def total(self) -> int:
        return self.input + self.output


def _n(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _d(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def read_usage(body: dict | None) -> Usage:
    u = _d(_d(body).get("usage"))
    if not u:
        return Usage()
    prompt = _d(u.get("prompt_tokens_details"))
    completion = _d(u.get("completion_tokens_details"))
    return Usage(
        input=_n(u.get("prompt_tokens")),
        cached_input=_n(prompt.get("cached_tokens")),
        cache_write=_n(u.get("cache_write_tokens")) or _n(prompt.get("cache_write_tokens")),
        output=_n(u.get("completion_tokens")),
        reasoning=_n(completion.get("reasoning_tokens")),
    )


def cost_krw(u: Usage, price: Price | None) -> float | None:
    if price is None:
        return None
    cached = min(u.cached_input, u.input)
    cached_price = price.cached_input if price.cached_input is not None else price.input
    won = (u.input - cached) * price.input + cached * cached_price + u.output * price.output
    return round(won / 1_000_000, 4)


def fingerprint(body: dict) -> str:
    """system·developer 메시지, 도구 정의, 응답 형식의 SHA-256 앞 12자. 사용자 글은 넣지 않는다."""
    messages = body.get("messages") if isinstance(body.get("messages"), list) else []
    system = [
        m.get("content")
        for m in messages
        if isinstance(m, dict) and m.get("role") in ("system", "developer")
    ]
    shape = {
        "system": system,
        "tools": body.get("tools"),
        "response_format": body.get("response_format"),
    }
    canonical = json.dumps(shape, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def estimate_input_tokens(body: dict) -> int:
    """보내기 전 입력 토큰 어림(예산 미리 보기용). 글자 수 × 0.7, 올림."""
    what = body.get("messages", body.get("input", ""))
    chars = len(json.dumps(what, ensure_ascii=False))
    return math.ceil(chars * TOKENS_PER_CHAR)
