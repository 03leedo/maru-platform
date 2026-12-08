"""발표용 서버 데모(talk-demo 설계 6장의 4·5): 쇼핑몰 고객센터와 사내 문서 도우미를 실제 서버에 넣는다.

    out = seed_talk(session, root=저장소, now=지금)   # 다시 돌려도 같다(늘지 않는다)

- 소유자는 새 사람이다. 토큰 원문은 사람을 처음 만들 때(또는 new_link) 한 번만 돌려준다. DB에는 해시만.
- 쇼핑몰: 파일 올리기 출처 둘(shop_help, shop_terms)에 FAQ와 약관 1판을 올리고 앱 shop-help를 켠다.
  약관 2판은 발표 중에 콘솔에서 올린다(개정 장면). 조각과 벡터는 수집 타이머와 embed_apps가 만든다.
- 사내 문서: 앱 company-docs(personal 등급. sensitive는 로컬 모델이 생기기 전까지 켤 수 없다). 문서는 러너가 기관 안에서 읽으므로 출처 garam_docs에는 아무것도
  올리지 않는다. 콘솔에서 이 앱의 러너 토큰을 내고 노트북 러너가 수와 지문만 보고한다.
- 남이 같은 출처 id를 가졌으면 덮지 않고 멈춘다.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from noticedelta import app_registry, people, user_sources
from noticedelta.appspec import check_app
from noticedelta.catalog import SourceSheet
from noticedelta.db.models import UserSourceRow
from noticedelta.sources import CATALOG

SHOP_DIR = Path("demo-data") / "shop"
FILES = {"shop_help": "help.json", "shop_terms": "terms-v1.json"}
DOCS_SOURCE = "garam_docs"


class SourceOwnedByOther(RuntimeError):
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


SHEETS = {
    "shop_help": ("(가상) 바람마켓 자주 묻는 질문", ["category", "title", "body"]),
    "shop_terms": ("(가상) 바람마켓 이용약관", ["title", "body"]),
    DOCS_SOURCE: ("(가상) 가람테크 사내 문서 — 러너가 회사 안에서 읽음, 서버에는 올리지 않음",
                  ["title", "body"]),
}  # fmt: skip


def _owner(session: Session, now: datetime, new_link: bool) -> tuple[str, str | None]:
    """쇼핑몰 출처의 소유자가 데모 소유자다. 없으면 새로 만든다."""
    row = session.get(UserSourceRow, "shop_help")
    if row is None:
        person, token = people.create(session, at=now)
        return person.id, token
    return row.owner, people.add_link(session, row.owner, at=now) if new_link else None


def _apps(root: Path, owner: str) -> list[dict]:
    shop = json.loads((root / SHOP_DIR / "shop-help.app.json").read_text(encoding="utf-8"))
    shop["owner"] = f"person:{owner}"
    docs = copy.deepcopy(shop)
    docs.pop("search", None)
    docs |= {"id": "company-docs", "title": "(가상) 가람테크 사내 문서 도우미",
             "sensitivity": "personal",
             "sources": [{"id": DOCS_SOURCE, "read": ["title", "body"]}]}  # fmt: skip
    return [shop, docs]


def seed_talk(session: Session, *, root: Path, now: datetime, new_link: bool = False) -> dict:
    """{"owner", "token"(처음이거나 new_link일 때만), "sources": {id: 판 수}, "apps": ["id@판"]}."""
    for sid in SHEETS:
        row = session.get(UserSourceRow, sid)
        mine = session.get(UserSourceRow, "shop_help")
        if row is not None and (mine is None or row.owner != mine.owner):
            raise SourceOwnedByOther(f"출처 {sid}는 이미 다른 사람의 것이다")
    owner, token = _owner(session, now, new_link)
    for sid, (title, keys) in SHEETS.items():
        if session.get(UserSourceRow, sid) is None:
            user_sources.register(session, _sheet(sid, title, keys, owner), owner=owner, at=now,
                                  operator=CATALOG)  # fmt: skip
    for sid, name in FILES.items():
        if user_sources.current_drop(session, sid) is None:
            data = (root / SHOP_DIR / name).read_bytes()
            user_sources.drop(session, sid, data, name, by=owner, at=now)
    sheets = {**CATALOG, **user_sources.sheets(session)}
    known = {k: set(v.keys) for k, v in sheets.items()}
    apps = []
    for data in _apps(root, owner):
        app, problems = check_app(data, sources=known)
        if app is None:
            raise ValueError(f"{data['id']} 정의가 검증을 못 지났다: {problems}")
        if not app_registry.exists(session, app.id):
            app_registry.register(session, app, at=now)
            app_registry.enable(session, app.id, app.version, at=now)
            app_registry.add_member(session, app.id, owner, app_registry.OWNER, at=now)
        apps.append(f"{app.id}@{app_registry.current(session, app.id).version}")
    counts = {sid: len(user_sources.drops(session, sid)) for sid in FILES}
    return {"owner": owner, "token": token, "sources": counts, "apps": apps}
