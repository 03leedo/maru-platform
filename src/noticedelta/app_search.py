"""앱 검색: 앱이 읽는 출처의 지금 판 조각을 키워드와 임베딩으로 찾아 순위 섞기(RRF)로 합친다.

정확한 낱말(상품명, 조항 번호)은 키워드가, 바꿔 말한 질문은 임베딩이 잡는다. 키워드 갈래는 낱말 하나라도
든 조각이다(모두 든 조각만 찾는 search_chunks와 다르다). 접수 기간이 없는 자료(FAQ·약관)도 있으므로
열림으로 거르지 않는다. 글은 search_chunks처럼 지시문을 가린 뒤 자른다.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta import vector_index
from noticedelta.db.models import Item, ItemVersion, Notice, NoticeVersion, SegmentRow
from noticedelta.embedding import Embedder
from noticedelta.item_tools import MAX_TERMS, NEUTRALIZED, _around, _like, _where
from noticedelta.tooling import guard

log = logging.getLogger(__name__)
FOLLOW = 3  # 결과 글: 가장 잘 맞은 조각 앞뒤로 이을 조각 수
TIE = 0.01  # 둘째로 잘 맞은 조각은 동점을 가르는 만큼만
POOL_PER_HIT = 20  # 결과 하나에 갈래마다 볼 조각 후보


def _keyword_ids(session: Session, source_ids: Sequence[str], terms: list[str], *,
                 pool: int) -> list[str]:  # fmt: skip
    hits = [SegmentRow.text.ilike(_like(t), escape="\\") for t in terms]
    matched = sum((sa.case((h, 1), else_=0) for h in hits), sa.literal(0))
    q = vector_index.current_segments(source_ids).where(sa.or_(*hits))
    # 맞은 낱말 수로 먼저 줄 세운 뒤 자른다(id 순으로 자르면 가장 잘 맞는 조각이 빠질 수 있다)
    rows = session.execute(q.order_by(matched.desc(), SegmentRow.id).limit(pool * 5)).all()
    words = [t.lower() for t in terms]

    def score(seg: SegmentRow) -> tuple[int, int]:
        low = seg.text.lower()
        return (-sum(1 for w in words if w in low), -sum(low.count(w) for w in words))

    return [r[0].id for r in sorted(rows, key=lambda r: score(r[0]))[:pool]]


def hybrid_chunks(session: Session, source_ids: Sequence[str], query: str, *,
                  embedder: Embedder | None, limit: int = 10, k: int = 60, pool: int = 50,
                  attribution: Callable[[Session, str], dict] | None = None) -> dict:  # fmt: skip
    """{"hits": [...], "vectors": bool, "attribution": [...]} — hit 모양은 search_chunks와 같다.

    글마다 한 결과다. 글의 순위는 가장 잘 맞은 조각의 점수다(조각이 많은 긴 글이 짧고 정확한 글을 덮지
    않게, 둘째 조각은 동점을 가르는 만큼만 더한다). segment_id는 그 조각이고, text는 그 조각부터 뒤로
    FOLLOW개, 앞으로 FOLLOW개를 그 순서로 이은 것(자름). 올린 파일은 칸마다 조각이 생겨(title:, body:) 제목 조각만 잡혀도 본문이 따라온다.
    """
    terms = query.split()[:MAX_TERMS]
    if not terms or not source_ids:
        return {"hits": [], "vectors": False}
    pool = max(pool, limit * POOL_PER_HIT)  # 글로 묶으면 후보가 줄어든다
    kw = _keyword_ids(session, source_ids, terms, pool=pool)
    vec = []
    if embedder is not None:
        try:  # 모델을 못 읽으면(내려받기 실패, 메모리 부족) 키워드로만 답한다
            vec = [sid for sid, _ in vector_index.nearest(session, source_ids, embedder,
                                                          query, limit=pool)]  # fmt: skip
        except Exception:
            log.exception("임베딩 검색 실패(%s): 키워드로만 찾는다", embedder.model)
    score: dict[str, float] = {}
    for ranked in (kw, vec):
        for rank, sid in enumerate(ranked, start=1):
            score[sid] = score.get(sid, 0.0) + 1.0 / (k + rank)
    rows = {}
    if score:
        q = (
            sa.select(SegmentRow, Item, ItemVersion, Notice.url, Notice.source_id)
            .join(ItemVersion, ItemVersion.notice_version_id == SegmentRow.notice_version_id)
            .join(
                Item,
                sa.and_(
                    Item.id == ItemVersion.item_id,
                    Item.current_version_no == ItemVersion.version_no,
                ),
            )  # fmt: skip
            .join(NoticeVersion, NoticeVersion.id == SegmentRow.notice_version_id)
            .join(Notice, Notice.id == NoticeVersion.notice_id)
            .where(SegmentRow.id.in_(list(score)))
        )
        rows = {r[0].id: r for r in session.execute(q).all()}
    per_item: dict[str, list[tuple[float, str]]] = {}
    for sid, s in score.items():
        if sid in rows:
            per_item.setdefault(rows[sid][1].id, []).append((s, sid))
    ranked = {}
    for item_id, found in per_item.items():
        found.sort(reverse=True)
        second = found[1][0] if len(found) > 1 else 0.0
        ranked[item_id] = (found[0][0] + TIE * second, found[0][1])
    top = sorted(ranked, key=lambda i: -ranked[i][0])[:limit]
    hits = []
    for item_id in top:
        seg, item, pv, url, source = rows[ranked[item_id][1]]
        near = session.execute(
            sa.select(SegmentRow.ord, SegmentRow.text)
            .where(SegmentRow.notice_version_id == seg.notice_version_id,
                   SegmentRow.ord.between(seg.ord - FOLLOW, seg.ord + FOLLOW),
                   SegmentRow.id != seg.id)
            .order_by(SegmentRow.ord)
        ).all()  # fmt: skip
        # 맞은 조각, 뒤 조각, 앞 조각 순(올린 파일은 칸 이름 순이라 body가 title 앞에 온다)
        after = [t for o, t in near if o > seg.ord]
        before = [t for o, t in near if o <= seg.ord]
        whole = "\n".join([seg.text, *after, *before])
        hits.append({
            "item_id": item.id, "title": item.title, "version": pv.version_no,
            "segment_id": seg.id, "kind": seg.kind, "where": _where(seg.locator),
            "locator": seg.locator or {},
            "text": _around(guard(whole)[0], [*terms, NEUTRALIZED]),
            "url": url, "source": source,
        })  # fmt: skip
    out = {"hits": hits, "vectors": bool(vec)}
    if attribution is not None:
        out["attribution"] = [
            attribution(session, s) for s in dict.fromkeys(h["source"] for h in hits)
        ]
    return out


EmbedderFor = Callable[
    [str, bool], "Embedder | None"
]  # (모델 id, sensitive) → 임베더, 못 쓰면 None


def fill_apps(session: Session, embedder_for: EmbedderFor) -> dict[str, int]:
    """켠 판에 search.embedding이 있는 앱마다 그 출처의 빠진 벡터를 채운다. {앱 id: 넣은 수}.

    앱마다 커밋한다. 한 앱이 실패해도(모델을 못 읽음) 다른 앱의 벡터는 남는다."""
    from noticedelta import app_registry

    done: dict[str, int] = {}
    for app in app_registry.enabled(session):
        model = app.search.embedding if app.search else None
        if model is None:
            continue
        embedder = embedder_for(model, app.sensitivity == "sensitive")
        if embedder is None:
            continue
        try:
            done[app.id] = vector_index.embed_sources(session, [u.id for u in app.sources],
                                                      embedder)  # fmt: skip
            session.commit()
        except Exception:
            session.rollback()
            log.exception("%s 임베딩 실패(%s)", app.id, model)
    return done


def default_embedder_for() -> EmbedderFor:
    """모델마다 하나를 만들어 둔다. 직접 돌리는 모델인데 fastembed가 없으면 None(키워드로만 찾는다)."""
    import importlib.util

    from noticedelta import embedding

    cache: dict[str, Embedder | None] = {}

    def get(model: str, sensitive: bool) -> Embedder | None:
        key = f"{model}|{sensitive}"
        if key not in cache:
            try:
                e = embedding.get(model, sensitive=sensitive)
            except (KeyError, embedding.NotAllowed):
                e = None
            if (
                e is not None
                and not embedding.MODELS[model].external
                and (importlib.util.find_spec("fastembed") is None)
            ):
                e = None
            cache[key] = e
        return cache[key]

    return get
