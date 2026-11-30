"""RQ2 조각 맞추기 측정: 합성 연산자, 정답 만들기, 채점 (docs/superpowers/specs/2026-11-30-rq2-matching-design.md)."""

import io
import random
import xml.etree.ElementTree as ET
import zipfile

import pytest

from noticedelta.evaluation import hwpx_ops as ops
from noticedelta.evaluation.rq2 import MODES, derive_truth, diff_match, real_stats, score_match
from noticedelta.segments import segment_document

SEC = "http://www.hancom.co.kr/hwpml/2011/section"
HPN = "http://www.hancom.co.kr/hwpml/2011/paragraph"
PARAS = [
    "○ 신청 기간은 11월 7일까지입니다",
    "○ 지원 대상은 업력 7년 이내 기업입니다",
    "○ 제출 서류는 사업계획서와 등록증입니다",
    "○ 문의는 사업운영팀으로 하시기 바랍니다",
    "○ 선정 결과는 개별로 알려 드립니다",
    "○ 협약은 선정 뒤 2주 안에 맺습니다",
]
ROWS = [["구분", "금액"], ["1", "500만원"], ["2", "300만원"], ["3", "100만원"]]


def _cell(text, r, c):
    return (
        f"<hp:tc><hp:subList><hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p></hp:subList>"
        f'<hp:cellAddr colAddr="{c}" rowAddr="{r}"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>'
    )


def hwpx(paras=PARAS, rows=ROWS) -> bytes:
    body = "".join(f"<hp:p><hp:run><hp:t>{t}</hp:t></hp:run></hp:p>" for t in paras)
    if rows:
        trs = "".join(
            "<hp:tr>" + "".join(_cell(t, r, c) for c, t in enumerate(row)) + "</hp:tr>"
            for r, row in enumerate(rows)
        )
        body += f'<hp:p><hp:run><hp:tbl rowCnt="{len(rows)}">{trs}</hp:tbl></hp:run></hp:p>'
    xml = f'<?xml version="1.0" encoding="UTF-8"?><hs:sec xmlns:hs="{SEC}" xmlns:hp="{HPN}">{body}</hs:sec>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("Contents/section0.xml", xml)
    return out.getvalue()


def read(data: bytes) -> tuple[list[str], list[list[str]], ET.Element]:
    """고친 HWPX의 표 밖 문단 글과 표 행(칸 글)을 읽는다(파서 대신)."""
    root = ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("Contents/section0.xml"))
    tbl = root.find(f".//{ops.TBL}")
    in_tbl = set(tbl.iter()) if tbl is not None else set()
    paras = [
        ops.text_of(p)
        for p in root.iter(ops.P)
        if p not in in_tbl and p.find(f".//{ops.TBL}") is None
    ]
    rows = (
        [[ops.text_of(tc) for tc in tr.findall(ops.TC)] for tr in tbl.findall(ops.TR)]
        if tbl is not None
        else []
    )
    return paras, rows, tbl


@pytest.mark.parametrize("op", [*ops.OPS, ops.NOOP])
def test_each_operator_changes_only_what_it_says(op):
    paras, rows, _ = read(hwpx())
    edit = ops.apply(op, hwpx(), random.Random(3))
    assert edit is not None and edit.op == op
    new_paras, new_rows, tbl = read(edit.data)
    if op == "digit_para":
        assert (
            len(new_paras) == len(paras)
            and sum(a != b for a, b in zip(paras, new_paras, strict=True)) == 1
        )
        assert new_rows == rows
    elif op in ("digit_cell", "row_key"):
        assert new_paras == paras and new_rows[0] == rows[0]  # 머리 행은 그대로
        changed = [
            (r, c) for r in range(len(rows)) for c in range(2) if rows[r][c] != new_rows[r][c]
        ]
        assert len(changed) == 1 and (changed[0][1] == 0) == (op == "row_key")
    elif op == "rewrite_para":
        (k,) = [k for k, (a, b) in enumerate(zip(paras, new_paras, strict=True)) if a != b]
        assert new_paras[k].split()[-1] in ops.FILLER
    elif op == "insert_para":
        assert len(new_paras) == len(paras) + 1 and ops.NEW_PARAGRAPH in new_paras
    elif op == "delete_para":
        assert len(new_paras) == len(paras) - 1 and set(new_paras) < set(paras)
    elif op == "move_para":
        assert sorted(new_paras) == sorted(paras) and new_paras != paras
    elif op == "insert_row":
        assert len(new_rows) == len(rows) + 1 and tbl.get("rowCnt") == str(len(new_rows))
        added = [row for row in new_rows if row[0].endswith(" 추가")]
        assert len(added) == 1 and added[0][1:] in [row[1:] for row in rows]
        addrs = [
            int(a.get("rowAddr")) for tr in tbl.findall(ops.TR) for a in tr.iter(ops.CELL_ADDR)
        ]
        assert (
            addrs == sorted(addrs) and addrs[-1] == len(new_rows) - 1
        )  # 아래 행 번호를 하나씩 민다
    else:
        assert (new_paras, new_rows) == (paras, rows)


def test_operators_without_a_target_return_none():
    assert ops.apply("insert_row", hwpx(rows=None), random.Random(1)) is None
    assert (
        ops.apply(
            "digit_para", hwpx(paras=["○ 숫자가 없는 문단입니다"], rows=None), random.Random(1)
        )
        is None
    )
    with pytest.raises(ValueError):
        ops.apply("whatever", hwpx(), random.Random(1))


def segs(texts):
    return segment_document(["\n\n".join(texts)], source="att")


