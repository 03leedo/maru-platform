"""RQ2: 조각 맞추기 방식 비교 (DESIGN 3장, docs/superpowers/specs/2026-11-30-rq2-matching-design.md).

- 방식 세 가지(MODES): 해시만(HASH), 해시+유사도(HASH_SIM, 운영 기본), 원문 diff(diff_match, 평가 전용).
- 합성 정정의 정답(derive_truth)은 연산자 종류와 두 판의 조각 글로 정한다. 고친 곳 밖의 글이 순서까지
  그대로일 때만 정답을 만들고, 아니면 None(파서 흔들림)이다.
- 채점(score_match)은 정답의 단위(그대로인 짝, 수정 짝, 추가, 삭제)마다 맞았는지, 틀렸다면 어떻게
  틀렸는지(놓침, 잘못 잡음, 끊김, 잘못 이음)를 센다.
- 실제 정정(real_stats)은 정답이 없으므로 비용(바뀌었다고 한 조각·글자)과 옮김을 못 알아본 조각을 센다.
"""

from __future__ import annotations

import difflib
import itertools
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, fields, replace

from noticedelta.evaluation.hwpx_ops import DELETE_OPS, EDIT_OPS, INSERT_OPS, MOVE_OPS, NOOP
from noticedelta.matching import ChangeSet, MatchMode, match_segments
from noticedelta.segments import Segment

Matcher = Callable[[Sequence[Segment], Sequence[Segment], Callable[[], str]], ChangeSet]


def diff_match(
    old: Sequence[Segment], new: Sequence[Segment], new_id: Callable[[], str]
) -> ChangeSet:
    """원문 diff: 조각 글을 줄로 보고 순서 정렬(difflib)만 한다. 표 열쇠·옮김·유사도를 쓰지 않는다.

    같은 자리에서 바뀐 덩어리(replace)는 앞에서부터 하나씩 수정으로 잇고, 남는 것은 추가·삭제다.
    """
    sm = difflib.SequenceMatcher(
        a=[s.text_hash for s in old], b=[s.text_hash for s in new], autojunk=False
    )
    pair: dict[int, int] = {}
    modified: set[int] = set()
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            pair.update((j1 + k, i1 + k) for k in range(i2 - i1))
        elif tag == "replace":
            for k in range(min(i2 - i1, j2 - j1)):
                pair[j1 + k] = i1 + k
                modified.add(j1 + k)
    out = ChangeSet(segments=[])
    for j, s in enumerate(new):
        if j in pair:
            lid = old[pair[j]].lineage_id or new_id()
            (out.modified if j in modified else out.unchanged).append(lid)
        else:
            lid = new_id()
            out.added.append(lid)
        out.segments.append(replace(s, lineage_id=lid))
    paired = set(pair.values())
    out.removed = [old[i].lineage_id or new_id() for i in range(len(old)) if i not in paired]
    return out


MODES: dict[str, Matcher] = {
    "해시만": lambda o, n, nid: match_segments(o, n, mode=MatchMode.HASH, new_id=nid),
    "해시+유사도": lambda o, n, nid: match_segments(o, n, mode=MatchMode.HASH_SIM, new_id=nid),
    "원문 diff": diff_match,
}


@dataclass
class Truth:
    pairs: dict[int, int]  # 새 조각 j → 옛 조각 i (같은 lineage여야 하는 짝)
    modified: set[int]  # 그중 글이 바뀐 새 조각
    added: set[int]
    removed: set[int]


def _identity(
    n: int, skip_new: set[int] = frozenset(), skip_old: set[int] = frozenset()
) -> dict[int, int]:
    news = [j for j in range(n + len(skip_new)) if j not in skip_new]
    olds = [i for i in range(n + len(skip_old)) if i not in skip_old]
    return dict(zip(news, olds, strict=True))


