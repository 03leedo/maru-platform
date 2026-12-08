"""러너 안 검색: 질문 → 지금 판의 조각(문서, 판, 위치). 본문은 러너 밖으로 나가지 않는다.

3글자 이상은 FTS5 trigram 색인(bm25 순)으로, 더 짧은 질문은 LIKE로 찾는다(trigram은 3글자부터 잡힌다).
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from noticedelta.embedding import Embedder
from noticedelta.runner import vectors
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


@dataclass(frozen=True)
class HybridResult:
    hits: list[Hit]
    used_vectors: bool  # False: 이 모델 벡터가 없어 키워드로만 찾았다
    missing: int = 0  # 지금 판 조각 가운데 이 모델 벡터가 없는 수(키워드로만 잡힌다)


def keyword_ids(store: RunnerStore, query: str, *, limit: int) -> list[int]:
    """낱말 하나라도 든 조각(지금 판). 3글자 이상 낱말은 FTS(bm25 순), 짧은 낱말은 LIKE로 뒤에 붙인다."""
    terms = list(dict.fromkeys(query.split()))
    current = "join docs d on d.key = s.key and d.version = s.version and d.gone_at is null"
    ids: list[int] = []
    long_terms = [t for t in terms if len(t) >= 3]
    if long_terms:
        expr = " OR ".join('"' + t.replace('"', '""') + '"' for t in long_terms)
        ids += [r[0] for r in store.db.execute(
            f"select s.id from seg_fts f join segments s on s.id = f.rowid {current} "
            f"where seg_fts match ? order by bm25(seg_fts) limit ?", (expr, limit))]  # fmt: skip
    for t in (t for t in terms if len(t) < 3):
        if len(ids) >= limit:
            break
        like = "%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        for (sid,) in store.db.execute(
            f"select s.id from segments s {current} where s.text like ? escape '\\' "
            f"order by s.key, s.ord limit ?",
            (like, limit),
        ):
            if sid not in ids:
                ids.append(sid)
    return ids[:limit]


def hybrid(store: RunnerStore, query: str, *, embedder: Embedder, limit: int = 10,
           k: int = 60, pool: int = 50) -> HybridResult:  # fmt: skip
    """키워드 순위와 벡터 순위를 RRF(Σ 1/(k+순위))로 섞는다. 정확한 낱말은 키워드가, 바꿔 말한 질문은 벡터가 잡는다."""
    q = " ".join(query.split())
    if not q:
        return HybridResult([], False)
    missing = store.summary()["segments"] - vectors.count(store, embedder.model)
    kw = keyword_ids(store, q, limit=pool)
    vec = [sid for sid, _ in vectors.nearest(store, embedder, q, limit=pool)]
    score: dict[int, float] = {}
    for ranked in (kw, vec):
        for rank, sid in enumerate(ranked, start=1):
            score[sid] = score.get(sid, 0.0) + 1.0 / (k + rank)
    top = sorted(score, key=lambda s: -score[s])[:limit]
    rows = {
        r[0]: r[1:]
        for r in store.db.execute(
            "select id, key, version, kind, text, locator from segments where id in "
            f"({','.join('?' * len(top))})",
            top,
        )
    } if top else {}  # fmt: skip
    hits = [Hit(rows[s][0], rows[s][1], rows[s][2], _clip(rows[s][3]), json.loads(rows[s][4]))
            for s in top]  # fmt: skip
    return HybridResult(hits, bool(vec), missing)
