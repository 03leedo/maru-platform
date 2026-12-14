"""이름 가명 + 정규식 가리기를 호출 하나에 묶는다 (설계 6장).

    m = Masker(Pseudonyms(...) 또는 None, ["RRN", "PHONE", ...])
    messages = mask_messages(m, body["messages"])     # 새 목록(받은 것은 그대로)
    answer = unmask_value(m, upstream_json)            # 글·목록·사전 안 모두
    su = StreamUnmasker(m); su.feed(조각) ... su.flush()

정규식 가리기는 llm/harness.py의 PII_PATTERNS를 고른 종류만 걸고, 자리표시([[PHONE_1]])는 호출 하나가
함께 쓴다(같은 값은 같은 자리표시). 되돌리기는 harness.unmask.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Sequence
from typing import Any

from noticedelta.door.names import Pseudonyms
from noticedelta.llm.harness import PII_PATTERNS, unmask

PLACEHOLDER = re.compile(r"\[\[(?:RRN|BIZNO|PHONE|EMAIL)_\d+\]\]")
PLACEHOLDER_MAX = 14  # [[EMAIL_9999]]


class Masker:
    def __init__(self, pseudo: Pseudonyms | None, patterns: Sequence[str]):
        self.pseudo = pseudo
        self.patterns = [(k, p) for k, p in PII_PATTERNS if k in set(patterns)]
        self.table: dict[str, str] = {}  # 자리표시 → 원래 값
        self._by_value: dict[str, str] = {}
        self.counts: dict[str, int] = {}

    @property
    def active(self) -> bool:
        names = self.pseudo is not None and bool(self.pseudo.forward or self.pseudo.ambiguous)
        return names or bool(self.patterns)

    @property
    def hold(self) -> int:
        """스트림에서 끝에 붙잡아 둘 글자 수(가명·자리표시가 조각 사이에 끊겨도 되돌린다)."""
        names = self.pseudo.max_len if self.pseudo is not None else 0
        return max(names, PLACEHOLDER_MAX if self.table else 0, 1) - 1

    def _count(self, kind: str, n: int) -> None:
        if n:
            self.counts[kind] = self.counts.get(kind, 0) + n

    def mask_text(self, text: str) -> str:
        if self.pseudo is not None:
            text, n = self.pseudo.mask(text)
            self._count("names", n)
        for kind, pattern in self.patterns:
            hits = 0

            def sub(m: re.Match[str], kind: str = kind) -> str:
                nonlocal hits
                hits += 1
                value = m.group(0)
                if value not in self._by_value:
                    n = sum(1 for k in self.table if k.startswith(f"[[{kind}_")) + 1
                    self._by_value[value] = f"[[{kind}_{n}]]"
                    self.table[self._by_value[value]] = value
                return self._by_value[value]

            text = pattern.sub(sub, text)
            self._count(kind, hits)
        return text

    def unmask_text(self, text: str) -> str:
        if self.table:
            text = unmask(text, self.table)
        if self.pseudo is not None:
            text = self.pseudo.unmask(text)
        return text

    def spans(self, text: str) -> list[tuple[int, int]]:
        """되돌릴 표기(보낸 가명·자리표시)가 있는 자리."""
        out = [m.span() for m in PLACEHOLDER.finditer(text)] if self.table else []
        pattern = self.pseudo.unmask_re if self.pseudo is not None else None
        if pattern is not None:
            out += [m.span() for m in pattern.finditer(text)]
        return sorted(out)


def _mask_content(m: Masker, content: Any) -> Any:
    if isinstance(content, str):
        return m.mask_text(content)
    if isinstance(content, list):
        out = []
        for part in content:
            if (
                isinstance(part, dict)
                and part.get("type") == "text"
                and isinstance(part.get("text"), str)
            ):
                part = {**part, "text": m.mask_text(part["text"])}
            out.append(part)
        return out
    return content


def mask_messages(m: Masker, messages: list) -> list:
    """메시지 글과 assistant의 도구 호출 인자를 가린 새 목록."""
    out = []
    for msg in messages:
        if not isinstance(msg, dict):
            out.append(msg)
            continue
        msg = copy.deepcopy(msg)
        if "content" in msg:
            msg["content"] = _mask_content(m, msg["content"])
        for call in msg.get("tool_calls") or []:
            fn = call.get("function") if isinstance(call, dict) else None
            if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                fn["arguments"] = m.mask_text(fn["arguments"])
        out.append(msg)
    return out


def unmask_value(m: Masker, value: Any) -> Any:
    if isinstance(value, str):
        return m.unmask_text(value)
    if isinstance(value, list):
        return [unmask_value(m, v) for v in value]
    if isinstance(value, dict):
        return {k: unmask_value(m, v) for k, v in value.items()}
    return value


class StreamUnmasker:
    """조각으로 오는 글을 되돌린다. 끝 hold자를 붙잡고, 잘린 자리에 걸친 표기가 있으면 그 앞에서 자른다."""

    def __init__(self, m: Masker):
        self.m = m
        self.hold = m.hold
        self.buf = ""

    def feed(self, piece: str) -> str:
        self.buf += piece
        if len(self.buf) <= self.hold:
            return ""
        cut = len(self.buf) - self.hold
        for a, b in self.m.spans(self.buf):
            if a < cut < b:
                cut = a
                break
        out, self.buf = self.buf[:cut], self.buf[cut:]
        return self.m.unmask_text(out)

    def flush(self) -> str:
        out, self.buf = self.buf, ""
        return self.m.unmask_text(out)