def test_truth_from_operator_kind_and_texts():
    a = ["가", "나", "다", "라"]
    t = derive_truth("digit_para", a, ["가", "나2", "다", "라"])
    assert t.modified == {1} and t.pairs == {0: 0, 1: 1, 2: 2, 3: 3}
    assert (
        derive_truth("digit_para", a, ["가", "나2", "다3", "라"]) is None
    )  # 고친 곳 밖이 흔들렸다
    t = derive_truth("insert_para", a, ["가", "새", "나", "다", "라"])
    assert t.added == {1} and t.pairs == {0: 0, 2: 1, 3: 2, 4: 3}
    t = derive_truth("insert_row", a, ["가", "x", "y", "나", "다", "라"])
    assert t.added == {1, 2}
    t = derive_truth("delete_para", a, ["가", "다", "라"])
    assert t.removed == {1} and t.pairs == {0: 0, 1: 2, 2: 3}
    t = derive_truth("move_para", a, ["가", "다", "라", "나"])
    assert t.pairs == {0: 0, 1: 2, 2: 3, 3: 1} and not (t.modified or t.added or t.removed)
    assert derive_truth("noop", a, a).pairs == {0: 0, 1: 1, 2: 2, 3: 3}
    assert derive_truth("noop", a, ["가"]) is None


def test_modes_differ_where_expected():
    old = segs(["○ 신청 기간은 11월 7일까지", "○ 대상은 업력 7년 이내 기업", "○ 문의는 운영팀"])
    edited = segs(["○ 신청 기간은 11월 14일까지", "○ 대상은 업력 7년 이내 기업", "○ 문의는 운영팀"])
    truth = derive_truth("digit_para", [s.text for s in old], [s.text for s in edited])
    hash_only = score_match(MODES["해시만"], old, edited, truth)
    sim = score_match(MODES["해시+유사도"], old, edited, truth)
    # 해시만은 고친 문단을 삭제 + 추가로 본다(전후 짝을 잃음), 유사도는 수정으로 잇는다
    assert (hash_only.broken, sim.broken) == (1, 0) and sim.true_changes == 1
    assert hash_only.false_changes == sim.false_changes == 0

    moved = segs(["○ 대상은 업력 7년 이내 기업", "○ 문의는 운영팀", "○ 신청 기간은 11월 7일까지"])
    truth = derive_truth("move_para", [s.text for s in old], [s.text for s in moved])
    # 원문 diff는 옮긴 문단을 지우고 새로 생긴 것으로 본다(잘못 잡음 2: 옛 자리·새 자리 한 단위로 1)
    assert score_match(MODES["원문 diff"], old, moved, truth).false_changes == 1
    assert score_match(MODES["해시+유사도"], old, moved, truth).false_changes == 0
    st = real_stats(diff_match, old, moved)
    assert st.moved_as_change == 1 and st.changed_segments == 2
    assert real_stats(MODES["해시+유사도"], old, moved).moved_as_change == 0


def test_duplicate_row_keys_mislead_the_table_key_step():
    """연번 칸(행 키)을 다른 행과 같은 번호로 바꾸면 해시 방식의 표 열쇠가 다른 행과 잇는다(파일럿에서 찾음)."""
    from noticedelta.document import Table

    def table(rows):
        return segment_document([Table(rows=rows)], source="att")

    old = table([["연번", "서류"], ["1", "신청서"], ["2", "등록증"]])
    new = table([["연번", "서류"], ["2", "신청서"], ["2", "등록증"]])
    truth = derive_truth("row_key", [s.text for s in old], [s.text for s in new])
    sim = score_match(MODES["해시+유사도"], old, new, truth)
    assert sim.missed + sim.false_changes + sim.mispaired > 0
    assert score_match(MODES["원문 diff"], old, new, truth).false_changes == 0


def test_hidden_counts_changes_whose_text_never_surfaces():
    """놓침 가운데 같은 글끼리 짝만 엇갈린 것은 글이 어딘가에서 드러난다. 아예 안 드러난 것만 hidden이다."""
    from noticedelta.matching import ChangeSet

    old = segs(["○ 첫 문단", "○ 둘째 문단"])
    new = segs(["○ 첫 문단 고침", "○ 둘째 문단"])
    truth = derive_truth("digit_para", [s.text for s in old], [s.text for s in new])

    def blind(o, n, nid):  # 아무것도 바뀌지 않았다고 하는 가짜 방식
        return ChangeSet(
            segments=[
                s.__class__(**{**s.__dict__, "lineage_id": o[k].lineage_id})
                for k, s in enumerate(n)
            ],
            unchanged=[x.lineage_id for x in o],
        )

    sc = score_match(blind, old, new, truth)
    assert sc.missed == 1 and sc.hidden == 1
    assert score_match(MODES["해시+유사도"], old, new, truth).hidden == 0


def test_inserted_copy_row_is_the_block_that_starts_with_new_text():
    """복사한 행은 첫 칸만 다르다. 처음 맞는 자리가 아니라 옛 판에 없는 글로 시작하는 덩어리가 넣은 것이다(리뷰 #85)."""
    old = ["K", "x2", "N", "y"]
    new = ["K", "x2", "K 추가", "x2", "N", "y"]
    t = derive_truth("insert_row", old, new)
    assert t.added == {2, 3} and t.pairs == {0: 0, 1: 1, 4: 2, 5: 3}
    t = derive_truth("delete_para", new, old)  # 반대로 빼기도 같은 규칙
    assert t.removed == {2, 3}
