"""조각 임베딩 벡터: 출처의 지금 판 조각을 임베딩해 두고, 질문과 가까운 조각을 찾는다.

검색을 켠 앱의 출처만 채운다. 앱 자료는 작아(FAQ·약관 수백 조각) 벡터 색인 없이 그 출처 조각만 훑는다.
벡터는 모델 id로 갈라 둔다. 옛 판 조각의 벡터는 남아도 지금 판과 이어 붙여 거르므로 섞이지 않는다.
"""

from __future__ import annotations

from array import array
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta.db.models import (
    Item,
    ItemVersion,
    Notice,
    NoticeVersion,
    SegmentRow,
    SegmentVector,
)
from noticedelta.embedding import Embedder


def current_segments(source_ids: Sequence[str]) -> sa.Select:
    """그 출처들에 걸린 항목의 지금 판 조각(SegmentRow, Notice.source_id)."""
    return (
        sa.select(SegmentRow, Notice.source_id)
        .join(ItemVersion, ItemVersion.notice_version_id == SegmentRow.notice_version_id)
        .join(Item, sa.and_(Item.id == ItemVersion.item_id,
                            Item.current_version_no == ItemVersion.version_no))
        .join(NoticeVersion, NoticeVersion.id == SegmentRow.notice_version_id)
        .join(Notice, Notice.id == NoticeVersion.notice_id)
        .where(Notice.source_id.in_(list(source_ids)))
    )  # fmt: skip


def _pack(v: list[float]) -> bytes:
    return array("f", v).tobytes()


def _unpack(b: bytes) -> array:
    a = array("f")
    a.frombytes(b)
    return a


def embed_sources(session: Session, source_ids: Sequence[str], embedder: Embedder, *,
                  batch: int = 32) -> int:  # fmt: skip
    """벡터가 없는 지금 판 조각만 임베딩해 넣는다. 넣은 수. commit은 부르는 쪽이 한다."""
    have = sa.select(SegmentVector.segment_id).where(SegmentVector.model == embedder.model)
    rows = session.execute(
        current_segments(source_ids)
        .where(SegmentRow.id.not_in(have))
        .order_by(SegmentRow.id)
    ).all()  # fmt: skip
    for i in range(0, len(rows), batch):
        part = [r[0] for r in rows[i : i + batch]]
        vecs = embedder.embed([seg.text for seg in part], kind="passage")
        session.add_all(
            SegmentVector(segment_id=seg.id, model=embedder.model, v=_pack(v))
            for seg, v in zip(part, vecs, strict=True)
        )
        session.flush()
    return len(rows)


def count(session: Session, source_ids: Sequence[str], model: str) -> int:
    q = current_segments(source_ids).join(
        SegmentVector,
        sa.and_(SegmentVector.segment_id == SegmentRow.id, SegmentVector.model == model),
    )
    return session.scalar(sa.select(sa.func.count()).select_from(q.subquery())) or 0


def nearest(session: Session, source_ids: Sequence[str], embedder: Embedder, query: str, *,
            limit: int) -> list[tuple[str, float]]:  # fmt: skip
    """(조각 id, 코사인) 큰 순. 벡터가 없으면 질문을 임베딩하지 않고 빈 목록."""
    q = (
        current_segments(source_ids)
        .join(SegmentVector, sa.and_(SegmentVector.segment_id == SegmentRow.id,
                                     SegmentVector.model == embedder.model))
        .with_only_columns(SegmentRow.id, SegmentVector.v)
    )  # fmt: skip
    rows = session.execute(q).all()
    if not rows:
        return []
    [qv] = embedder.embed([query], kind="query")
    scored = []
    for sid, blob in rows:
        v = _unpack(blob)
        if len(v) == len(qv):
            scored.append((sid, sum(a * b for a, b in zip(qv, v, strict=True))))
    scored.sort(key=lambda x: -x[1])
    return scored[:limit]