def derive_truth(op: str, old: Sequence[str], new: Sequence[str]) -> Truth | None:
    """연산자 종류와 두 판의 조각 글로 정답을 만든다. 고친 곳 밖이 그대로가 아니면 None."""
    old, new = list(old), list(new)
    if op == NOOP:
        return Truth(_identity(len(old)), set(), set(), set()) if old == new else None
    if op in EDIT_OPS:
        if len(old) != len(new):
            return None
        diff = [k for k, (a, b) in enumerate(zip(old, new, strict=True)) if a != b]
        return Truth(_identity(len(old)), set(diff), set(), set()) if len(diff) == 1 else None
    if op in INSERT_OPS:
        k = len(new) - len(old)
        fits = [j for j in range(len(new) - k + 1) if k > 0 and new[:j] + new[j + k :] == old]
        # 맞는 자리가 여럿이면(복사한 행: 첫 칸만 다르고 나머지 칸은 원래 행과 글이 같다) 옛 판에 없는 글로
        # 시작하는 덩어리가 넣은 것이다. 앞에서 처음 맞는 자리를 고르면 원래 행의 칸을 '추가'로 잘못 적는다
        j = next((j for j in fits if new[j] not in set(old)), fits[0] if fits else None)
        if j is None:
            return None
        added = set(range(j, j + k))
        return Truth(_identity(len(old), skip_new=added), set(), added, set())
    if op in DELETE_OPS:
        k = len(old) - len(new)
        fits = [i for i in range(len(old) - k + 1) if k > 0 and old[:i] + old[i + k :] == new]
        i = next((i for i in fits if old[i] not in set(new)), fits[0] if fits else None)
        if i is None:
            return None
        removed = set(range(i, i + k))
        return Truth(_identity(len(new), skip_old=removed), set(), set(), removed)
    if op in MOVE_OPS:
        if len(old) != len(new) or old == new:
            return None
        a = next(k for k in range(len(old)) if old[k] != new[k])
        b = next(k for k in reversed(range(len(old))) if old[k] != new[k])
        for i, j in itertools.product((a, b), repeat=2):
            if old[i] == new[j] and old[:i] + old[i + 1 :] == new[:j] + new[j + 1 :]:
                pairs = _identity(len(old) - 1, skip_new={j}, skip_old={i})
                pairs[j] = i
                return Truth(pairs, set(), set(), set())
        return None
    raise ValueError(f"모르는 연산자: {op}")


@dataclass
class MatchScore:
    """정답 단위로 센 맞추기 결과. 합칠 수 있다(+)."""

    true_changes: int = 0  # 정답의 바뀐 단위: 수정 짝 + 추가 + 삭제
    unchanged_units: int = 0  # 정답의 그대로인 짝
    missed: int = 0  # 바뀐 것을 그대로라고 함(알림이 빠질 수 있다)
    false_changes: int = 0  # 그대로인 것을 바뀌었다고 함(가짜 알림·토큰 낭비)
    broken: int = 0  # 수정을 삭제 + 추가로 봄(전후 짝을 잃음)
    mispaired: int = 0  # 다른 옛 조각과 이음
    # 바뀐 단위인데 그 글이 '바뀌었다'고 한 조각 어디에도 없다(엔진·B3에 아예 넘어가지 않는다).
    # missed와 달리, 같은 글을 가진 두 조각의 짝만 엇갈린 경우(글은 어딘가에서 드러남)는 세지 않는다
    hidden: int = 0
    changed_chars: int = 0  # 바뀌었다고 한 조각 글자 수(새 판 추가·수정 + 옛 판 삭제)
    seconds: float = 0.0

    def __add__(self, other: MatchScore) -> MatchScore:
        return MatchScore(
            **{f.name: getattr(self, f.name) + getattr(other, f.name) for f in fields(self)}
        )


