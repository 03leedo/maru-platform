"""스트리밍 통로 (설계 5장 스트리밍).

- 사용량을 받으려고 업스트림에 stream_options.include_usage를 켜서 보낸다. 개발자가 청하지 않았으면 마지막
  사용량 조각(choices가 비고 usage만 있는 것)은 내보내지 않는다.
- 가리기가 켜져 있으면 선택지마다·도구 호출마다 StreamUnmasker로 delta.content와
  delta.tool_calls[].function.arguments를 되돌린다(가명이 조각 사이에 끊겨도). finish_reason이 온 조각에서
  붙잡아 둔 글을 붙여 내보낸다. 가리기가 꺼져 있으면 줄을 그대로 넘긴다(읽기만).
- 첫 글 조각까지의 시간(ttft_ms)을 잰다. 클라이언트가 끊으면 업스트림도 닫고 client_closed로 남긴다.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

import anyio
import httpx
from fastapi import Request
from fastapi.responses import Response, StreamingResponse

from noticedelta.door.mask import Masker, StreamUnmasker, mask_messages
from noticedelta.door.names import MaskBlocked, Person
from noticedelta.door.spec import PICKLE
from noticedelta.door.upstream import Endpoint, send
from noticedelta.door.usage import Usage, read_usage

if TYPE_CHECKING:
    from noticedelta.door.proxy import Ctx, Door


class Relay:
    def __init__(self, masker: Masker | None, *, keep_usage: bool, started: float):
        self.masker = masker
        self.keep_usage = keep_usage
        self.started = started
        self.usage = Usage()
        self.finish_reason: str | None = None
        self.refusal = False
        self.tool_calls = False
        self.raw = ""  # 업스트림이 보낸 글(가린 그대로)
        self.ttft_ms: int | None = None
        self._um: dict[tuple, StreamUnmasker] = {}

    def _unmasker(self, key: tuple) -> StreamUnmasker:
        assert self.masker is not None
        if key not in self._um:
            self._um[key] = StreamUnmasker(self.masker)
        return self._um[key]

    def _flush_choice(self, idx: int, delta: dict) -> None:
        for key, um in self._um.items():
            if key[1] != idx:
                continue
            rest = um.flush()
            if not rest:
                continue
            if key[0] == "c":
                delta["content"] = (delta.get("content") or "") + rest
            else:
                delta.setdefault("tool_calls", []).append(
                    {"index": key[2], "function": {"arguments": rest}}
                )

    def feed_line(self, line: str) -> list[str]:
        if not line.startswith("data:"):
            return []
        payload = line[5:].strip()
        if payload == "[DONE]" or not payload:
            return []
        try:
            chunk = json.loads(payload)
        except ValueError:
            return [f"data: {payload}\n\n"]
        if not isinstance(chunk, dict):
            return [f"data: {payload}\n\n"]
        if isinstance(chunk.get("usage"), dict):
            self.usage = read_usage(chunk)
        choices = chunk.get("choices") if isinstance(chunk.get("choices"), list) else []
        if not choices and chunk.get("usage") is not None and not self.keep_usage:
            return []
        for choice in choices:
            if isinstance(choice, dict):
                self._choice(choice)
        if self.masker is None:
            return [f"data: {payload}\n\n"]
        return [f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"]

    def _choice(self, choice: dict) -> None:
        idx = choice.get("index", 0)
        delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
        content = delta.get("content")
        if isinstance(content, str) and content:
            if self.ttft_ms is None:
                self.ttft_ms = int((time.monotonic() - self.started) * 1000)
            self.raw += content
            if self.masker is not None:
                delta["content"] = self._unmasker(("c", idx)).feed(content)
        if delta.get("refusal"):
            self.refusal = True
        for tc in delta.get("tool_calls") or []:
            self.tool_calls = True
            fn = tc.get("function") if isinstance(tc, dict) else None
            if self.ttft_ms is None:
                self.ttft_ms = int((time.monotonic() - self.started) * 1000)
            if (
                self.masker is not None
                and isinstance(fn, dict)
                and isinstance(fn.get("arguments"), str)
            ):
                fn["arguments"] = self._unmasker(("t", idx, tc.get("index", 0))).feed(
                    fn["arguments"]
                )
        if choice.get("finish_reason"):
            self.finish_reason = choice["finish_reason"]
            if self.masker is not None:
                self._flush_choice(idx, delta)
                choice["delta"] = delta

    def finish(self) -> list[str]:
        out = []
        for key, um in self._um.items():
            rest = um.flush()
            if not rest:
                continue
            delta: dict[str, Any] = (
                {"content": rest}
                if key[0] == "c"
                else {"tool_calls": [{"index": key[2], "function": {"arguments": rest}}]}
            )
            chunk = {
                "object": "chat.completion.chunk",
                "choices": [{"index": key[1], "delta": delta, "finish_reason": None}],
            }
            out.append(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n")
        out.append("data: [DONE]\n\n")
        return out


async def relay(
    door: Door,
    ctx: Ctx,
    request: Request,
    eps: list[Endpoint],
    body: dict,
    header_people: list[Person],
) -> Response:
    from noticedelta.door.proxy import CALL_HEADER, Fail, _failed, outcome_of

    if door.streams >= door.cfg.max_streams:
        raise Fail(
            429,
            "blocked_limit",
            f"동시 스트림은 {door.cfg.max_streams}개까지다",
            outcome="blocked_limit",
        )
    door.acquire(ctx)
    door.streams += 1
    handed_over = False
    try:
        await anyio.to_thread.run_sync(door.check_budget, ctx, eps[0], body)
        original = body
        options = body.get("stream_options") if isinstance(body.get("stream_options"), dict) else {}
        keep_usage = bool(options.get("include_usage"))
        masker = None
        try:
            masker = door.masker(ctx, header_people, body["messages"])
        except MaskBlocked as e:
            raise Fail(422, "blocked_mask", str(e), outcome="blocked_mask") from e
        if masker is not None:
            body = {**body, "messages": mask_messages(masker, body["messages"])}
            ctx.extra["mask"] = masker.counts
        body = {**body, "stream_options": {**options, "include_usage": True}}
        sent = await send(door.client, eps, "/chat/completions", body, resolve=door.cfg.resolve, stream=True,
                          trusted={PICKLE})  # fmt: skip
        if sent.response is None:
            raise _failed(sent)
        resp = sent.response
        mask_counts = masker.counts if masker is not None else {}
        if resp.status_code >= 300:
            content = await resp.aread()
            await resp.aclose()
            outcome = "rejected" if resp.status_code < 500 else "upstream_error"
            door.finish(
                ctx,
                sent,
                Usage(),
                outcome,
                http_status=resp.status_code,
                stream=True,
                mask_counts=mask_counts,
            )
            return Response(content, status_code=resp.status_code, headers={CALL_HEADER: ctx.call_id},
                            media_type=resp.headers.get("content-type", "application/json"))  # fmt: skip
        level = door.record_level(ctx)
        r = Relay(masker, keep_usage=keep_usage, started=ctx.started)

        async def lines() -> AsyncIterator[str]:
            outcome = "client_closed"
            try:
                async for line in resp.aiter_lines():
                    for out in r.feed_line(line):
                        yield out
                for out in r.finish():
                    yield out
                outcome = outcome_of(r.finish_reason, r.refusal, r.raw, r.tool_calls, original)
            except httpx.TimeoutException:
                outcome = "timeout"
            except httpx.HTTPError:
                outcome = "upstream_error"
            finally:
                with anyio.CancelScope(shield=True):
                    await resp.aclose()
                door.release(ctx)
                door.streams -= 1
                saved = None
                if level == "masked":
                    saved = (level, body, {"content": r.raw})
                elif level == "full":
                    text = masker.unmask_text(r.raw) if masker is not None else r.raw
                    saved = (level, original, {"content": text})
                door.finish(ctx, sent, r.usage, outcome, http_status=200, stream=True, ttft_ms=r.ttft_ms,
                            mask_counts=mask_counts, body=saved)  # fmt: skip

        handed_over = True
        return StreamingResponse(lines(), media_type="text/event-stream",
                                 headers={CALL_HEADER: ctx.call_id, "cache-control": "no-store"})  # fmt: skip
    finally:
        if not handed_over:
            door.release(ctx)
            door.streams -= 1
