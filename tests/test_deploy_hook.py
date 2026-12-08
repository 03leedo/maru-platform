"""배포 신호(POST /api/deploy-hook). GitHub Actions가 서명해 부르면 신호 파일만 남긴다(배포는 root 유닛이)."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from noticedelta.web import deploy_hook

SECRET = "s" * 40
NOW = datetime(2026, 12, 8, 9, tzinfo=UTC)
SHA = "a" * 40


def client(tmp_path, secret: str | None = SECRET) -> tuple[TestClient, object]:
    app = FastAPI()
    trigger = tmp_path / "deploy-request"
    deploy_hook.attach(app, secret=secret, trigger=trigger, clock=lambda: NOW)
    return TestClient(app), trigger


def signed(body: dict, secret: str = SECRET) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"x-deploy-signature": f"sha256={sig}", "content-type": "application/json"}


def post(c: TestClient, raw: bytes, headers: dict):
    return c.post("/api/deploy-hook", content=raw, headers=headers)


def test_off_without_secret(tmp_path):
    c, trigger = client(tmp_path, secret=None)
    raw, h = signed({"sha": SHA, "at": int(NOW.timestamp())})
    assert post(c, raw, h).status_code == 404
    assert not trigger.exists()


def test_signed_request_leaves_the_signal(tmp_path):
    c, trigger = client(tmp_path)
    raw, h = signed({"sha": SHA, "at": int(NOW.timestamp())})
    r = post(c, raw, h)
    assert r.status_code == 202
    assert trigger.read_text(encoding="utf-8").split()[0] == SHA


@pytest.mark.parametrize(
    "secret, header",
    [("wrong" * 8, None), (SECRET, "sha256=" + "0" * 64), (SECRET, "")],
)
def test_bad_signature_is_refused(tmp_path, secret, header):
    c, trigger = client(tmp_path)
    raw, h = signed({"sha": SHA, "at": int(NOW.timestamp())}, secret=secret)
    if header is not None:
        h["x-deploy-signature"] = header
    assert post(c, raw, h).status_code == 401
    assert not trigger.exists()


def test_stale_request_is_refused(tmp_path):
    # 서명이 맞아도 오래된 요청을 다시 보낸 것이면 받지 않는다
    c, trigger = client(tmp_path)
    raw, h = signed({"sha": SHA, "at": int(NOW.timestamp()) - 600})
    assert post(c, raw, h).status_code == 401
    assert not trigger.exists()


@pytest.mark.parametrize("sha", ["main", "a" * 39, "../../etc", 12])
def test_only_a_commit_id_is_written(tmp_path, sha):
    c, trigger = client(tmp_path)
    raw, h = signed({"sha": sha, "at": int(NOW.timestamp())})
    assert post(c, raw, h).status_code == 400
    assert not trigger.exists()


def test_create_app_opens_the_hook_only_with_a_secret(tmp_path):
    from sqlalchemy.orm import sessionmaker

    from noticedelta import vault
    from noticedelta.db import make_engine, models
    from noticedelta.web.app import create_app

    engine = make_engine(f"sqlite:///{tmp_path / 'w.db'}")
    models.Base.metadata.create_all(engine)
    kw = dict(now=lambda: NOW, cipher=vault.Cipher(vault.Cipher.new_key()), snapshots=tmp_path)
    off = TestClient(create_app(sessionmaker(engine), **kw))
    raw, h = signed({"sha": SHA, "at": int(NOW.timestamp())})
    assert off.post("/api/deploy-hook", content=raw, headers=h).status_code in (404, 405)
    trigger = tmp_path / "req"
    on = TestClient(
        create_app(sessionmaker(engine), deploy_secret=SECRET, deploy_trigger=trigger, **kw)
    )
    assert on.post("/api/deploy-hook", content=raw, headers=h).status_code == 202
    assert trigger.exists()


def test_big_body_is_refused_before_reading(tmp_path):
    c, trigger = client(tmp_path)
    r = c.post(
        "/api/deploy-hook", content=b"x" * 5000, headers={"content-type": "application/json"}
    )
    assert r.status_code == 413
    assert not trigger.exists()


def test_infinite_time_is_a_bad_request_not_a_crash(tmp_path):
    c, trigger = client(tmp_path)
    raw = b'{"sha": "' + SHA.encode() + b'", "at": Infinity}'
    sig = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    r = c.post("/api/deploy-hook", content=raw,
               headers={"x-deploy-signature": f"sha256={sig}", "content-type": "application/json"})  # fmt: skip
    assert r.status_code == 400
    assert not trigger.exists()