def run_match(matcher: Matcher, old: Sequence[Segment], new: Sequence[Segment]):
    """옛 조각에 o{i}, 새 lineage에 n{k}를 붙여 돌리고 (짝, 상태, 지운 옛 조각, 걸린 초)를 준다."""
    old = [replace(s, lineage_id=f"o{i}") for i, s in enumerate(old)]
    new = [replace(s, lineage_id=None) for s in new]
    counter = itertools.count()
    t0 = time.perf_counter()
    cs = matcher(old, new, lambda: f"n{next(counter)}")
    seconds = time.perf_counter() - t0
    added, modified = set(cs.added), set(cs.modified)
    pair: dict[int, int] = {}
    status: dict[int, str] = {}
    for j, s in enumerate(cs.segments):
        lid = s.lineage_id or ""
        if lid.startswith("o"):
            pair[j] = int(lid[1:])
        status[j] = "added" if lid in added else "modified" if lid in modified else "unchanged"
    removed = {int(lid[1:]) for lid in cs.removed if lid.startswith("o")}
    return pair, status, removed, seconds


def score_match(
    matcher: Matcher, old: Sequence[Segment], new: Sequence[Segment], truth: Truth
) -> MatchScore:
    pair, status, removed, seconds = run_match(matcher, old, new)
    sc = MatchScore(seconds=seconds)
    sc.changed_chars = sum(len(new[j].text) for j, st in status.items() if st != "unchanged") + sum(
        len(old[i].text) for i in removed
    )
    shown = {new[j].text_hash for j, st in status.items() if st != "unchanged"} | {
        old[i].text_hash for i in removed
    }
    sc.hidden = (
        sum(new[j].text_hash not in shown for j in truth.modified)
        + sum(new[j].text_hash not in shown for j in truth.added)
        + sum(old[i].text_hash not in shown for i in truth.removed)
    )
    for j, i in truth.pairs.items():
        ok = pair.get(j) == i
        if j in truth.modified:
            sc.true_changes += 1
            if ok and status[j] == "modified":
                continue
            if status[j] == "unchanged":
                sc.missed += 1
            elif status[j] == "added" and i in removed:
                sc.broken += 1
            else:
                sc.mispaired += 1
        else:
            sc.unchanged_units += 1
            if ok and status[j] == "unchanged":
                continue
            if status[j] != "unchanged" or i in removed:
                sc.false_changes += 1
            else:
                sc.mispaired += 1
    for j in truth.added:
        sc.true_changes += 1
        if status[j] == "unchanged":
            sc.missed += 1
        elif status[j] == "modified":
            sc.mispaired += 1
    by_old = {i: j for j, i in pair.items()}
    for i in truth.removed:
        sc.true_changes += 1
        if i in removed:
            continue
        if status[by_old[i]] == "unchanged":
            sc.missed += 1
        else:
            sc.mispaired += 1
    return sc


@dataclass
class RealStats:
    """정답이 없는 실제 정정에서 센 것. 합칠 수 있다(+)."""

    events: int = 0
    changed_segments: int = 0  # 바뀌었다고 한 조각(새 판 추가·수정 + 옛 판 삭제)
    changed_chars: int = 0
    moved_as_change: int = 0  # 같은 글이 옛 판에서 지워지고 새 판에 생겼다고 함(옮김을 못 알아봄)
    seconds: float = 0.0
    max_seconds: float = 0.0

    def __add__(self, other: RealStats) -> RealStats:
        out = RealStats(
            **{f.name: getattr(self, f.name) + getattr(other, f.name) for f in fields(self)}
        )
        out.max_seconds = max(self.max_seconds, other.max_seconds)
        return out


def real_stats(matcher: Matcher, old: Sequence[Segment], new: Sequence[Segment]) -> RealStats:
    pair, status, removed, seconds = run_match(matcher, old, new)
    changed_new = [j for j, st in status.items() if st != "unchanged"]
    added_texts = Counter(new[j].text_hash for j, st in status.items() if st == "added")
    removed_texts = Counter(old[i].text_hash for i in removed)
    return RealStats(
        events=1,
        changed_segments=len(changed_new) + len(removed),
        changed_chars=sum(len(new[j].text) for j in changed_new)
        + sum(len(old[i].text) for i in removed),
        moved_as_change=sum((added_texts & removed_texts).values()),
        seconds=seconds,
        max_seconds=seconds,
    )
