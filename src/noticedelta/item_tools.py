"""엔진의 읽기 도구 (ARCHITECTURE 5.2). 항목(사업)과 변경을 조회한다. 모두 능력 속성 A다.

    search_items   항목 찾기
    search_chunks  조각(문단·표 칸) 찾기: RAG의 검색 단계. 인용 위치와 원문 링크를 함께 준다
    get_item       항목 하나: 원문 링크, 첨부, 뽑아 둔 필드, 버전 이력
    list_changes   최근 변경(정정) 목록
    get_change     변경 하나에서 바뀐 조각의 이전·이후

돌려주는 글은 공고·첨부의 발췌다(조각마다 MAX_TEXT자까지). 원문 전체를 내보내지 않고, 원문 링크를
함께 준다. 프로필·판정을 읽는 도구(check, explain)는 B가 붙으므로 도구 게이트웨이가 생긴 뒤에 낸다.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any

import sqlalchemy as sa
from pydantic import Field
from sqlalchemy.orm import Session, aliased

from noticedelta.db.models import (
    Attachment,
    ChangeEvent,
    FieldValueRow,
    Item,
    ItemVersion,
    Notice,
    NoticeVersion,
    SegmentRow,
)
from noticedelta.history import replay
from noticedelta.llm.harness import NEUTRALIZED
from noticedelta.tooling import Tool, guard

MAX_ITEMS = 50
MAX_PAIRS = 30
MAX_TEXT = 300
MAX_TERMS = 5  # 조각 검색의 낱말 수
CONTEXT = 60  # 조각을 자를 때 첫 낱말 앞에 남기는 글자 수
CHUNK_NOTE = (
    "낱말이 모두 들어간 조각을 찾는다(부분 일치). 뜻으로 찾지는 않는다. 원문은 url로 확인한다."
)
MetaReader = Callable[
    [str, dict], dict[str, Any]
]  # (출처, 원본 항목) → 구조화 값. 도메인 팩이 넘긴다

READS_DOCUMENTS = frozenset({"A"})


def _clip(text: str | None) -> str | None:
    if text is None:
        return None
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "…"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat(timespec="minutes") if value else None


def _counts(event: ChangeEvent) -> dict[str, int]:
    c = event.changed_lineages
    return {k: len(c.get(k) or []) for k in ("added", "removed", "modified", "unknown")}


def _has_change(event: ChangeEvent) -> bool:
    return any(_counts(event).values())


def _like(term: str) -> str:
    """LIKE에서 %, _, 역슬래시를 글자 그대로 찾게 한다(escape 글자는 역슬래시)."""
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _around(text: str, terms: list[str]) -> str:
    """첫 낱말 주변을 MAX_TEXT자까지 잘라 준다."""
    low = text.lower()
    hits = [i for t in terms if (i := low.find(t.lower())) >= 0]
    start = max(0, min(hits, default=0) - CONTEXT)
    piece = text[start : start + MAX_TEXT]
    return ("…" if start else "") + piece + ("…" if start + MAX_TEXT < len(text) else "")


def _where(locator: dict | None) -> str:
    if not locator or locator.get("source") == "body":
        return "본문"
    return locator.get("filename") or "첨부"


def item_tools(
    session_factory: Callable[[], Session],
    *,
    meta: MetaReader | None = None,
    attribution: Callable[[Session, str], dict] | None = None,
) -> list[Tool]:
    """attribution: (DB 세션, 출처 id) → 출처 표기(이름, 이용 조건). 주면 글을 돌려주는 도구의 결과에 단다."""

    def credits(s: Session, sources: list[str]) -> dict:
        if attribution is None:
            return {}
        return {"attribution": [attribution(s, src) for src in dict.fromkeys(sources)]}

    def postings(s: Session, item_id: str) -> list[dict]:
        rows = s.scalars(sa.select(Notice).where(Notice.item_id == item_id)).all()
        return [
            {
                "source": n.source_id,
                "external_id": n.external_id,
                "url": n.url,
                "open": n.status == "open",
            }
            for n in rows
        ]

    def summary(s: Session, p: Item) -> dict:
        posts = postings(s, p.id)
        events = s.scalars(
            sa.select(ChangeEvent).where(
                ChangeEvent.item_id == p.id, ChangeEvent.from_version_id.is_not(None)
            )
        )
        corrections = sum(_has_change(ev) for ev in events)
        return {
            "item_id": p.id,
            "title": p.title,
            "org": p.org,
            "open": any(x["open"] for x in posts),
            "versions": p.current_version_no or 0,
            "corrections": corrections,
            "url": next((x["url"] for x in posts if x["url"]), None),
        }

    def search_items(query: str = "", limit: int = 10, open_only: bool = True) -> dict:
        """제목으로 항목을 찾는다. query가 비면 최근 항목을 준다."""
        with session_factory() as s:
            q = sa.select(Item)
            if query.strip():
                q = q.where(Item.title.contains(query.strip()))
            if open_only:
                q = q.where(sa.exists().where(Notice.item_id == Item.id, Notice.status == "open"))
            total = s.scalar(sa.select(sa.func.count()).select_from(q.subquery()))
            rows = s.scalars(
                q.order_by(Item.created_at.desc()).limit(max(1, min(limit, MAX_ITEMS)))
            ).all()
            return {"total": total, "items": [summary(s, p) for p in rows]}

    def search_chunks(
        query: Annotated[
            str,
            Field(
                description="찾을 낱말. 띄어 쓰면 낱말마다 따로 보고, 모두 들어간 조각만 찾는다(5개까지). 조사가 붙어도 찾는다."
            ),
        ],
        item_id: Annotated[
            str, Field(description="이 항목 안에서만 찾는다(search_items의 item_id). 비우면 전부")
        ] = "",
        source: Annotated[
            str, Field(description="이 출처의 글에서만 찾는다(find_sources의 id). 비우면 전부")
        ] = "",
        open_only: Annotated[
            bool, Field(description="참이면 지금 열려 있는(접수 중인) 항목만")
        ] = True,
        limit: Annotated[int, Field(description="돌려줄 조각 수(1~50)")] = 10,
    ) -> dict:
        """수집해 둔 문서의 조각에서 낱말을 찾는다. 각 항목의 지금 판만 본다."""
        terms = query.split()[:MAX_TERMS]
        if not terms:
            return {"error": "찾을 낱말이 없다. query에 낱말을 띄어 적는다"}
        limit = max(1, min(limit, MAX_ITEMS))
        posting = aliased(Notice)
        with session_factory() as s:
            q = (
                sa.select(SegmentRow, Item, ItemVersion, Notice.url, Notice.source_id)
                .join(ItemVersion, ItemVersion.notice_version_id == SegmentRow.notice_version_id)
                .join(Item, sa.and_(Item.id == ItemVersion.item_id,
                                    Item.current_version_no == ItemVersion.version_no))
                .join(NoticeVersion, NoticeVersion.id == SegmentRow.notice_version_id)
                .join(Notice, Notice.id == NoticeVersion.notice_id)
            )  # fmt: skip
            for t in terms:
                q = q.where(SegmentRow.text.ilike(_like(t), escape="\\"))
            if item_id.strip():
                q = q.where(Item.id == item_id.strip())
            if source.strip():
                q = q.where(Notice.source_id == source.strip())
            if open_only:
                q = q.where(sa.exists().where(posting.item_id == Item.id, posting.status == "open"))
            # 후보는 최근 판 순으로 limit*5개까지 읽고 그 안에서 낱말 수로 줄 세운다(속도와 맞바꾼 타협)
            q = q.order_by(ItemVersion.source_time.desc().nulls_last(), SegmentRow.ord)
            q = q.limit(limit * 5)
            rows = s.execute(q).all()
            scored = sorted(
                rows, key=lambda r: -sum(r[0].text.lower().count(t.lower()) for t in terms)
            )
            hits = [
                {
                    "item_id": item.id,
                    "title": item.title,
                    "version": pv.version_no,
                    "segment_id": seg.id,
                    "kind": seg.kind,
                    "where": _where(seg.locator),
                    "locator": seg.locator or {},
                    # 자르기 전에 가린다: 자른 뒤면 지시문의 앞머리가 잘려 탐지를 피할 수 있다
                    "text": _around(guard(seg.text)[0], [*terms, NEUTRALIZED]),
                    "url": url,
                    "source": source,
                }
                for seg, item, pv, url, source in scored[:limit]
            ]
        return {"hits": hits, "note": CHUNK_NOTE, **credits(s, [h["source"] for h in hits])}

    def get_item(item_id: str) -> dict:
        """항목 하나의 지금 상태: 원문 링크, 첨부, 뽑아 둔 필드, 버전 이력."""
        with session_factory() as s:
            p = s.get(Item, item_id)
            if p is None:
                return {"error": f"없는 항목: {item_id}"}
            versions = s.scalars(
                sa.select(ItemVersion)
                .where(ItemVersion.item_id == p.id)
                .order_by(ItemVersion.version_no)
            ).all()
            out = {**summary(s, p), "postings": postings(s, p.id)}
            out |= credits(s, [x["source"] for x in out["postings"]])
            out["version_history"] = [
                {"version_no": v.version_no, "seen_at": _iso(v.source_time)} for v in versions
            ]
            if not versions:
                return out
            current = versions[-1]
            nv = s.get(NoticeVersion, current.notice_version_id)
            source = s.scalar(sa.select(Notice.source_id).where(Notice.id == nv.notice_id))
            if meta is not None:
                out["meta"] = meta(source, nv.raw)
            atts = s.scalars(sa.select(Attachment).where(Attachment.notice_version_id == nv.id))
            out["attachments"] = [
                {"filename": a.filename, "role": a.role, "parse_status": a.parse_status}
                for a in atts
            ]
            fields = s.scalars(
                sa.select(FieldValueRow).where(FieldValueRow.item_version_id == current.id)
            )
            out["fields"] = [
                {"name": f.name, "value": f.value, "status": f.status, "confidence": f.confidence}
                for f in fields
            ]
            return out

    def list_changes(
        since: Annotated[
            str, Field(description="이 날짜(YYYY-MM-DD) 뒤의 변경만. 비우면 전부")
        ] = "",
        item_id: Annotated[str, Field(description="이 항목의 변경만. 비우면 전부")] = "",
        limit: Annotated[int, Field(description="돌려줄 변경 수(1~50)")] = 20,
    ) -> dict:
        """최근 변경(정정)을 새것부터. since는 날짜(YYYY-MM-DD), item_id로 한 항목만 볼 수 있다."""
        try:
            after = datetime.fromisoformat(since) if since.strip() else None
        except ValueError:
            return {"error": f"날짜 형식이 아니다(YYYY-MM-DD): {since}"}
        with session_factory() as s:
            q = (
                sa.select(ChangeEvent, ItemVersion, Item.title)
                .join(ItemVersion, ItemVersion.id == ChangeEvent.to_version_id)
                .join(Item, Item.id == ChangeEvent.item_id)
                .where(ChangeEvent.from_version_id.is_not(None))
                .order_by(ItemVersion.source_time.desc(), ChangeEvent.id)
            )
            if item_id.strip():
                q = q.where(ChangeEvent.item_id == item_id.strip())
            if after is not None:
                q = q.where(ItemVersion.source_time >= after)
            changes = []
            for ev, pv, title in s.execute(q):
                if not _has_change(ev):
                    continue  # 원본의 다른 값만 바뀌고 읽는 글은 그대로인 버전
                changes.append(
                    {
                        "event_id": ev.id,
                        "item_id": ev.item_id,
                        "title": title,
                        "seen_at": _iso(pv.source_time),
                        "to_version": pv.version_no,
                        "segments": _counts(ev),
                    }
                )
                if len(changes) >= max(1, min(limit, MAX_ITEMS)):
                    break
            return {"changes": changes}

    def get_change(event_id: str, max_pairs: int = 10) -> dict:
        """변경 하나에서 바뀐 조각의 이전·이후 글(발췌)과 위치."""
        with session_factory() as s:
            ev = s.get(ChangeEvent, event_id)
            if ev is None:
                return {"error": f"없는 변경: {event_id}"}
            step = next((x for x in replay(s, ev.item_id) if x.event.id == ev.id), None)
            if step is None:
                return {"error": f"다시 만들 수 없는 변경: {event_id}"}
            title = s.scalar(sa.select(Item.title).where(Item.id == ev.item_id))
            pairs = []
            for old, new in step.pairs():
                kind = "modified" if old and new else ("added" if new else "removed")
                where = _where((new or old).locator)
                pairs.append(
                    {
                        "change": kind,
                        "where": where,
                        "before": _clip(old.text if old else None),
                        "after": _clip(new.text if new else None),
                    }
                )
            shown = pairs[: max(1, min(max_pairs, MAX_PAIRS))]
            sources = [x["source"] for x in postings(s, ev.item_id)]
            return {
                **credits(s, sources),
                "event_id": ev.id,
                "item_id": ev.item_id,
                "title": title,
                "to_version": step.to_version.version_no,
                "seen_at": _iso(step.to_version.source_time),
                "segments": _counts(ev),
                "pairs": shown,
                "more": len(pairs) - len(shown),
            }

    described = [
        (search_items, "수집해 둔 항목(공고 등)을 제목으로 찾는다. 열린 항목만 볼지 고를 수 있다."),
        (
            search_chunks,
            "수집해 둔 문서의 조각(문단·표 칸)에서 낱말을 찾는다. 낱말이 모두 들어간 조각을 인용 위치(본문·첨부, "
            "쪽·표·행)와 원문 링크와 함께 준다. 각 항목의 지금 판만 본다. 뜻으로 찾지는 않는다(RAG의 검색 단계).",
        ),
        (get_item, "항목 하나의 원문 링크, 첨부, 뽑아 둔 필드, 버전 이력을 준다."),
        (list_changes, "최근에 바뀐 항목(정정)의 목록을 준다."),
        (get_change, "변경 하나에서 무엇이 어떻게 바뀌었는지 조각의 이전·이후 글로 준다."),
    ]
    # 사용 기록(usage.py)이 결과 개수를 세는 칸과, 남겨도 되는 인자(검색어는 새 출처의 수요 신호다)
    extra = {
        "search_items": {"count": "total", "logged_args": ("query",)},
        "search_chunks": {"count": "hits", "logged_args": ("query",)},
        "list_changes": {"count": "changes", "version": "2"},
        "get_change": {"count": "pairs"},
    }
    return [
        Tool(fn.__name__, text, fn, READS_DOCUMENTS, **extra.get(fn.__name__, {}))
        for fn, text in described
    ]
