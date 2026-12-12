"""옆에서 기록 모드 (설계 9장 받기): 이미 OpenTelemetry로 계측한 앱이 보낸 GenAI span을 호출 기록으로 바꾼다.

- `POST /v1/traces`, OTLP/HTTP(application/json 또는 application/x-protobuf), 앱 비밀 키. 본문 4 MB까지.
- GenAI span(gen_ai.system·gen_ai.request.model·gen_ai.operation.name 중 하나가 있음)만 남긴다. 나머지는 세어서
  버리고 OTLP 응답의 rejectedSpans로 알린다.
- 세션은 session.id, 없으면 trace id. 단계는 플랫폼 이름.step, 없으면 span 이름. user.id는 앱 소금으로 HMAC한다.
- 금액은 같은 단가표로(앱이 등록한 업스트림 모델, 피클 무료는 0원). 예산은 막지 못한다: 합계에만 더하고
  넘으면 콘솔 진단이 보인다.
- 받은 본문(gen_ai.prompt·gen_ai.completion)은 마루가 가릴 수 없다. 그래서 기록 수준이 full(공개 앱)일 때만 남긴다.
- 받은 span은 다시 내보내지 않는다(돌고 도는 것을 막는다).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from noticedelta.door import otlp_pb, record
from noticedelta.door.spec import PICKLE, PICKLE_FREE, Target
from noticedelta.door.usage import Usage, cost_krw
from noticedelta.events import new_ulid
from noticedelta.web.brand import PLATFORM_LATIN

if TYPE_CHECKING:
    from noticedelta.door.proxy import Ctx, Door

MAX_BYTES = 4_000_000
MAX_SPANS = 2_000
BRAND = PLATFORM_LATIN.lower()
GENAI_KEYS = (
    "gen_ai.system",
    "gen_ai.request.model",
    "gen_ai.operation.name",
    "gen_ai.provider.name",
)


def value(v: dict) -> Any:
    if not isinstance(v, dict) or not v:
        return None
    (kind, x), *_ = v.items()
    if kind == "intValue":
        return int(x)
    if kind == "arrayValue":
        return [value(i) for i in x.get("values", [])]
    if kind == "kvlistValue":
        return {i.get("key"): value(i.get("value", {})) for i in x.get("values", [])}
    return x


def attrs(items: Any) -> dict[str, Any]:
    if not isinstance(items, list):
        raise ValueError("attributes는 목록이다")
    return {
        a["key"]: value(a.get("value", {}))
        for a in items
        if isinstance(a, dict) and isinstance(a.get("key"), str)
    }


def spans(payload: Any) -> list[dict]:
    if not isinstance(payload, dict) or not isinstance(payload.get("resourceSpans", []), list):
        raise ValueError("resourceSpans 목록이 없다")
    out = []
    for rs in payload.get("resourceSpans", []):
        for ss in rs.get("scopeSpans", []) if isinstance(rs, dict) else []:
            out.extend(s for s in ss.get("spans", []) if isinstance(s, dict))
    return out


def _n(a: dict, *names: str) -> int:
    for name in names:
        v = a.get(name)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
            return int(v)
    return 0


def _ns(text: Any) -> int:
    try:
        return int(text)
    except (TypeError, ValueError):
        return 0


def to_call(span: dict, ctx: Ctx, *, level: str) -> record.Call | None:
    a = attrs(span.get("attributes", []))
    if not any(k in a for k in GENAI_KEYS):
        return None
    start, end = _ns(span.get("startTimeUnixNano")), _ns(span.get("endTimeUnixNano"))
    at = datetime.fromtimestamp(start / 1e9, UTC) if start else ctx.at
    system = a.get("gen_ai.system") or a.get("gen_ai.provider.name")
    model = a.get("gen_ai.response.model") or a.get("gen_ai.request.model")
    usage = Usage(input=_n(a, "gen_ai.usage.input_tokens", "gen_ai.usage.prompt_tokens"),
                  cached_input=_n(a, "gen_ai.usage.cached_input_tokens", "gen_ai.usage.cache_read.input_tokens"),
                  output=_n(a, "gen_ai.usage.output_tokens", "gen_ai.usage.completion_tokens"),
                  reasoning=_n(a, "gen_ai.usage.reasoning_tokens"))  # fmt: skip
    price = None
    if system == PICKLE and model == PICKLE_FREE:
        price = 0.0
    elif (
        system
        and model
        and (up := ctx.app.llm.upstreams.get(str(system)))
        and (m := up.models.get(str(model)))
    ):
        price = m.price_krw_per_m
    cost = 0.0 if price == 0.0 else cost_krw(usage, price) if price is not None else None
    user = a.get("user.id")
    body = None
    if level == "full" and ("gen_ai.prompt" in a or "gen_ai.completion" in a):
        body = (
            "full",
            {"prompt": a.get("gen_ai.prompt")},
            {"completion": a.get("gen_ai.completion")},
        )
    code = (span.get("status") or {}).get("code", 0)
    return record.Call(
        id=new_ulid(at), app_id=ctx.app.app_id, app_version=ctx.app.version, created_at=at,
        outcome="upstream_error" if code == 2 else "ok", mode="side",
        session=str(a.get("session.id") or span.get("traceId") or "")[:128] or None,
        user_ref=record.user_ref(ctx.salt, str(user)) if user else None,
        step=str(a.get(f"{BRAND}.step") or span.get("name") or "")[:64] or None,
        alias=str(a.get("gen_ai.request.model") or "")[:100] or None,
        upstream=str(system)[:64] if system else None, model=str(model)[:120] if model else None,
        input_tokens=usage.input, cached_input_tokens=usage.cached_input, output_tokens=usage.output,
        reasoning_tokens=usage.reasoning, cost_krw=cost, elapsed_ms=max(0, (end - start) // 1_000_000) if end else 0,
        body=body, retention_days=ctx.app.llm.retention_days,
    )  # fmt: skip


async def receive(door: Door, ctx: Ctx, request: Request) -> Response:
    from noticedelta.door.proxy import Fail

    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind not in ("application/json", "application/x-protobuf"):
        raise Fail(415, "invalid_request", "application/json이나 application/x-protobuf로 보낸다")
    size = request.headers.get("content-length", "")
    if size.isdigit() and int(size) > MAX_BYTES:
        raise Fail(413, "invalid_request", f"본문은 {MAX_BYTES // 1_000_000} MB까지다")
    data = await request.body()
    if len(data) > MAX_BYTES:
        raise Fail(413, "invalid_request", f"본문은 {MAX_BYTES // 1_000_000} MB까지다")
    try:
        payload = (
            otlp_pb.decode_traces(data) if kind == "application/x-protobuf" else json.loads(data)
        )
        items = spans(payload)
        if len(items) > MAX_SPANS:
            raise Fail(413, "invalid_request", f"한 번에 span {MAX_SPANS}개까지다")
        level = door.record_level(ctx)
        calls = [to_call(s, ctx, level=level) for s in items]
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        raise Fail(400, "invalid_request", f"OTLP traces를 읽지 못했다: {e}") from e
    rejected = 0
    for c in calls:
        if c is None:
            rejected += 1
            continue
        door.writer.put(c)
        if c.upstream and c.model:
            # 피클을 바로 부른 호출은 마루의 피클 키를 쓰지 않았다: 무료 토큰 한도(앱·문 전체)에 넣지 않는다.
            # 넣으면 토큰 수를 크게 적은 span 하나로 다른 앱의 maru:default까지 그날 막힌다. 금액·세션 호출 수는 센다.
            tokens = 0 if c.upstream == PICKLE else c.input_tokens + c.output_tokens
            door.spend.add(ctx.app.app_id, Target(c.upstream, c.model), tokens=tokens, krw=c.cost_krw,
                           session=c.session)  # fmt: skip
    message = f"GenAI span이 아니어서 버림 {rejected}개" if rejected else ""
    if kind == "application/x-protobuf":
        return Response(
            otlp_pb.encode_response(rejected, message), media_type="application/x-protobuf"
        )
    partial = {"rejectedSpans": str(rejected), "errorMessage": message} if rejected else {}
    return JSONResponse({"partialSuccess": partial})
