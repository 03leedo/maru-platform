"""러너 조각 벡터: 지금 판 조각을 임베딩해 러너 DB에 두고, 질문과 가까운 조각을 전부 훑어 찾는다.

벡터는 모델 id로 갈라 둔다(모델을 바꾸면 차원이 달라진다). 옛 판 조각의 벡터는 남아 있어도
지금 판과 이어 붙여 거르므로 검색에 섞이지 않는다. 러너 자료는 수천 조각 이하라 색인 없이 훑는다.
벡터는 러너 밖으로 나가지 않는다(보고에 싣지 않는다).
"""

from __future__ import annotations

from array import array

from noticedelta.embedding import Embedder
from noticedelta.runner.store import RunnerStore

CURRENT = "join docs d on d.key = s.key and d.version = s.version and d.gone_at is null"


def _pack(v: list[float]) -> bytes:
    return array("f", v).tobytes()


def _unpack(b: bytes) -> array:
    a = array("f")
    a.frombytes(b)
    return a


def embed_pending(store: RunnerStore, embedder: Embedder, *, batch: int = 32) -> int:
    """지금 판 조각 가운데 이 모델 벡터가 없는 것을 임베딩해 넣는다. 넣은 수."""
    rows = store.db.execute(
        f"select s.id, s.text from segments s {CURRENT} "
        "where not exists (select 1 from seg_vec v where v.id = s.id and v.model = ?) "
        "order by s.id",
        (embedder.model,),
    ).fetchall()
    done = 0
    for i in range(0, len(rows), batch):
        part = rows[i : i + batch]
        vecs = embedder.embed([t for _, t in part], kind="passage")
        with store.db:
            store.db.executemany(
                "insert or replace into seg_vec (id, model, v) values (?, ?, ?)",
                [(sid, embedder.model, _pack(v)) for (sid, _), v in zip(part, vecs, strict=True)],
            )
        done += len(part)
    return done


def count(store: RunnerStore, model: str) -> int:
    return store.db.execute(
        f"select count(*) from seg_vec v join segments s on s.id = v.id {CURRENT} where v.model = ?",
        (model,),
    ).fetchone()[0]


def nearest(store: RunnerStore, embedder: Embedder, query: str, *, limit: int
            ) -> list[tuple[int, float]]:  # fmt: skip
    """(조각 id, 코사인) 큰 순. 벡터가 없으면 질문도 임베딩하지 않고 빈 목록."""
    if count(store, embedder.model) == 0:
        return []
    [q] = embedder.embed([query], kind="query")
    scored = []
    for sid, blob in store.db.execute(
        f"select v.id, v.v from seg_vec v join segments s on s.id = v.id {CURRENT} "
        "where v.model = ?",
        (embedder.model,),
    ):
        v = _unpack(blob)
        if len(v) == len(q):
            scored.append((sid, sum(a * b for a, b in zip(q, v, strict=True))))
    scored.sort(key=lambda x: -x[1])
    return scored[:limit]
