"""두 판의 조각 비교: 계보 id로 짝을 짓는다(계보가 없으면 글 해시로). 같은 조각은 빼고 바뀐 것만."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from noticedelta.segments import Segment


@dataclass(frozen=True)
class SegDiff:
    status: Literal["added", "removed", "modified"]
    before: str | None
    after: str | None
    locator: dict


def _key(s: Segment) -> str:
    return s.lineage_id or "h:" + s.text_hash


def compare(old: Sequence[Segment], new: Sequence[Segment]) -> list[SegDiff]:
    """새 판 순서로 고침·더함을, 그 뒤에 옛 판 순서로 뺌을 둔다."""
    before = {_key(s): s for s in old}
    seen: set[str] = set()
    out: list[SegDiff] = []
    for s in new:
        k = _key(s)
        seen.add(k)
        o = before.get(k)
        if o is None:
            out.append(SegDiff("added", None, s.text, s.locator))
        elif o.text_hash != s.text_hash:
            out.append(SegDiff("modified", o.text, s.text, s.locator))
    out += [SegDiff("removed", s.text, None, s.locator) for s in old if _key(s) not in seen]
    return out
