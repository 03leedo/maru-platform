"""RQ2 합성 정정: 실제 HWPX의 글을 고쳐 다시 묶는다 (DESIGN 12장, docs/superpowers/specs/2026-11-30-rq2-matching-design.md).

    edit = apply("digit_cell", data, random.Random(7))   # 고친 HWPX 바이트, 없으면 None(대상 없음)

연산자는 측정 전에 고정한다(OPS). 고치는 것은 글자뿐이고, 문단·행을 넣고 뺄 때는 원래 요소를 복사해
모양(스타일)을 그대로 둔다. 다시 파싱하는 것은 부르는 쪽(scripts/rq2.py)이다. 원문을 남기지 않도록
설명(detail)에는 위치만 적는다.
"""

from __future__ import annotations

import copy
import io
import random
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
P, T, TBL, TR, TC = HP + "p", HP + "t", HP + "tbl", HP + "tr", HP + "tc"
CELL_ADDR, CELL_SPAN = HP + "cellAddr", HP + "cellSpan"
# 글 말고 다른 것(구역 정의, 단 설정, 그림·글상자·수식 등)을 품은 문단은 넣기·빼기·옮기기 대상에서 뺀다
OBJECTS = {
    HP + n
    for n in (
        "secPr",
        "ctrl",
        "pic",
        "rect",
        "ellipse",
        "container",
        "ole",
        "equation",
        "chart",
        "textart",
    )
}

EDIT_OPS = ("digit_para", "digit_cell", "row_key", "rewrite_para")  # 조각 하나의 글이 바뀐다
INSERT_OPS = ("insert_para", "insert_row")  # 새 판에 조각이 생긴다
DELETE_OPS = ("delete_para",)
MOVE_OPS = ("move_para",)
NOOP = "noop"  # 그대로 다시 저장(음성)
OPS = (*EDIT_OPS, *INSERT_OPS, *DELETE_OPS, *MOVE_OPS)

NEW_PARAGRAPH = "※ 추가 안내: 제출 서류는 원본을 우편으로 함께 보내야 합니다."
FILLER = ("변경된", "내용으로", "다시", "작성한", "문장입니다")
_DECL = b'<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
_SECTION = re.compile(r"^Contents/section\d+\.xml$")


@dataclass(frozen=True)
class Edit:
    op: str
    data: bytes
    detail: str  # 어디를 고쳤나(위치만)


class _Doc:
    """HWPX 묶음 하나. 본문 구역(section*.xml)만 트리로 읽고, 나머지 파일은 바이트 그대로 둔다."""

    def __init__(self, data: bytes):
        self.zin = zipfile.ZipFile(io.BytesIO(data))
        self.sections: dict[str, ET.Element] = {}
        for info in self.zin.infolist():
            if _SECTION.match(info.filename):
                raw = self.zin.read(info.filename)
                for prefix, uri in re.findall(rb'xmlns:(\w+)="([^"]+)"', raw):
                    ET.register_namespace(prefix.decode(), uri.decode())
                self.sections[info.filename] = ET.fromstring(raw)
        self.parent = {c: p for root in self.sections.values() for p in root.iter() for c in p}

    def save(self) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as zout:
            for info in self.zin.infolist():
                if info.filename in self.sections:
                    body = _DECL + ET.tostring(self.sections[info.filename], encoding="utf-8")
                    zout.writestr(info, body)
                else:
                    zout.writestr(info, self.zin.read(info.filename))
        return out.getvalue()

    def in_table(self, el: ET.Element) -> bool:
        while (el := self.parent.get(el)) is not None:
            if el.tag == TBL:
                return True
        return False

    def paragraphs(self) -> list[tuple[str, ET.Element]]:
        """표 밖의 글 문단(표를 품지 않은 것). 글이 8자 이상이고 문서 안에서 글이 겹치지 않는 것만."""
        found = [
            (name, p)
            for name, root in self.sections.items()
            for p in root.iter(P)
            if not self.in_table(p)
            and not any(el.tag == TBL or el.tag in OBJECTS for el in p.iter())
            and len(text_of(p).strip()) >= 8
        ]
        counts: dict[str, int] = {}
        for _, p in found:
            counts[text_of(p).strip()] = counts.get(text_of(p).strip(), 0) + 1
        return [(n, p) for n, p in found if counts[text_of(p).strip()] == 1]

    def simple_tables(self) -> list[tuple[str, ET.Element]]:
        """병합 칸이 없고 표를 품지 않은, 행 3개 이상의 표."""
        out = []
        for name, root in self.sections.items():
            for tbl in root.iter(TBL):
                spans = [s for s in tbl.iter(CELL_SPAN)]
                rows = tbl.findall(TR)
                if (
                    len(rows) >= 3
                    and all(
                        s.get("rowSpan", "1") == "1" and s.get("colSpan", "1") == "1" for s in spans
                    )
                    and not any(t is not tbl for t in tbl.iter(TBL))
                ):
                    out.append((name, tbl))
        return out


