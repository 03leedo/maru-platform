"""러너 안 검색: 질문 → 지금 판의 조각(문서, 판, 위치). 본문은 러너 밖으로 나가지 않는다.

3글자 이상은 FTS5 trigram 색인(bm25 순)으로, 더 짧은 질문은 LIKE로 찾는다(trigram은 3글자부터 잡힌다).
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from noticedelta.runner.store import RunnerStore

CLIP = 400


@dataclass(frozen=True)
class Hit:
    doc: str
    version: int
    kind: str
    text: str
    locator: dict


def _clip(text: str) -> str:
    return text if len(text) <= CLIP else text[:CLIP] + "…"


def search(store: RunnerStore, query: str, *, limit: int = 10) -> list[Hit]:
    q = " ".join(query.split())
    if not q:
        return []
    current = "join docs d on d.key = s.key and d.version = s.version and d.gone_at is null"
    if len(q) >= 3:
        phrase = '"' + q.replace('"', '""') + '"'  # 한 구절로(연산자로 읽지 않게)
        rows = store.db.execute(
            f"select s.key, s.version, s.kind, s.text, s.locator from seg_fts f "
            f"join segments s on s.id = f.rowid {current} where seg_fts match ? "
            f"order by bm25(seg_fts) limit ?",
            (phrase, limit),
        )
    else:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = store.db.execute(
            f"select s.key, s.version, s.kind, s.text, s.locator from segments s {current} "
            f"where s.text like ? escape '\\' order by s.key, s.ord limit ?",
            (like, limit),
        )
    return [Hit(k, v, kind, _clip(t), json.loads(loc)) for k, v, kind, t, loc in rows]
