"""OpenTelemetry 내보내기 (설계 9장). 호출 하나 = span 하나, 세션 하나 = trace 하나. OTLP/HTTP JSON으로 보낸다.

- GenAI 의미 규약 이름(gen_ai.*)과 session.id·user.id(user_ref), 플랫폼 이름을 앞에 붙인 step·outcome·cost_krw.
- 캐시 입력과 추론 출력은 겹치지 않게 따로 싣는다: gen_ai.usage.input_tokens는 캐시를 뺀 입력,
  output_tokens는 추론을 뺀 출력이다(강원대 4팀이 Langfuse에서 겪은 두 번 세기).
- 본문(gen_ai.prompt·gen_ai.completion)은 앱이 bodies를 켜고 그 호출의 본문 기록(masked·full)이 있을 때만.
- 보내기는 큐와 데몬 스레드가 묶어서 한다. 실패하면 물러났다 다시 보내고(1·4·16초), 그래도 안 되면 버리고 센다.
  호출을 막지 않는다. 받는 주소는 보낼 때마다 업스트림과 같은 주소 검사(https, 공인 주소)를 지난다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from urllib.parse import unquote

import httpx

from noticedelta.door.insight import FAIL, utc
from noticedelta.door.record import Call
from noticedelta.door.upstream import BadAddress, Resolve, check_address
from noticedelta.web.brand import PLATFORM_LATIN

log = logging.getLogger(__name__)
BRAND = PLATFORM_LATIN.lower()
CLIENT = 3  # SpanKind.CLIENT
OK, ERROR = 1, 2  # StatusCode


def trace_id(app_id: str, session: str) -> str:
    return hashlib.sha256(f"{app_id}\x00{session}".encode()).hexdigest()[:32]


def span_id(call_id: str) -> str:
    return hashlib.sha256(call_id.encode()).hexdigest()[:16]


def _value(v: Any) -> dict:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}  # OTLP JSON은 64비트 정수를 글로 싣는다
    if isinstance(v, float):
        return {"doubleValue": v}
    return {"stringValue": str(v)}


def attributes(values: dict[str, Any]) -> list[dict]:
    return [{"key": k, "value": _value(v)} for k, v in values.items() if v is not None]


def span(call: Call, *, bodies: bool, operation: str = "chat") -> dict:
    start = utc(call.created_at)
    end = start + timedelta(milliseconds=call.elapsed_ms)
    target = f"{call.upstream}/{call.model}" if call.upstream and call.model else None
    values: dict[str, Any] = {
        "gen_ai.operation.name": operation,
        "gen_ai.system": call.upstream,
        "gen_ai.request.model": call.alias or target,
        "gen_ai.response.model": call.model,
        "gen_ai.usage.input_tokens": max(0, call.input_tokens - call.cached_input_tokens),
        "gen_ai.usage.cached_input_tokens": call.cached_input_tokens,
        "gen_ai.usage.output_tokens": max(0, call.output_tokens - call.reasoning_tokens),
        "gen_ai.usage.reasoning_tokens": call.reasoning_tokens,
        "session.id": call.session,
        "user.id": call.user_ref,
        f"{BRAND}.app": call.app_id,
        f"{BRAND}.call_id": call.id,
        f"{BRAND}.step": call.step,
        f"{BRAND}.outcome": call.outcome,
        f"{BRAND}.cost_krw": call.cost_krw,
        f"{BRAND}.fallback_from": call.fallback_from,
    }
    if bodies and call.body is not None:
        _, request, response = call.body
        values["gen_ai.prompt"] = json.dumps(request.get("messages", request), ensure_ascii=False)
        values["gen_ai.completion"] = json.dumps(response, ensure_ascii=False)
    status = {"code": ERROR, "message": call.outcome} if call.outcome in FAIL else {"code": OK}
    return {
        "traceId": trace_id(call.app_id, call.session or call.id),
        "spanId": span_id(call.id),
        "name": f"{operation} {call.model or call.alias or ''}".strip(),
        "kind": CLIENT,
        "startTimeUnixNano": str(int(start.timestamp() * 1e9)),
        "endTimeUnixNano": str(int(end.timestamp() * 1e9)),
        "attributes": attributes(values),
        "status": status,
    }


def payload(app_id: str, spans: list[dict]) -> dict:
    return {"resourceSpans": [{
        "resource": {"attributes": attributes({"service.name": app_id})},
        "scopeSpans": [{"scope": {"name": f"{BRAND}.door"}, "spans": spans}],
    }]}  # fmt: skip


def parse_headers(text: str) -> dict[str, str]:
    """OTEL_EXPORTER_OTLP_HEADERS와 같은 모양: "이름=값,이름=값", 값은 퍼센트 인코딩."""
    out = {}
    for part in text.split(","):
        name, sep, value = part.partition("=")
        if sep and name.strip():
            out[name.strip()] = unquote(value.strip())
    return out


class Exporter:
    def __init__(self, transport: httpx.BaseTransport | None = None, *, resolve: Resolve, cap: int = 1000,
                 batch: int = 50, backoff: tuple[float, ...] = (1, 4, 16), sleep: Callable[[float], None] = time.sleep,
                 interval: float = 1.0, autostart: bool = True):  # fmt: skip
        self.client = httpx.Client(transport=transport, timeout=10.0, follow_redirects=False)
        self.resolve, self.cap, self.batch, self.backoff, self.sleep = (
            resolve,
            cap,
            batch,
            backoff,
            sleep,
        )
        self.interval = interval
        self.queue: deque[tuple[str, str, tuple, dict]] = deque()
        self.lock = threading.Lock()
        self.dropped = 0
        self._thread: threading.Thread | None = None
        if autostart:
            self.start()

    def put(self, app_id: str, endpoint: str, headers: dict[str, str], item: dict) -> None:
        with self.lock:
            if len(self.queue) >= self.cap:
                self.queue.popleft()
                self.dropped += 1
            self.queue.append((app_id, endpoint, tuple(sorted(headers.items())), item))

    def _send(self, app_id: str, endpoint: str, headers: dict, spans: list[dict]) -> bool:
        try:
            check_address(endpoint, self.resolve)
        except BadAddress as e:
            log.warning("OTLP 받는 주소를 막음(%s): %s", app_id, e)
            return False
        body = json.dumps(payload(app_id, spans), ensure_ascii=False).encode()
        for wait in (None, *self.backoff):
            if wait is not None:
                self.sleep(wait)
            try:
                r = self.client.post(
                    endpoint, content=body, headers={**headers, "content-type": "application/json"}
                )
                if r.status_code < 300:
                    return True
            except httpx.HTTPError:
                pass
        return False

    def flush(self) -> int:
        """지금 쌓인 것을 (앱, 주소, 머리)별로 묶어 보낸다. 보낸 span 수."""
        with self.lock:
            items = list(self.queue)
            self.queue.clear()
        groups: dict[tuple, list[dict]] = {}
        for app_id, endpoint, headers, item in items:
            groups.setdefault((app_id, endpoint, headers), []).append(item)
        sent = 0
        for (app_id, endpoint, headers), spans in groups.items():
            for i in range(0, len(spans), self.batch):
                chunk = spans[i : i + self.batch]
                if self._send(app_id, endpoint, dict(headers), chunk):
                    sent += len(chunk)
                else:
                    self.dropped += len(chunk)
        return sent

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="door-otlp", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while True:
            time.sleep(self.interval)
            try:
                self.flush()
            except Exception:  # 내보내기가 죽어도 문은 돈다
                log.exception("OTLP 내보내기 실패")