def _nodes(el: ET.Element) -> list[tuple[ET.Element, str]]:
    """글자가 든 자리(hp:t의 text와 그 안 자식의 tail)를 문서 순서로. 안쪽 표는 건너뛴다."""
    out: list[tuple[ET.Element, str]] = []

    def walk(node: ET.Element) -> None:
        for child in node:
            if child.tag == TBL:
                continue
            if child.tag == T:
                out.append((child, "text"))
                out.extend((g, "tail") for g in child)
            else:
                walk(child)

    walk(el)
    return out


def text_of(el: ET.Element) -> str:
    return "".join(getattr(n, attr) or "" for n, attr in _nodes(el))


def _append_text(el: ET.Element, suffix: str) -> bool:
    """마지막 글자 자리 끝에 붙인다(칸 안의 문단·run 구조를 그대로 둔다). 글자 자리가 없으면 False."""
    nodes = _nodes(el)
    if not nodes:
        return False
    n, attr = nodes[-1]
    setattr(n, attr, (getattr(n, attr) or "") + suffix)
    return True


def _set_text(el: ET.Element, text: str) -> bool:
    """첫 글자 자리에 글 전체를 두고 나머지 자리는 비운다. 글자 자리가 없으면 False."""
    nodes = _nodes(el)
    if not nodes:
        return False
    for i, (n, attr) in enumerate(nodes):
        setattr(n, attr, text if i == 0 else "")
    return True


def _bump_digit(el: ET.Element) -> bool:
    """첫 숫자 하나를 3 더한 값(10으로 나눈 나머지)으로 바꾼다. 늘 다른 숫자가 된다."""
    for n, attr in _nodes(el):
        s = getattr(n, attr) or ""
        if m := re.search(r"\d", s):
            d = str((int(m.group()) + 3) % 10)
            setattr(n, attr, s[: m.start()] + d + s[m.end() :])
            return True
    return False


def _cells(doc: _Doc, *, first_col: bool) -> list[tuple[str, ET.Element]]:
    out = []
    for name, root in doc.sections.items():
        for tbl in root.iter(TBL):
            if any(t is not tbl for t in tbl.iter(TBL)):
                continue  # 표 안의 표는 건너뛴다
            for tc in tbl.iter(TC):
                addr = tc.find(CELL_ADDR)
                if addr is None or addr.get("rowAddr", "0") == "0":
                    continue  # 머리 행은 표 서명이라 건드리지 않는다
                if (addr.get("colAddr", "0") == "0") == first_col and text_of(tc).strip():
                    out.append((name, tc))
    return out


def _pick(rng: random.Random, items: list):
    return items[rng.randrange(len(items))] if items else None


def apply(op: str, data: bytes, rng: random.Random) -> Edit | None:
    """연산자 하나를 적용한 HWPX. 고칠 대상이 없으면 None."""
    doc = _Doc(data)
    if op == NOOP:
        return Edit(op, doc.save(), "다시 저장")
    detail = _apply(op, doc, rng)
    return None if detail is None else Edit(op, doc.save(), detail)


