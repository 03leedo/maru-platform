"""러너 DB: 문서·판·조각과 검색 색인(SQLite FTS5 trigram). 기관 안에만 있다.

마루로 가는 보고(report)에는 문서 이름·경로·본문을 싣지 않는다. 문서는 러너마다 다른 비밀값으로 만든
HMAC 앞 16자로만 가리킨다(소금 없는 해시는 흔한 파일 이름이면 사전으로 되찾을 수 있다).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from noticedelta.segments import Segment

SCHEMA = """
create table if not exists docs (
  key text primary key, version integer not null, hash text not null,
  size integer not null, mtime real not null, gone_at text
);
create table if not exists versions (
  key text not null, no integer not null, hash text not null, seen_at text not null,
  added integer not null, removed integer not null, modified integer not null,
  primary key (key, no)
);
create table if not exists segments (
  id integer primary key, key text not null, version integer not null, lineage text,
  kind text not null, text text not null, text_hash text not null, locator text not null,
  ord integer not null
);
create index if not exists segments_doc on segments (key, version);
create virtual table if not exists seg_fts using fts5(text, tokenize='trigram');  -- rowid = segments.id
create table if not exists meta (name text primary key, value text not null);
create table if not exists seg_vec (  -- 조각 벡터(float32), 모델마다 따로. id = segments.id
  id integer not null, model text not null, v blob not null, primary key (id, model)
);
"""


@dataclass(frozen=True)
class Known:
    version: int
    hash: str
    size: int
    mtime: float


@dataclass(frozen=True)
class Change:
    doc: str  # 문서 키(러너 안에서만 쓴다)
    version: int
    added: int
    removed: int
    modified: int
    at: str


class RunnerStore:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(SCHEMA)
        if self.meta("secret") is None:
            self.set_meta("secret", {"key": secrets.token_hex(32)})
        self._secret = bytes.fromhex(self.meta("secret")["key"])

    def ref(self, key: str) -> str:
        """보고에 쓰는 문서 표시. 파일 이름 자체가 민감할 수 있어(환자 이름) 러너 비밀값의 HMAC만 보낸다."""
        return hmac.new(self._secret, key.encode(), hashlib.sha256).hexdigest()[:16]

    # --- 읽기 ---

    def known(self, key: str) -> Known | None:
        row = self.db.execute(
            "select version, hash, size, mtime from docs where key = ? and gone_at is null", (key,)
        ).fetchone()
        return Known(*row) if row else None

    def documents(self) -> list[str]:
        return [
            r[0] for r in self.db.execute("select key from docs where gone_at is null order by key")
        ]

    def segments_of(self, key: str) -> list[Segment]:
        """지금 판의 조각(계보 id 포함). 다음 판과 맞출 때 쓴다."""
        rows = self.db.execute(
            "select s.kind, s.text, s.text_hash, s.locator, s.ord, s.lineage from segments s "
            "join docs d on d.key = s.key and d.version = s.version "
            "where s.key = ? and d.gone_at is null order by s.ord",
            (key,),
        )
        return [Segment(k, t, h, json.loads(loc), o, lin) for k, t, h, loc, o, lin in rows]

    def segments_at(self, key: str, version: int) -> list[Segment]:
        """그 판의 조각(옛 판도 남아 있다). 바뀐 곳 보기에 쓴다."""
        rows = self.db.execute(
            "select kind, text, text_hash, locator, ord, lineage from segments "
            "where key = ? and version = ? order by ord",
            (key, version),
        )
        return [Segment(k, t, h, json.loads(loc), o, lin) for k, t, h, loc, o, lin in rows]

    def versions_of(self, key: str) -> list[int]:
        return [r[0] for r in self.db.execute(
            "select no from versions where key = ? order by no", (key,))]  # fmt: skip

    def changes(self, limit: int = 20) -> list[Change]:
        rows = self.db.execute(
            "select key, no, added, removed, modified, seen_at from versions "
            "order by seen_at desc, rowid desc limit ?",
            (limit,),
        )
        return [Change(*r) for r in rows]

    def summary(self) -> dict:
        docs = self.db.execute("select count(*) from docs where gone_at is null").fetchone()[0]
        segs = self.db.execute(
            "select count(*) from segments s join docs d on d.key = s.key and d.version = s.version "
            "where d.gone_at is null"
        ).fetchone()[0]
        return {"documents": docs, "segments": segs}

    def report(self, *, runner_version: str, limit: int = 20) -> dict:
        """마루로 보낼 요약. 이름·경로·본문 없이 수와 판 번호만."""
        last = self.meta("last_scan") or {}
        return {
            "runner_version": runner_version,
            **self.summary(),
            "failed": int(last.get("failed", 0)),
            "scanned_at": last.get("at"),
            "changes": [
                {"doc": self.ref(c.doc), "version": c.version, "added": c.added,
                 "removed": c.removed, "modified": c.modified, "at": c.at}
                for c in self.changes(limit)
            ],
        }  # fmt: skip

    def meta(self, name: str) -> dict | None:
        row = self.db.execute("select value from meta where name = ?", (name,)).fetchone()
        return json.loads(row[0]) if row else None

    # --- 쓰기 ---

    def set_meta(self, name: str, value: dict) -> None:
        with self.db:
            self.db.execute(
                "insert into meta (name, value) values (?, ?) "
                "on conflict(name) do update set value = excluded.value",
                (name, json.dumps(value)),
            )

    def touch(self, key: str, *, size: int, mtime: float, hash_: str | None = None) -> None:
        """판은 그대로다: 수정 시각만 바뀌었거나, 바이트는 바뀌었어도 조각이 같다(hash_를 준다)."""
        with self.db:
            self.db.execute(
                "update docs set size = ?, mtime = ?, hash = coalesce(?, hash) where key = ?",
                (size, mtime, hash_, key),
            )

    def put_version(self, key: str, *, hash_: str, size: int, mtime: float,
                    segments: Sequence[Segment], added: int, removed: int, modified: int,
                    at: datetime | None = None) -> int:  # fmt: skip
        """새 판을 넣고 색인을 이 판으로 바꾼다. 판 번호를 돌려준다."""
        seen = (at or datetime.now(UTC)).isoformat()
        with self.db:
            row = self.db.execute("select version from docs where key = ?", (key,)).fetchone()
            last = self.db.execute("select max(no) from versions where key = ?", (key,)).fetchone()[
                0
            ]
            no = (last or (row[0] if row else 0)) + 1
            self._unindex(key)  # 지금 판의 색인을 뺀다(docs가 새 판을 가리키기 전에)
            self.db.execute(
                "insert into docs (key, version, hash, size, mtime, gone_at) values (?, ?, ?, ?, ?, null) "
                "on conflict(key) do update set version = excluded.version, hash = excluded.hash, "
                "size = excluded.size, mtime = excluded.mtime, gone_at = null",
                (key, no, hash_, size, mtime),
            )
            self.db.execute(
                "insert into versions (key, no, hash, seen_at, added, removed, modified) "
                "values (?, ?, ?, ?, ?, ?, ?)",
                (key, no, hash_, seen, added, removed, modified),
            )
            for s in segments:
                cur = self.db.execute(
                    "insert into segments (key, version, lineage, kind, text, text_hash, locator, ord) "
                    "values (?, ?, ?, ?, ?, ?, ?, ?)",
                    (key, no, s.lineage_id, s.kind, s.text, s.text_hash,
                     json.dumps(s.locator, ensure_ascii=False), s.order),
                )  # fmt: skip
                self.db.execute(
                    "insert into seg_fts (rowid, text) values (?, ?)", (cur.lastrowid, s.text)
                )
        return no

    def remove(self, key: str, at: datetime | None = None) -> None:
        """사라진 파일: 지운 때를 적고 색인에서 뺀다(판 기록은 남는다)."""
        with self.db:
            self.db.execute(
                "update docs set gone_at = ? where key = ?",
                ((at or datetime.now(UTC)).isoformat(), key),
            )
            self._unindex(key)

    def _unindex(self, key: str) -> None:
        self.db.execute(
            "delete from seg_fts where rowid in (select s.id from segments s join docs d "
            "on d.key = s.key and d.version = s.version where s.key = ?)",
            (key,),
        )
