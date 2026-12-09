"""발표용 서버 데모(talk-demo 설계 6장의 4·5): 쇼핑몰 고객센터와 사내 문서 도우미를 실제 서버에 넣는다.

    out = seed_talk(session, root=저장소, now=지금)                       # 처음: 소유자를 만든다
    out = seed_talk(session, root=저장소, now=지금, owner_token=토큰)     # 다시: 빠진 것만 채운다

- 소유자는 새 사람이다. 토큰 원문은 처음 만들 때 한 번만 돌려준다(DB에는 해시만). 다시 돌릴 때는 그
  토큰으로 소유자를 밝힌다. 출처 id로 소유자를 짐작하지 않는다(남의 출처를 데모 것으로 삼지 않게).
- 쇼핑몰: 파일 올리기 출처 둘(shop_help, shop_terms)에 FAQ와 약관 1판을 올리고 앱 shop-help를 켠다.
  약관 2판은 발표 중에 콘솔에서 올린다(개정 장면). 조각과 벡터는 수집 타이머와 embed_apps가 만든다.
- 사내 문서: 앱 company-docs(personal 등급. sensitive는 로컬 모델이 생기기 전까지 켤 수 없다). 문서는
  러너가 회사 안에서 읽으므로 출처 garam_docs에는 아무것도 올리지 않는다. 콘솔에서 이 앱의 러너 토큰을
  내고 노트북 러너가 수와 지문만 보고한다.
- 남의 출처·앱, 거둔 출처를 만나면 아무것도 넣지 않고 SeedRefused로 멈춘다.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from noticedelta import app_registry, people, user_sources
from noticedelta.appspec import check_app
from noticedelta.catalog import SourceSheet
from noticedelta.db.models import UserSourceRow
from noticedelta.sources import CATALOG

DATA = Path("demo-data")
FILES = {"shop_help": "help.json", "shop_terms": "terms-v1.json"}
APPS = {"shop-help": DATA / "shop" / "shop-help.app.json",
        "company-docs": DATA / "company-docs.app.json"}  # fmt: skip
SHEETS = {
    "shop_help": ("(가상) 바람마켓 자주 묻는 질문", ["id", "category", "title", "body"]),
    "shop_terms": ("(가상) 바람마켓 이용약관", ["id", "title", "body"]),
    "garam_docs": (
        "(가상) 가람테크 사내 문서 — 러너가 회사 안에서 읽음, 서버에는 올리지 않음",
        ["id", "title", "body"],
    ),
}  # fmt: skip  항목 id 칸도 keys에 둔다(적재가 원본에서 id를 다시 읽는다)


class SeedRefused(RuntimeError):
    pass


def _sheet(source_id: str, title: str, keys: list[str], owner: str) -> SourceSheet:
    return SourceSheet.model_validate({
        "kind": "source", "id": source_id, "title": title, "status": "private",
        "owner": f"person:{owner}", "connector": {"kind": "file_drop", "format": "json"},
        "fetch": {"every_hours": 6, "rate_per_second": 1},
        "item": {"id": "id", "title": "title"},
        "keys": {k: {"about": f"올린 파일의 칸 「{k}」"} for k in keys},
        "terms": {"license": "지어낸 발표용 자료", "quote_limit": 300},
    })  # fmt: skip


def _owner(session: Session, now: datetime, token: str | None) -> tuple[str, str | None]:
    if token:
        person = people.resolve(session, token)
        if person is None:
            raise SeedRefused("TALK_OWNER_TOKEN이 맞지 않거나 그 사람이 지워졌다")
        return person, None
    taken = [s for s in SHEETS if session.get(UserSourceRow, s) is not None]
    taken += [a for a in APPS if app_registry.exists(session, a)]
    if taken:
        raise SeedRefused(f"이미 있다({', '.join(taken)}). 데모 소유자 토큰을 TALK_OWNER_TOKEN으로 "
                          "주면 빠진 것만 채운다")  # fmt: skip
    person, new = people.create(session, at=now)
    return person.id, new


def _check(session: Session, owner: str) -> None:
    """넣기 전에 다 본다(남의 것이 하나라도 있으면 아무것도 넣지 않는다)."""
    for sid in SHEETS:
        row = session.get(UserSourceRow, sid)
        if row is None:
            continue
        if row.owner != owner:
            raise SeedRefused(f"출처 {sid}는 다른 사람의 것이다")
        if row.removed_at is not None:
            raise SeedRefused(f"출처 {sid}는 거둔 출처다. 콘솔에서 되살리거나 지운 뒤 다시 돌린다")
    for app_id in APPS:
        if not app_registry.exists(session, app_id):
            continue
        if app_registry.OWNER not in app_registry.roles_of(session, app_id, owner):
            raise SeedRefused(f"앱 {app_id}는 다른 사람의 것이다")
        if app_registry.current(session, app_id) is None:
            raise SeedRefused(f"앱 {app_id}에 켠 판이 없다. 콘솔에서 켠 뒤 다시 돌린다")


def seed_talk(session: Session, *, root: Path, now: datetime,
              owner_token: str | None = None) -> dict:  # fmt: skip
    """{"owner", "token"(처음 만들 때만), "sources": {id: 판 수}, "apps": ["id@판"]}."""
    owner, token = _owner(session, now, owner_token)
    _check(session, owner)
    repaired = []
    for sid, (title, keys) in SHEETS.items():  # 예전에 넣은 장(id 칸 없음)을 지금 모양으로
        row = session.get(UserSourceRow, sid)
        if row is not None and set(row.body.get("keys", {})) != set(keys):
            fixed = _sheet(sid, title, keys, owner).model_dump(mode="json", by_alias=True,
                                                              exclude_none=True)  # fmt: skip
            row.body = {**row.body, "keys": fixed["keys"]}  # keys만(콘솔에서 바꾼 제목 등은 둔다)
            repaired.append(sid)
    for sid, (title, keys) in SHEETS.items():
        if session.get(UserSourceRow, sid) is None:
            user_sources.register(session, _sheet(sid, title, keys, owner), owner=owner, at=now,
                                  operator=CATALOG)  # fmt: skip
    for sid, name in FILES.items():
        if user_sources.current_drop(session, sid) is None:
            user_sources.drop(session, sid, (root / DATA / "shop" / name).read_bytes(), name,
                              by=owner, at=now)  # fmt: skip
    known = {k: set(v.keys) for k, v in {**CATALOG, **user_sources.sheets(session)}.items()}
    apps = []
    for app_id, path in APPS.items():
        if not app_registry.exists(session, app_id):
            data = json.loads((root / path).read_text(encoding="utf-8")) | {
                "owner": f"person:{owner}"
            }
            app, problems = check_app(data, sources=known)
            if app is None:
                raise ValueError(f"{app_id} 정의가 검증을 못 지났다: {problems}")
            app_registry.register(session, app, at=now)
            app_registry.enable(session, app.id, app.version, at=now)
            app_registry.add_member(session, app.id, owner, app_registry.OWNER, at=now)
        apps.append(f"{app_id}@{app_registry.current(session, app_id).version}")
    counts = {sid: len(user_sources.drops(session, sid)) for sid in FILES}
    return {"owner": owner, "token": token, "sources": counts, "apps": apps, "repaired": repaired}
