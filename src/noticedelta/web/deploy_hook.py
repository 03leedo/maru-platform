"""배포 신호. POST /api/deploy-hook

GitHub Actions가 main의 테스트를 통과한 뒤 부른다. 몸은 {"sha": 커밋, "at": 유닉스 초}이고,
X-Deploy-Signature: sha256=<몸의 HMAC-SHA256>으로 서명한다(열쇠는 NOTICEDELTA_DEPLOY_SECRET).

이 엔드포인트는 신호 파일에 커밋 id를 적기만 한다. 배포는 그 파일을 지켜보는 root의 systemd 유닛
(deploy/systemd/noticedelta-deploy.path)이 deploy/autodeploy.sh로 한다. 그래서 열쇠가 새어도
할 수 있는 일은 이미 origin/main에 있는 커밋을 다시 배포하는 것뿐이다(스크립트가 origin/main만 본다).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

PATH = "/api/deploy-hook"
SKEW = 300  # 초. 이보다 오래된 요청은 다시 보낸 것으로 본다
SHA = re.compile(r"[0-9a-f]{40}")
MAX_BODY = 1024


def _no_constant(name: str):
    raise ValueError(f"{name}는 받지 않는다")


def _refuse(status: int, why: str) -> JSONResponse:
    return JSONResponse({"error": why}, status_code=status, headers={"cache-control": "no-store"})


def attach(
    app: FastAPI, *, secret: str | None, trigger: Path, clock: Callable[[], datetime]
) -> None:
    """secret이 없으면 엔드포인트를 열지 않는다(404)."""
    if not secret:
        return
    key = secret.encode()

    @app.post(PATH)
    async def deploy_hook(request: Request):
        # 서명을 보기 전이라 누구나 부를 수 있다. 몸을 다 읽기 전에 크기를 자른다
        try:
            declared = int(request.headers.get("content-length") or 0)
        except ValueError:
            return _refuse(400, "content-length")
        if declared > MAX_BODY:
            return _refuse(413, "너무 크다")
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY:
                return _refuse(413, "너무 크다")
        sent = request.headers.get("x-deploy-signature", "")
        want = "sha256=" + hmac.new(key, raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sent.encode(), want.encode()):
            return _refuse(401, "서명이 맞지 않는다")
        try:
            body = json.loads(raw, parse_constant=_no_constant)
            at = int(body["at"])
            sha = body["sha"]
        except (ValueError, KeyError, TypeError, OverflowError):
            return _refuse(400, "몸은 {sha, at}")
        if abs(clock().timestamp() - at) > SKEW:
            return _refuse(401, "오래된 요청")
        if not isinstance(sha, str) or not SHA.fullmatch(sha):
            return _refuse(400, "sha는 40자리 커밋 id")
        trigger.parent.mkdir(parents=True, exist_ok=True)
        tmp = trigger.with_name(trigger.name + ".tmp")
        tmp.write_text(f"{sha} {at}\n", encoding="utf-8")
        tmp.replace(trigger)  # 지켜보는 유닛이 반쯤 쓴 파일을 보지 않게
        return JSONResponse({"queued": sha}, status_code=202, headers={"cache-control": "no-store"})
