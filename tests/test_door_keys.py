"""LLM 문 0단계 (가) Task 2: 앱 키와 앱 비밀값 (설계 4.3)."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from conftest import sqlite_engine
from sqlalchemy.orm import Session

from noticedelta.db import models
from noticedelta.db.models import AppKeyRow, AppNamesRow, AppSecretRow
from noticedelta.door import app_secrets, keys
from noticedelta.vault import Cipher

AT = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)  # KST 18시
APP = "ribbon-agent"
OWNER = "p-owner"


@pytest.fixture
def session():
    engine = sqlite_engine()
    models.Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture
def cipher():
    return Cipher(Cipher.new_key())


def test_issue_returns_raw_once_and_stores_hash(session):
    row, raw = keys.issue(session, APP, "서버", by=OWNER, at=AT)
    assert raw.startswith("mk_") and len(raw) > 30
    assert row.token_hash != raw and raw not in row.token_hash and row.prefix == raw[:8]
    assert row.kind == "secret" and row.label == "서버"
    got = keys.resolve(session, raw, at=AT)
    assert got is not None and got.id == row.id
    assert keys.resolve(session, raw + "x", at=AT) is None


def test_publishable_prefix_and_revoked_key_fails(session):
    _, raw = keys.issue(session, APP, "웹", kind="publishable", by=OWNER, at=AT)
    assert raw.startswith("mp_")
    row, raw2 = keys.issue(session, APP, "서버", by=OWNER, at=AT)
    assert not keys.revoke(session, "other-app", row.id, at=AT)
    assert keys.revoke(session, APP, row.id, at=AT)
    assert keys.resolve(session, raw2, at=AT) is None
    assert [k.label for k in keys.of_app(session, APP)] == ["웹", "서버"]


def test_bad_kind_refused(session):
    with pytest.raises(ValueError):
        keys.issue(session, APP, "x", kind="admin", by=OWNER, at=AT)


def test_last_used_updates_once_per_kst_day(session):
    row, raw = keys.issue(session, APP, "서버", by=OWNER, at=AT)
    keys.resolve(session, raw, at=AT)
    first = row.last_used_at
    assert first is not None
    keys.resolve(session, raw, at=AT + timedelta(hours=5))  # KST 23시, 같은 날
    assert row.last_used_at == first
    keys.resolve(session, raw, at=AT + timedelta(hours=7))  # KST 다음 날 1시
    assert row.last_used_at != first


def test_secret_roundtrip_never_lists_value(session, cipher):
    app_secrets.put(session, cipher, APP, "elice-luna", "sk-test-1", by=OWNER, at=AT)
    assert app_secrets.get(session, cipher, APP, "elice-luna") == "sk-test-1"
    assert app_secrets.get(session, cipher, APP, "nope") is None
    listed = app_secrets.listed(session, APP)
    assert [x["name"] for x in listed] == ["elice-luna"]
    assert "sk-test-1" not in json.dumps(listed, default=str)
    assert session.get(AppSecretRow, (APP, "elice-luna")).ciphertext != "sk-test-1"
    app_secrets.put(session, cipher, APP, "elice-luna", "sk-test-2", by=OWNER, at=AT)
    assert app_secrets.get(session, cipher, APP, "elice-luna") == "sk-test-2"
    assert app_secrets.delete(session, APP, "elice-luna")
    assert not app_secrets.delete(session, APP, "elice-luna")


def test_secret_name_rules(session, cipher):
    with pytest.raises(ValueError):
        app_secrets.put(session, cipher, APP, "~user-salt", "x", by=OWNER, at=AT)
    with pytest.raises(ValueError):
        app_secrets.put(session, cipher, APP, "Bad Name", "x", by=OWNER, at=AT)
    with pytest.raises(ValueError):
        app_secrets.put(session, cipher, APP, "ok", "", by=OWNER, at=AT)


def test_user_salt_is_stable_and_hidden(session, cipher):
    a = app_secrets.user_salt(session, cipher, APP, at=AT)
    b = app_secrets.user_salt(session, cipher, APP, at=AT)
    assert a == b and len(a) == 32
    assert app_secrets.listed(session, APP) == []
    assert app_secrets.user_salt(session, cipher, "other", at=AT) != a


def test_names_roundtrip_encrypted(session, cipher):
    people = [{"full": "김민준", "aliases": ["민준이"]}, {"full": "이지수"}]
    app_secrets.put_names(session, cipher, APP, people, by=OWNER, at=AT)
    assert app_secrets.get_names(session, cipher, APP) == people
    row = session.get(AppNamesRow, APP)
    assert row.count == 2 and "김민준" not in row.ciphertext
    assert app_secrets.get_names(session, cipher, "other") == []


def test_key_rows_have_no_raw_column(session):
    assert "token" not in {c.name for c in AppKeyRow.__table__.columns}
