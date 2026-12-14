"""한국어 이름 가명 (설계 6장). 강원대 2팀 childCode/substitute.py의 규칙을 따른다.

- 가명은 실명과 글자 수가 같고 **마지막 글자의 받침 갈래(없음·ㄹ·그 밖)가 같다**. 그래서 뒤에 붙은
  조사(이/가, 은/는, 을/를, 와/과, 으로/로)가 바꾼 뒤에도 맞다.
- 사람마다 표기 셋을 바꾼다: 전체 이름, 성을 뗀 이름(2자 이상일 때), 별칭. 전체 이름·이름으로 시작하는
  별칭("민준이")은 앞부분만 가명으로 바꾼다("서진이"). 그 밖의 별칭은 같은 꼴의 가명.
- 가명은 (seed, 실명)으로 정해진다. seed를 (앱 소금, 세션)으로 주면 한 세션 안에서 같은 가명이 된다
  (대화 이력이 매 호출 다시 오기 때문).
- 같은 표기를 둘 이상이 가지면 그 표기는 바꾸지 않고(ambiguous), 글에 남아 있으면 MaskBlocked.
  조용히 실명을 보내지 않는다.

이름이 다른 낱말 안에 들어 있어도 바꾼다(예: 이름 "지수"와 "지수함수"). 덜 가리는 것보다 더 가리는 쪽이다.
되돌리기는 이번에 실제로 보낸 가명만 한다(used). 가명이 흔한 낱말("하나")과 겹쳐도, 요청에 그 사람이
없었으면 답의 낱말을 실명으로 바꾸지 않는다.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from typing import Any, Literal

MAX_PEOPLE = 50
MAX_ALIASES = 5
SURNAMES = "한윤서강임오신권황안"
FIRST = "가나다라마바사아자하서도수지예소시유태은"
LAST = {
    "none": "나라리아유우예지소도주로미보해하",
    "rieul": "율결울별들솔실갈늘달슬밀",
    "other": "린온윤람찬빈현훈산겸민진혁영경",
}
_TRIES = 64


def _hangul(ch: str) -> bool:
    return "가" <= ch <= "힣"


def batchim(ch: str) -> Literal["none", "rieul", "other"]:
    """마지막 글자의 받침 갈래. 한글 음절이 아니면 none으로 본다."""
    if not _hangul(ch):
        return "none"
    jong = (ord(ch) - 0xAC00) % 28
    return "none" if jong == 0 else "rieul" if jong == 8 else "other"


class MaskBlocked(ValueError):
    """가명으로 바꿀 수 없는 이름이 글에 남았다. 보내지 않는다."""


@dataclass(frozen=True)
class Person:
    full: str
    aliases: tuple[str, ...] = ()


def _word(text: Any, low: int, high: int, what: str) -> str:
    if not isinstance(text, str) or not low <= len(text) <= high or not all(map(_hangul, text)):
        raise ValueError(f"{what}은 한글 {low}~{high}자다")
    return text


def parse_people(raw: Any) -> list[Person]:
    """[{"full": "김민준", "aliases": ["민준이"]}, ...] → Person 목록. 모양이 다르면 ValueError."""
    if not isinstance(raw, list):
        raise ValueError("이름 명단은 목록이다")
    if len(raw) > MAX_PEOPLE:
        raise ValueError(f"이름은 {MAX_PEOPLE}명까지다")
    out = []
    for item in raw:
        if not isinstance(item, dict) or not set(item) <= {"full", "aliases"}:
            raise ValueError('사람마다 {"full": 이름, "aliases": [부르는 이름]}이다')
        full = _word(item.get("full"), 2, 5, "이름")
        aliases = item.get("aliases", [])
        if not isinstance(aliases, list) or len(aliases) > MAX_ALIASES:
            raise ValueError(f"부르는 이름은 사람마다 {MAX_ALIASES}개까지다")
        out.append(Person(full, tuple(_word(a, 1, 10, "부르는 이름") for a in aliases)))
    return out


def _surfaces(p: Person) -> list[str]:
    given = p.full[1:]
    out = [p.full, *([given] if len(given) >= 2 else []), *p.aliases]
    return list(dict.fromkeys(out))


class Pseudonyms:
    def __init__(self, people: list[Person], *, seed: bytes, avoid: str = ""):
        owners: dict[str, set[str]] = {}
        for p in people:
            for s in _surfaces(p):
                owners.setdefault(s, set()).add(p.full)
        self.ambiguous = {s for s, who in owners.items() if len(who) > 1}
        self._real = set(owners)
        self.forward: dict[str, str] = {}
        taken: set[str] = set()
        for p in dict((p.full, p) for p in people).values():  # 같은 사람이 두 번 오면 하나로
            fakes = self._pick(p, seed, avoid, taken)
            taken |= set(fakes.values())
            self.forward.update({s: f for s, f in fakes.items() if s not in self.ambiguous})
        self.reverse = {f: s for s, f in self.forward.items()}
        self.used: set[str] = set()  # 이번에 보낸 가명(되돌리기는 이것만)
        blocked = sorted([*self.forward, *self.ambiguous], key=len, reverse=True)
        self._mask_re = re.compile("|".join(map(re.escape, blocked))) if blocked else None
        self._unmask: tuple[frozenset[str], re.Pattern[str] | None] = (frozenset(), None)

    def _pick(self, p: Person, seed: bytes, avoid: str, taken: set[str]) -> dict[str, str]:
        for n in range(_TRIES):
            digest = hmac.new(seed, f"{p.full}#{n}".encode(), hashlib.sha256).digest()
            fakes = self._derive(p, digest)
            if self._usable(fakes.values(), avoid, taken):
                return fakes
        raise MaskBlocked("가명을 고르지 못했다")  # 64번 모두 겹침: 사실상 없다

    @staticmethod
    def _make(digest: bytes, at: int, length: int, last: str) -> str:
        head = "".join(
            FIRST[digest[(at + i) % len(digest)] % len(FIRST)] for i in range(length - 1)
        )
        pool = LAST[batchim(last)]
        return head + pool[digest[(at + length) % len(digest)] % len(pool)]

    def _derive(self, p: Person, digest: bytes) -> dict[str, str]:
        given = p.full[1:]
        fake_given = self._make(digest, 1, len(given), given[-1])
        fake_full = SURNAMES[digest[0] % len(SURNAMES)] + fake_given
        out = {p.full: fake_full}
        if len(given) >= 2:
            out[given] = fake_given
        for i, a in enumerate(p.aliases):
            if a.startswith(p.full):
                out[a] = fake_full + a[len(p.full) :]
            elif a.startswith(given):
                out[a] = fake_given + a[len(given) :]
            else:
                out[a] = self._make(digest, 9 + 5 * i, len(a), a[-1])
        return out

    def _usable(self, fakes: Any, avoid: str, taken: set[str]) -> bool:
        for f in fakes:
            if f in avoid or any(o in f or f in o for o in (*self._real, *taken)):
                return False
        return True

    @property
    def max_len(self) -> int:
        return max(map(len, self.used), default=0)

    @property
    def unmask_re(self) -> re.Pattern[str] | None:
        used = frozenset(self.used)
        if used != self._unmask[0]:
            fakes = sorted(used, key=len, reverse=True)
            self._unmask = (used, re.compile("|".join(map(re.escape, fakes))) if fakes else None)
        return self._unmask[1]

    def mask(self, text: str) -> tuple[str, int]:
        if self._mask_re is None:
            return text, 0
        count = 0

        def sub(m: re.Match[str]) -> str:
            nonlocal count
            if m.group(0) in self.ambiguous:
                raise MaskBlocked("두 사람 이상이 같은 이름 표기를 쓴다. 전체 이름으로 적는다")
            count += 1
            fake = self.forward[m.group(0)]
            self.used.add(fake)
            return fake

        return self._mask_re.sub(sub, text), count

    def unmask(self, text: str) -> str:
        pattern = self.unmask_re
        return text if pattern is None else pattern.sub(lambda m: self.reverse[m.group(0)], text)
