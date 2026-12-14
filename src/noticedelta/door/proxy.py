"""OpenAI 호환 통로 (설계 3·5장).

    POST /v1/chat/completions   채팅(스트리밍은 door/stream.py)
    POST /v1/embeddings         그대로 넘기고 기록만. 가리지 않는다: 세션마다 가명이 달라지면 벡터 검색이 깨진다
    GET  /v1/models             별칭과 등록 모델
    POST /v1/<플랫폼>/calls/{id}/discard   "결과를 안 씀" 표시
    POST /v1/<플랫폼>/forget               {"user": 사람 id} → 그 사람의 기록에서 user_ref를 비우고 본문을 지운다

모두 앱 비밀 키(Authorization: Bearer mk_...)로 부른다. 공개 키(mp_)는 받지 않는다.
머리 값(Session·User·Step·Prompt)에 한글을 쓰려면 퍼센트 인코딩한다(예: 초안 → %EC%B4%88%EC%95%88).

요청 하나의 길: 키 → 키마다 분당 한도 → 앱의 켠 판 → 민감도 → 머리 → 본문 → 별칭 풀기 → 앱 동시 한도
→ 예산 → 가리기 → 업스트림(재시도·대체) → 되돌리기 → 사용량·금액·끝난 방식 → 기록(큐) → 답.
마루가 내는 오류는 OpenAI 모양({"error": {"message", "type", "code"}})이고, 업스트림 오류는 그대로 넘긴다.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import unquote

import anyio
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from noticedelta.door import app_secrets, keys, otel, record, verify
from noticedelta.door.apps import DoorApp, load
from noticedelta.door.budget import Blocked, Spend
from noticedelta.door.mask import Masker, mask_messages, unmask_value
from noticedelta.door.names import MaskBlocked, Person, Pseudonyms, parse_people
from noticedelta.door.spec import HEADER, PICKLE, Target, UnknownModel, aliases, registered, targets
from noticedelta.door.upstream import Endpoint, MissingSecret, Sent, endpoint, send, system_resolve
from noticedelta.door.usage import Usage, cost_krw, estimate_input_tokens, fingerprint, read_usage
from noticedelta.events import new_ulid
from noticedelta.llm.openai_compat import PICKLE_BASE_URL
from noticedelta.quality import EVAL_MODE
from noticedelta.vault import Cipher
from noticedelta.web.brand import PLATFORM_LATIN
from noticedelta.web.dashboard_api import Limiter
from noticedelta.web.mcp_http import bearer

MAX_BODY = 1_000_000
HEADER_LIMITS = {"Session": 128, "User": 256, "Step": 64, "Prompt": 100}
MAX_NAMES_HEADER = 4096
OWN = f"/v1/{PLATFORM_LATIN.lower()}"
log = logging.getLogger(__name__)
CALL_HEADER = f"{HEADER}Call"
ERROR_TYPES = {400: "invalid_request_error", 401: "authentication_error", 403: "permission_error",
               404: "invalid_request_error", 413: "invalid_request_error", 422: "invalid_request_error",
               429: "rate_limit_error", 502: "api_error", 504: "api_error"}  # fmt: skip


@dataclass
class DoorConfig:
    transport: httpx.AsyncBaseTransport | None = None  # 시험이 가짜 업스트림을 꽂는다
    export_transport: httpx.BaseTransport | None = None  # 시험이 가짜 OTLP 받는 쪽을 꽂는다
    resolve: Callable[[str], list[str]] = system_resolve
    pickle_key: str = ""
    pickle_base: str = PICKLE_BASE_URL
    door_daily_tokens: int = 300_000  # 플랫폼 무료 모델, 문 전체 하루
    key_rate: int = 120  # 키마다 1분에
    app_concurrency: int = 8
    max_streams: int = 32
    queue_cap: int = 10_000
    writer_thread: bool = True
    eval_autorun: bool = True  # 시험을 서버 이벤트 루프에서 바로 돈다(시험 코드는 끄고 직접 돈다)

    @classmethod
    def from_env(cls) -> DoorConfig:
        return cls(pickle_key=os.environ.get("PICKLE_API_KEY", ""),
                   pickle_base=os.environ.get("PICKLE_BASE_URL") or PICKLE_BASE_URL,
                   door_daily_tokens=int(os.environ.get("NOTICEDELTA_DOOR_DAILY_TOKENS") or 300_000))  # fmt: skip


class Fail(Exception):
    def __init__(self, status: int, code: str, message: str, outcome: str | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.outcome = status, code, message, outcome


def oai_error(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    body = {
        "error": {"message": message, "type": ERROR_TYPES.get(status, "api_error"), "code": code}
    }
    return JSONResponse(body, status_code=status, headers=headers)


@dataclass
class Ctx:
    """요청 하나의 앱·키·머리 값."""

    key_id: str
    app: DoorApp
    salt: bytes
    people: list[Person]
    call_id: str
    started: float
    at: datetime
    session: str | None = None
    user_ref: str | None = None
    step: str | None = None
    prompt_name: str | None = None
    alias: str | None = None
    fingerprint: str | None = None
    extra: dict = field(default_factory=dict)

    def call(self, outcome: str, **kw: Any) -> record.Call:
        return record.Call(id=self.call_id, app_id=self.app.app_id, app_version=self.app.version,
                           created_at=self.at, outcome=outcome, session=self.session, user_ref=self.user_ref,
                           step=self.step, prompt_name=self.prompt_name, prompt_fingerprint=self.fingerprint,
                           alias=self.alias, elapsed_ms=int((time.monotonic() - self.started) * 1000),
                           retention_days=self.app.llm.retention_days, **kw)  # fmt: skip


@dataclass
class Done:
    """시험 호출 하나의 결과: 기록한 호출과 (성공했으면) 가린 것을 되돌린 답."""

    call: record.Call
    answer: dict | None


def _merge_people(*groups: list[Person]) -> list[Person]:
    out: dict[str, list[str]] = {}
    for group in groups:
        for p in group:
            out.setdefault(p.full, [])
            out[p.full] += [a for a in p.aliases if a not in out[p.full]]
    return [Person(full, tuple(a)) for full, a in out.items()]


def _names_header(raw: str) -> list[Person]:
    if len(raw) > MAX_NAMES_HEADER:
        raise ValueError(f"{HEADER}Names는 {MAX_NAMES_HEADER}바이트까지다")
    try:
        data = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except (binascii.Error, ValueError, UnicodeDecodeError) as e:
        raise ValueError(f"{HEADER}Names는 base64url로 감싼 JSON 목록이다") from e
    return parse_people(data)


def _text(messages: list) -> str:
    return json.dumps(messages, ensure_ascii=False)


def classify(data: dict, body: dict) -> str:
    choices = data.get("choices") if isinstance(data, dict) else None
    if not choices or not isinstance(choices, list) or not isinstance(choices[0], dict):
        return "empty"
    choice = choices[0]
    msg = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    return outcome_of(
        choice.get("finish_reason"),
        msg.get("refusal"),
        msg.get("content"),
        bool(msg.get("tool_calls")),
        body,
    )


def outcome_of(finish: Any, refusal: Any, content: Any, tools: bool, body: dict) -> str:
    """끝난 방식(설계 8.1). 스트림도 같은 규칙을 쓴다."""
    if finish == "length":
        return "length"
    if refusal:
        return "refusal"
    if not content and not tools:
        return "empty"
    kind = (
        (body.get("response_format") or {}).get("type")
        if isinstance(body.get("response_format"), dict)
        else None
    )
    if kind in ("json_schema", "json_object") and not tools:
        try:
            json.loads(content)
        except (TypeError, ValueError):
            return "invalid_json"
    return "ok"


class Door:
    def __init__(
        self,
        factory: Callable[[], Session],
        cipher: Cipher,
        cfg: DoorConfig,
        *,
        clock: Callable[[], datetime],
    ):
        self.factory = factory
        self.cipher = cipher
        self.cfg = cfg
        self.clock = clock
        self.writer = record.Writer(factory, cap=cfg.queue_cap, autostart=cfg.writer_thread)
        self.spend = Spend(factory, door_daily_tokens=cfg.door_daily_tokens, clock=clock)
        self.client = httpx.AsyncClient(transport=cfg.transport, follow_redirects=False)
        self.exporter = otel.Exporter(
            cfg.export_transport, resolve=cfg.resolve, autostart=cfg.writer_thread
        )
        self._export_headers: dict[tuple[str, str], tuple[float, dict]] = {}
        self.key_limits = Limiter(cfg.key_rate)
        self.bad_keys = Limiter(cfg.key_rate)  # 틀린 키는 보낸 주소마다
        # 자리: 앱마다·스트림마다 {호출 id: 잡은 시각}. 스트림이 시작되기 전에 클라이언트가 끊으면 생성기의
        # finally가 돌지 않아 자리가 남는다 — STALE_S가 지난 자리는 다음에 잡을 때 저절로 푼다.
        self.running: dict[str, dict[str, float]] = {}
        self.streams: dict[str, float] = {}
        self.now: Callable[[], float] = time.monotonic
        self._limit_logged: dict[str, int] = {}

    # --- 신원 ---

    def _lookup(self, token: str) -> tuple[str, str, DoorApp | None, bytes, list[Person]] | None:
        with self.factory() as s:
            row = keys.resolve(s, token, at=self.clock())
            if row is None:
                return None
            app = load(s, row.app_id)
            salt = app_secrets.user_salt(s, self.cipher, row.app_id, at=self.clock())
            people = parse_people(app_secrets.get_names(s, self.cipher, row.app_id)) if app else []
            s.commit()
            return row.id, row.kind, app, salt, people

    async def identify(self, request: Request) -> Ctx:
        token = bearer(request.headers) or ""
        address = f"from:{request.client.host if request.client else '?'}"
        if token.startswith(keys.KINDS["publishable"]):
            raise Fail(
                401,
                "publishable_key",
                "공개 키로는 LLM을 부르지 않는다. 서버에서 비밀 키(mk_)로 부른다",
            )
        if self.bad_keys.full(address):
            raise Fail(429, "blocked_limit", "틀린 키가 너무 많다. 잠시 뒤에 다시 부른다")
        found = (
            await anyio.to_thread.run_sync(self._lookup, token)
            if token.startswith(keys.KINDS["secret"])
            else None
        )
        if found is None:
            self.bad_keys.hit(address)
            raise Fail(401, "invalid_api_key", "앱 비밀 키를 Authorization: Bearer mk_...로 준다")
        key_id, _, app, salt, people = found
        if app is None:
            raise Fail(403, "app_not_enabled", "켠 판이 없는 앱이다")
        ctx = Ctx(key_id=key_id, app=app, salt=salt, people=people, call_id=new_ulid(self.clock()),
                  started=time.monotonic(), at=self.clock())  # fmt: skip
        if self.key_limits.hit(key_id):
            minute = int(time.time() // 60)
            if self._limit_logged.get(key_id) != minute:  # 1분에 한 줄만 기록
                self._limit_logged[key_id] = minute
                self.record(ctx, ctx.call("blocked_limit", http_status=429))
            raise Fail(429, "blocked_limit", f"키마다 1분에 {self.cfg.key_rate}번까지다")
        if app.sensitivity == "sensitive":
            raise Fail(
                403,
                "sensitive_app",
                "민감 앱은 서버의 LLM 문을 쓰지 않는다(기관 안 러너 쪽 문은 다음 단계)",
            )
        return ctx

    def read_headers(self, request: Request, ctx: Ctx) -> list[Person]:
        values = {}
        for name, limit in HEADER_LIMITS.items():
            raw = request.headers.get(f"{HEADER}{name}")
            if raw is not None:
                raw = unquote(
                    raw
                )  # HTTP 머리는 한글을 못 싣는다: 퍼센트 인코딩(encodeURIComponent)으로 받는다
            if raw is not None and not 0 < len(raw) <= limit:
                raise Fail(400, "bad_header", f"{HEADER}{name}는 1~{limit}자다")
            values[name] = raw
        ctx.session, ctx.step, ctx.prompt_name = values["Session"], values["Step"], values["Prompt"]
        if values["User"]:
            ctx.user_ref = record.user_ref(ctx.salt, values["User"])
        raw = request.headers.get(f"{HEADER}Names")
        if raw is None:
            return []
        try:
            return _names_header(raw)
        except ValueError as e:
            raise Fail(400, "bad_header", str(e)) from e

    async def read_body(self, request: Request, need: str) -> dict:
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            raise Fail(413, "body_too_large", f"본문은 {MAX_BODY:,}바이트까지다")
        raw = await request.body()
        if len(raw) > MAX_BODY:
            raise Fail(413, "body_too_large", f"본문은 {MAX_BODY:,}바이트까지다")
        try:
            body = json.loads(raw)
        except ValueError as e:
            raise Fail(400, "invalid_request", "본문이 JSON이 아니다") from e
        if not isinstance(body, dict) or not isinstance(body.get("model"), str) or need not in body:
            raise Fail(400, "invalid_request", f"model(글)과 {need}가 있어야 한다")
        if need == "messages" and not isinstance(body["messages"], list):
            raise Fail(400, "invalid_request", "messages는 목록이다")
        return body

    async def read_body_any(self, request: Request) -> Any:
        raw = await request.body()
        if len(raw) > MAX_BODY:
            raise Fail(413, "body_too_large", f"본문은 {MAX_BODY:,}바이트까지다")
        try:
            return json.loads(raw or b"null")
        except ValueError as e:
            raise Fail(400, "invalid_request", "본문이 JSON이 아니다") from e

    # --- 보내기 전 ---

    def endpoints(self, ctx: Ctx, model: str) -> list[Endpoint]:
        try:
            wanted = targets(ctx.app.llm, model)
        except UnknownModel as e:
            raise Fail(404, "model_not_found", str(e)) from e
        out, missing = [], None
        for t in wanted:
            try:
                out.append(self._endpoint(ctx, t))
            except MissingSecret as e:
                missing = e
        if not out:
            raise Fail(502, "upstream_error", str(missing), outcome="upstream_error")
        return out

    def _endpoint(self, ctx: Ctx, t: Target) -> Endpoint:
        def secret(name: str) -> str | None:
            with self.factory() as s:
                return app_secrets.get(s, self.cipher, ctx.app.app_id, name)

        return endpoint(
            ctx.app.llm,
            t,
            secret=secret,
            pickle_key=self.cfg.pickle_key,
            pickle_base=self.cfg.pickle_base,
        )

    def check_budget(self, ctx: Ctx, ep: Endpoint, body: dict) -> None:
        tokens = estimate_input_tokens(body)
        try:
            self.spend.check(ctx.app.app_id, ctx.app.llm.budget, ep.target, step=ctx.step, session=ctx.session,
                             estimate_tokens=tokens, estimate_krw=cost_krw(Usage(input=tokens), ep.price))  # fmt: skip
        except Blocked as e:
            raise Fail(429, "blocked_budget", f"{e} ({e.reason})", outcome="blocked_budget") from e

    def masker(self, ctx: Ctx, header_people: list[Person], messages: list) -> Masker | None:
        spec = ctx.app.llm.mask
        people = _merge_people(ctx.people, header_people) if spec.names else []
        pseudo = None
        if people:
            seed = ctx.salt + (ctx.session or ctx.call_id).encode("utf-8")
            pseudo = Pseudonyms(people, seed=seed, avoid=_text(messages))
        m = Masker(pseudo, spec.patterns)
        return m if m.active else None

    def record_level(self, ctx: Ctx) -> str:
        level = ctx.app.llm.record
        if level == "full" and ctx.app.sensitivity != "public":
            return "masked"  # 정의 검사가 막지만, 여기서도 한 번 더
        return level

    STALE_S = 900  # 가장 긴 읽기 한도(300초)보다 넉넉히

    def _prune(self, slots: dict[str, float]) -> None:
        old = self.now() - self.STALE_S
        for k in [k for k, at in slots.items() if at < old]:
            del slots[k]

    def open_streams(self) -> int:
        self._prune(self.streams)
        return len(self.streams)

    def acquire(self, ctx: Ctx, *, stream: bool = False) -> None:
        mine = self.running.setdefault(ctx.app.app_id, {})
        self._prune(mine)
        if len(mine) >= self.cfg.app_concurrency:
            raise Fail(
                429,
                "blocked_limit",
                f"앱마다 동시에 {self.cfg.app_concurrency}개까지다",
                outcome="blocked_limit",
            )
        if stream and self.open_streams() >= self.cfg.max_streams:
            raise Fail(
                429,
                "blocked_limit",
                f"동시 스트림은 {self.cfg.max_streams}개까지다",
                outcome="blocked_limit",
            )
        mine[ctx.call_id] = self.now()
        if stream:
            self.streams[ctx.call_id] = self.now()

    def release(self, ctx: Ctx) -> None:
        self.running.get(ctx.app.app_id, {}).pop(ctx.call_id, None)
        self.streams.pop(ctx.call_id, None)

    def finish(self, ctx: Ctx, sent: Sent, usage: Usage, outcome: str, **kw: Any) -> record.Call:
        ep = sent.endpoint
        cost = cost_krw(usage, ep.price)
        self.spend.add(ctx.app.app_id, ep.target, tokens=usage.total, krw=cost, session=ctx.session)
        call = ctx.call(outcome, upstream=ep.target.upstream, model=ep.target.model, input_tokens=usage.input,
                        cached_input_tokens=usage.cached_input, cache_write_tokens=usage.cache_write,
                        output_tokens=usage.output, reasoning_tokens=usage.reasoning, cost_krw=cost,
                        fallback_from=",".join(sent.fallback_from)[:200] or None, dropped_params=sent.dropped,
                        **kw)  # fmt: skip
        self.record(ctx, call)
        return call

    # --- 시험 호출(1단계 품질 시험) ---

    def _app_parts(
        self, app_id: str, version: int | None = None
    ) -> tuple[DoorApp | None, bytes, list[Person]]:
        with self.factory() as s:
            app = load(s, app_id, version)
            salt = app_secrets.user_salt(s, self.cipher, app_id, at=self.clock())
            people = parse_people(app_secrets.get_names(s, self.cipher, app_id)) if app else []
            s.commit()
            return app, salt, people

    async def complete(self, app_id: str, body: dict, model: str, *, session: str, step: str,
                       mode: str = EVAL_MODE, version: int | None = None) -> Done:  # fmt: skip
        """HTTP 없이 문의 길을 지나 채팅을 한 번 부른다(가리기·예산·기록이 같다).

        대상은 model의 첫 대상 하나다. 시험은 그 대상을 재므로 대체 모델로 넘기지 않는다.
        실패도 기록하고 Done(call, None)을 돌려준다(예외를 던지지 않는다).
        version을 주면 켜지 않은 판(시험을 기다리는 판)의 설정으로 부른다."""
        app, salt, people = await anyio.to_thread.run_sync(self._app_parts, app_id, version)
        if app is None or app.sensitivity == "sensitive":
            raise ValueError("LLM 문을 쓰는 켠 앱이 아니다(민감 앱은 시험하지 않는다)")
        ctx = Ctx(key_id=mode, app=app, salt=salt, people=people, call_id=new_ulid(self.clock()),
                  started=time.monotonic(), at=self.clock(), session=session, step=step, alias=model[:100],
                  fingerprint=fingerprint(body))  # fmt: skip
        body = {**body, "model": model}
        body.pop("stream", None)
        masker = None
        try:
            try:
                first = targets(app.llm, model)[0]
            except UnknownModel as e:
                raise Fail(404, "model_not_found", str(e), outcome="rejected") from e
            try:
                ep = await anyio.to_thread.run_sync(self._endpoint, ctx, first)
            except MissingSecret as e:
                raise Fail(502, "upstream_error", str(e), outcome="upstream_error") from e
            self.acquire(ctx)
            try:
                await anyio.to_thread.run_sync(self.check_budget, ctx, ep, body)
                original, sending = body, body
                try:
                    masker = self.masker(ctx, [], body["messages"])
                    if masker is not None:
                        sending = {**body, "messages": mask_messages(masker, body["messages"])}
                except MaskBlocked as e:
                    raise Fail(422, "blocked_mask", str(e), outcome="blocked_mask") from e
                sent = await send(self.client, [ep], "/chat/completions", sending,
                                  resolve=self.cfg.resolve, stream=False, trusted={PICKLE})  # fmt: skip
            finally:
                self.release(ctx)
        except Fail as e:
            mask = masker.counts if masker is not None else {}
            call = ctx.call(
                e.outcome or "rejected", http_status=e.status, mask_counts=mask, mode=mode
            )
            self.record(ctx, call)
            return Done(call, None)
        mask = masker.counts if masker is not None else {}
        if sent.response is None:
            failed = _failed(sent)
            call = ctx.call(failed.outcome or "upstream_error", http_status=failed.status, mode=mode,
                            upstream=ep.target.upstream, model=ep.target.model, mask_counts=mask)  # fmt: skip
            self.record(ctx, call)
            return Done(call, None)
        resp = sent.response
        if resp.status_code >= 300:
            outcome = "rejected" if resp.status_code < 500 else "upstream_error"
            call = self.finish(ctx, sent, Usage(), outcome, http_status=resp.status_code, mask_counts=mask,
                               mode=mode)  # fmt: skip
            return Done(call, None)
        try:
            data = resp.json()
        except ValueError:
            call = self.finish(
                ctx, sent, Usage(), "upstream_error", http_status=resp.status_code, mode=mode
            )
            return Done(call, None)
        answer = unmask_value(masker, data) if masker is not None else data
        level = self.record_level(ctx)
        saved = None
        if level == "masked":
            saved = (level, sending, data)
        elif level == "full":
            saved = (level, original, answer)
        call = self.finish(ctx, sent, read_usage(data), classify(answer, original), http_status=resp.status_code,
                           mask_counts=mask, body=saved, mode=mode)  # fmt: skip
        return Done(call, answer)

    HEADERS_TTL_S = 60

    def headers_for(self, app_id: str, key: str | None) -> dict[str, str]:
        """OTLP 머리 비밀값을 1분 동안 기억한다(호출마다 DB를 읽지 않게)."""
        if key is None:
            return {}
        hit = self._export_headers.get((app_id, key))
        if hit and time.monotonic() - hit[0] < self.HEADERS_TTL_S:
            return hit[1]
        with self.factory() as s:
            value = app_secrets.get(s, self.cipher, app_id, key)
        parsed = otel.parse_headers(value or "")
        self._export_headers[(app_id, key)] = (time.monotonic(), parsed)
        return parsed

    def record(self, ctx: Ctx, call: record.Call) -> None:
        """기록 큐에 넣고, 앱이 OpenTelemetry 내보내기를 켰으면 span도 넣는다. 둘 다 호출을 막지 않는다."""
        self.writer.put(call)
        otlp = ctx.app.llm.export.otlp if ctx.app.llm.export else None
        if otlp is None or call.mode == EVAL_MODE:  # 시험 호출은 앱의 추적 도구로 내보내지 않는다
            return
        try:
            headers = self.headers_for(ctx.app.app_id, otlp.headers_key)
            item = otel.span(call, bodies=otlp.bodies, operation=ctx.extra.get("operation", "chat"))
            self.exporter.put(ctx.app.app_id, otlp.endpoint, headers, item)
        except Exception:
            log.exception("OTLP span을 만들지 못함")


def _failed(sent: Sent) -> Fail:
    if sent.error == "timeout":
        return Fail(504, "timeout", "업스트림이 시간 안에 답하지 않았다", outcome="timeout")
    return Fail(502, "upstream_error", "업스트림에 닿지 못했다", outcome="upstream_error")


def attach(app: FastAPI, factory: Callable[[], Session], cipher: Cipher, cfg: DoorConfig, *,
           clock: Callable[[], datetime]) -> Door:  # fmt: skip
    door = Door(factory, cipher, cfg, clock=clock)
    app.state.door = door

    async def guarded(request: Request, run: Callable[[Ctx], Any]) -> Response:
        ctx: Ctx | None = None
        try:
            ctx = await door.identify(request)
            return await run(ctx)
        except Fail as e:
            headers = None
            if ctx is not None and e.outcome is not None:
                door.record(
                    ctx,
                    ctx.call(
                        e.outcome, http_status=e.status, mask_counts=ctx.extra.get("mask", {})
                    ),
                )
                headers = {CALL_HEADER: ctx.call_id}
            return oai_error(e.status, e.code, e.message, headers)

    async def proxied(ctx: Ctx, request: Request, *, path: str, need: str) -> Response:
        header_people = door.read_headers(request, ctx)
        body = await door.read_body(request, need)
        ctx.alias = body["model"][:100]
        if need != "messages":
            ctx.extra["operation"] = "embeddings"
        eps = await anyio.to_thread.run_sync(
            door.endpoints, ctx, body["model"]
        )  # 비밀값을 DB에서 읽는다
        if need == "messages":
            ctx.fingerprint = fingerprint(body)
            if body.get("stream"):
                from noticedelta.door import stream  # 스트리밍은 따로(Task 9)

                return await stream.relay(door, ctx, request, eps, body, header_people)
        door.acquire(ctx)
        try:
            await anyio.to_thread.run_sync(
                door.check_budget, ctx, eps[0], body
            )  # 합계를 DB에서 읽을 수 있다
            original = body
            masker = None
            if need == "messages":
                try:
                    masker = door.masker(ctx, header_people, body["messages"])
                    if masker is not None:
                        body = {**body, "messages": mask_messages(masker, body["messages"])}
                        ctx.extra["mask"] = masker.counts
                except MaskBlocked as e:
                    raise Fail(422, "blocked_mask", str(e), outcome="blocked_mask") from e
            sent = await send(
                door.client, eps, path, body, resolve=cfg.resolve, stream=False, trusted={PICKLE}
            )
        finally:
            door.release(ctx)
        if sent.response is None:
            raise _failed(sent)
        resp = sent.response
        mask_counts = masker.counts if masker is not None else {}
        if resp.status_code >= 300:
            outcome = "rejected" if resp.status_code < 500 else "upstream_error"
            door.finish(
                ctx, sent, Usage(), outcome, http_status=resp.status_code, mask_counts=mask_counts
            )
            return Response(resp.content, status_code=resp.status_code, headers={CALL_HEADER: ctx.call_id},
                            media_type=resp.headers.get("content-type", "application/json"))  # fmt: skip
        try:
            data = resp.json()
        except ValueError as e:
            door.finish(ctx, sent, Usage(), "upstream_error", http_status=resp.status_code)
            raise Fail(502, "upstream_error", "업스트림 답이 JSON이 아니다") from e
        answer = unmask_value(masker, data) if masker is not None else data
        outcome = classify(answer, original) if need == "messages" else "ok"
        level = door.record_level(ctx)
        saved = None
        if level == "masked":
            saved = (level, body, data)
        elif level == "full":
            saved = (level, original, answer)
        door.finish(ctx, sent, read_usage(data), outcome, http_status=resp.status_code, mask_counts=mask_counts,
                    body=saved)  # fmt: skip
        return JSONResponse(
            answer, status_code=resp.status_code, headers={CALL_HEADER: ctx.call_id}
        )

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        return await guarded(
            request, lambda ctx: proxied(ctx, request, path="/chat/completions", need="messages")
        )

    @app.post("/v1/embeddings")
    async def embeddings(request: Request):
        return await guarded(
            request, lambda ctx: proxied(ctx, request, path="/embeddings", need="input")
        )

    @app.post("/v1/traces")
    async def traces(request: Request):
        from noticedelta.door import side  # 옆에서 기록 모드(OpenTelemetry 받기)

        return await guarded(request, lambda ctx: side.receive(door, ctx, request))

    @app.get("/v1/models")
    async def models(request: Request):
        async def run(ctx: Ctx) -> Response:
            ids = list(aliases(ctx.app.llm)) + [str(t) for t in registered(ctx.app.llm)]
            data = [
                {"id": i, "object": "model", "owned_by": PLATFORM_LATIN.lower()}
                for i in dict.fromkeys(ids)
            ]
            return JSONResponse({"object": "list", "data": data})

        return await guarded(request, run)

    @app.post(OWN + "/calls/{call_id}/discard")
    async def discard(request: Request, call_id: str):
        async def run(ctx: Ctx) -> Response:
            def go() -> bool:
                door.writer.flush()
                with factory() as s:
                    ok = record.discard(s, ctx.app.app_id, call_id)
                    s.commit()
                    return ok

            if not await anyio.to_thread.run_sync(go):
                raise Fail(404, "not_found", "이 앱의 호출 기록이 아니다")
            return JSONResponse({"ok": True})

        return await guarded(request, run)

    @app.post(OWN + "/forget")
    async def forget(request: Request):
        async def run(ctx: Ctx) -> Response:
            got = await door.read_body_any(request)
            user = got.get("user") if isinstance(got, dict) else None
            if not isinstance(user, str) or not 0 < len(user) <= HEADER_LIMITS["User"]:
                raise Fail(400, "invalid_request", '{"user": 사람 id}를 준다')
            ref = record.user_ref(ctx.salt, user)

            def go() -> int:
                door.writer.flush()
                with factory() as s:
                    n = record.forget(s, ctx.app.app_id, ref)
                    s.commit()
                    return n

            return JSONResponse({"forgotten": await anyio.to_thread.run_sync(go)})

        return await guarded(request, run)

    @app.post(OWN + "/verify")
    async def verify_text(request: Request):
        async def run(ctx: Ctx) -> Response:
            got = await door.read_body_any(request)
            try:
                text, evidence, sentences = verify.parse_request(got)
            except verify.BadInput as e:
                raise Fail(400, "invalid_request", str(e)) from e
            names = [n for p in ctx.people for n in (p.full, *p.aliases)]
            out = await anyio.to_thread.run_sync(
                lambda: verify.verify(text, evidence, sentences=sentences, names=names)
            )
            return JSONResponse(out)

        return await guarded(request, run)

    return door