def _apply(op: str, doc: _Doc, rng: random.Random) -> str | None:  # noqa: C901 - 연산자 표
    paras = doc.paragraphs()
    if op == "digit_para":
        hit = _pick(rng, [(n, p) for n, p in paras if re.search(r"\d", text_of(p))])
        return None if hit is None or not _bump_digit(hit[1]) else f"{hit[0]} 문단 숫자"
    if op == "digit_cell":
        hit = _pick(
            rng, [(n, c) for n, c in _cells(doc, first_col=False) if re.search(r"\d", text_of(c))]
        )
        return None if hit is None or not _bump_digit(hit[1]) else f"{hit[0]} 표 칸 숫자"
    if op == "row_key":
        hit = _pick(rng, _cells(doc, first_col=True))
        if hit is None:
            return None
        cell = hit[1]
        ok = _bump_digit(cell) if re.search(r"\d", text_of(cell)) else _append_text(cell, " (정정)")
        return f"{hit[0]} 행 머리 칸" if ok else None
    if op == "rewrite_para":
        hit = _pick(rng, [(n, p) for n, p in paras if len(text_of(p).split()) >= 6])
        if hit is None:
            return None
        words = text_of(hit[1]).split()
        half = len(words) // 2
        new = words[:half] + [FILLER[k % len(FILLER)] for k in range(len(words) - half)]
        return f"{hit[0]} 문단 고쳐 쓰기" if _set_text(hit[1], " ".join(new)) else None
    if op == "insert_para":
        hit = _pick(rng, paras)
        if hit is None:
            return None
        p = hit[1]
        new = copy.deepcopy(p)
        if not _set_text(new, NEW_PARAGRAPH):
            return None
        parent = doc.parent[p]
        parent.insert(list(parent).index(p), new)
        return f"{hit[0]} 문단 넣기"
    if op == "delete_para":
        hit = _pick(rng, paras)
        if hit is None:
            return None
        doc.parent[hit[1]].remove(hit[1])
        return f"{hit[0]} 문단 빼기"
    if op == "move_para":
        if len(paras) < 5:
            return None
        i = rng.randrange(len(paras))
        far = [k for k in range(len(paras)) if abs(k - i) >= 3]
        if not far:
            return None
        j = far[rng.randrange(len(far))]
        p, q = paras[i][1], paras[j][1]
        doc.parent[p].remove(p)
        target = doc.parent[q]
        target.insert(list(target).index(q), p)
        doc.parent[p] = target
        return f"{paras[i][0]} 문단 옮기기"
    if op == "insert_row":
        hit = _pick(rng, doc.simple_tables())
        if hit is None:
            return None
        return _insert_row(hit[1], rng, hit[0])
    raise ValueError(f"모르는 연산자: {op}")


def _insert_row(tbl: ET.Element, rng: random.Random, where: str) -> str | None:
    """본문 행 하나를 복사해 바로 아래에 넣는다. 복사한 행의 첫 칸 글에 " 추가"를 붙여 행 키를 다르게 한다."""
    rows = tbl.findall(TR)
    body = [
        k
        for k in range(1, len(rows))
        if rows[k].find(TC) is not None and text_of(rows[k].find(TC)).strip()
    ]
    if not body:
        return None
    k = body[rng.randrange(len(body))]
    new = copy.deepcopy(rows[k])
    first = new.find(TC)
    if first is None or not _append_text(first, " 추가"):
        return None
    tbl.insert(list(tbl).index(rows[k]) + 1, new)
    for r, row in enumerate(tbl.findall(TR)):
        for addr in row.iter(CELL_ADDR):
            addr.set("rowAddr", str(r))
    if "rowCnt" in tbl.attrib:
        tbl.set("rowCnt", str(len(tbl.findall(TR))))
    return f"{where} 표 행 넣기"
