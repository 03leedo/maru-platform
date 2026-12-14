"""OTLP traces protobuf 해독 (설계 9장 받기). 의존성 없이 필요한 필드만 읽어 OTLP JSON과 같은 모양으로 바꾼다.

읽는 필드 (opentelemetry-proto trace/v1, common/v1):
- ExportTraceServiceRequest.resource_spans=1
- ResourceSpans.resource=1, scope_spans=2 / Resource.attributes=1 / ScopeSpans.scope=1, spans=2 / Scope.name=1
- Span: trace_id=1, span_id=2, parent_span_id=4, name=5, kind=6, start=7(fixed64), end=8(fixed64), attributes=9, status=15
- Status.message=2, code=3 / KeyValue.key=1, value=2
- AnyValue: string=1, bool=2, int=3, double=4, array=5(ArrayValue.values=1), kvlist=6(KeyValueList.values=1), bytes=7
모르는 필드는 건너뛴다. 잘못된 바이트는 ValueError.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator

MAX_DEPTH = 8  # 배열·kvlist 중첩 한도(악의적인 깊은 중첩을 막는다)


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    out = shift = 0
    for _ in range(10):
        if i >= len(buf):
            raise ValueError("varint가 끊겼다")
        b = buf[i]
        i += 1
        out |= (b & 0x7F) << shift
        if not b & 0x80:
            return out, i
        shift += 7
    raise ValueError("varint가 너무 길다")


def _fields(buf: bytes) -> Iterator[tuple[int, int, int | bytes]]:
    i, n = 0, len(buf)
    while i < n:
        key, i = _varint(buf, i)
        num, wt = key >> 3, key & 7
        if num == 0:
            raise ValueError("필드 번호 0")
        if wt == 0:
            v, i = _varint(buf, i)
            yield num, wt, v
        elif wt in (1, 5):
            size = 8 if wt == 1 else 4
            if i + size > n:
                raise ValueError("고정 길이 필드가 끊겼다")
            yield num, wt, buf[i : i + size]
            i += size
        elif wt == 2:
            size, i = _varint(buf, i)
            if i + size > n:
                raise ValueError("길이 구분 필드가 끊겼다")
            yield num, wt, buf[i : i + size]
            i += size
        else:
            raise ValueError(f"모르는 wire type {wt}")


def _bytes(v: int | bytes) -> bytes:
    if not isinstance(v, bytes):
        raise ValueError("길이 구분 필드여야 한다")
    return v


def _str(v: int | bytes) -> str:
    return _bytes(v).decode("utf-8", errors="replace")


def _int(v: int | bytes) -> int:
    if not isinstance(v, int):
        raise ValueError("varint여야 한다")
    return v - (1 << 64) if v >= 1 << 63 else v


def _any(buf: bytes, depth: int) -> dict:
    if depth > MAX_DEPTH:
        raise ValueError("값이 너무 깊게 중첩됐다")
    for num, _, v in _fields(buf):
        if num == 1:
            return {"stringValue": _str(v)}
        if num == 2:
            return {"boolValue": bool(_int(v))}
        if num == 3:
            return {"intValue": str(_int(v))}
        if num == 4:
            raw = _bytes(v)
            if len(raw) != 8:
                raise ValueError("double은 8바이트다")
            return {"doubleValue": struct.unpack("<d", raw)[0]}
        if num == 5:
            return {
                "arrayValue": {
                    "values": [
                        _any(_bytes(x), depth + 1) for n, _, x in _fields(_bytes(v)) if n == 1
                    ]
                }
            }
        if num == 6:
            return {
                "kvlistValue": {
                    "values": [
                        _kv(_bytes(x), depth + 1) for n, _, x in _fields(_bytes(v)) if n == 1
                    ]
                }
            }
        if num == 7:
            return {"bytesValue": _bytes(v).hex()}
    return {}


def _kv(buf: bytes, depth: int = 0) -> dict:
    out: dict = {"key": "", "value": {}}
    for num, _, v in _fields(buf):
        if num == 1:
            out["key"] = _str(v)
        elif num == 2:
            out["value"] = _any(_bytes(v), depth)
    return out


def _span(buf: bytes) -> dict:
    out: dict = {"attributes": [], "status": {}}
    for num, wt, v in _fields(buf):
        if num in (1, 2, 4) and wt == 2:
            out[{1: "traceId", 2: "spanId", 4: "parentSpanId"}[num]] = _bytes(v).hex()
        elif num == 5:
            out["name"] = _str(v)
        elif num == 6:
            out["kind"] = _int(v)
        elif num in (7, 8) and wt == 1:
            out["startTimeUnixNano" if num == 7 else "endTimeUnixNano"] = str(
                struct.unpack("<Q", _bytes(v))[0]
            )
        elif num == 9:
            out["attributes"].append(_kv(_bytes(v)))
        elif num == 15:
            for n, _, x in _fields(_bytes(v)):
                if n == 2:
                    out["status"]["message"] = _str(x)
                elif n == 3:
                    out["status"]["code"] = _int(x)
    return out


def decode_traces(data: bytes) -> dict:
    resource_spans = []
    for num, _, rs in _fields(data):
        if num != 1:
            continue
        item: dict = {"resource": {"attributes": []}, "scopeSpans": []}
        for n, _, v in _fields(_bytes(rs)):
            if n == 1:
                item["resource"]["attributes"] = [
                    _kv(_bytes(x)) for m, _, x in _fields(_bytes(v)) if m == 1
                ]
            elif n == 2:
                scope: dict = {"scope": {}, "spans": []}
                for m, _, x in _fields(_bytes(v)):
                    if m == 1:
                        names = [_str(y) for k, _, y in _fields(_bytes(x)) if k == 1]
                        scope["scope"] = {"name": names[-1]} if names else {}
                    elif m == 2:
                        scope["spans"].append(_span(_bytes(x)))
                item["scopeSpans"].append(scope)
        resource_spans.append(item)
    return {"resourceSpans": resource_spans}


def encode_response(rejected: int, message: str) -> bytes:
    """ExportTraceServiceResponse. 다 받았으면 빈 메시지다."""
    if not rejected:
        return b""

    def ld(num: int, data: bytes) -> bytes:
        return _enc_varint(num << 3 | 2) + _enc_varint(len(data)) + data

    partial = _enc_varint(1 << 3) + _enc_varint(rejected) + ld(2, message.encode())
    return ld(1, partial)


def _enc_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)
