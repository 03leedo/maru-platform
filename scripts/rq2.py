"""RQ2 측정: 조각 맞추기 방식(해시만 / 해시+유사도 / 원문 diff)을 합성 정정과 실제 정정에 돌린다.

    uv run python scripts/rq2.py build      # 합성 세트 만들기: 실제 HWPX를 고쳐 격리 파서로 다시 파싱 (LLM 0)
    uv run python scripts/rq2.py measure    # 표 (합성: 정답으로 채점, 실제 정정: 비용·옮김)

운영 DB는 읽기만 한다(마이그레이션하지 않음). 고친 파일의 파싱 결과는 data/rq2/에 둔다(원문이 들어
있어 저장소에 올리지 않는다). build는 이미 있는 결과를 건너뛰므로 끊겨도 이어서 돌릴 수 있다.
설계: docs/superpowers/specs/2026-11-30-rq2-matching-design.md
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sqlalchemy as sa  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from noticedelta.blobstore import LocalBlobStore  # noqa: E402
from noticedelta.config import database_url, load_env  # noqa: E402
from noticedelta.db import make_engine  # noqa: E402
from noticedelta.db.models import Attachment  # noqa: E402
from noticedelta.evaluation import hwpx_ops as ops  # noqa: E402
from noticedelta.evaluation import load_chains  # noqa: E402
from noticedelta.evaluation.rq2 import (  # noqa: E402
    MODES,
    MatchScore,
    RealStats,
    derive_truth,
    real_stats,
    score_match,
)
from noticedelta.parsing import DockerParser, ParsedDocument, to_blocks  # noqa: E402
from noticedelta.segments import segment_document  # noqa: E402

OUT = ROOT / "data" / "rq2"
SEED = 20261130
OP_NAMES = {
    "digit_para": "문단 숫자 바꾸기",
    "digit_cell": "표 칸 숫자 바꾸기",
    "row_key": "행 머리 칸 바꾸기",
    "rewrite_para": "문단 고쳐 쓰기",
    "insert_para": "문단 넣기",
    "insert_row": "표 행 넣기",
    "delete_para": "문단 빼기",
    "move_para": "문단 옮기기",
    "noop": "그대로 다시 저장(음성)",
}


def _session():
    return sessionmaker(make_engine(database_url()))()


def build(args) -> None:
    load_env()
    OUT = Path(args.out)
    with _session() as s:
        docs = s.execute(
            sa.select(Attachment.blob_key, Attachment.mime)
            .where(
                Attachment.parse_status == "ok",
                Attachment.role == "notice",
                sa.func.lower(Attachment.filename).like("%.hwpx"),
            )
            .distinct()
            .order_by(Attachment.blob_key)
        ).all()
    OUT.mkdir(parents=True, exist_ok=True)
    # 뽑은 문서를 처음 한 번 고정한다. 이어서 돌릴 때 운영 DB가 바뀌어도(수집이 첨부를 더함) 같은 순번이
    # 같은 문서를 가리키게
    pinned = OUT / "picked.json"
    if pinned.exists():
        picked = [tuple(x) for x in json.loads(pinned.read_text("utf-8"))]
    else:
        rng = random.Random(args.seed)
        picked = [tuple(x) for x in rng.sample(docs, min(args.negatives, len(docs)))]
        pinned.write_text(json.dumps(picked), "utf-8")
    store = LocalBlobStore(ROOT / "data" / "snapshots" / "blobs")
    parser = DockerParser()
    if not parser.available():
        sys.exit("파서 이미지가 없거나 Docker가 꺼져 있습니다(noticedelta-parser)")
    manifest = []
    for d, (key, mime) in enumerate(picked):
        data = store.get(key)
        plan = [("orig", None), ("base", ops.NOOP)]
        if d < args.docs:
            plan += [(op, op) for op in ops.OPS]
        for name, op in plan:
            path = OUT / f"d{d:03d}-{name}.json"
            row = {"doc": d, "case": name, "blob": key[:12], "mime": mime, "path": path.name}
            if path.exists():
                old = json.loads(path.read_text("utf-8"))
                if old.get("blob") == key[:12]:  # 같은 문서의 결과일 때만 다시 쓴다
                    row |= {k: v for k, v in old.items() if k != "parsed"}
                    manifest.append(row)
                    continue
            if op is None:
                body, detail = data, "원본"
            else:
                try:
                    edit = ops.apply(op, data, random.Random(f"{args.seed}-{d}-{op}"))
                except (zipfile.BadZipFile, ET.ParseError, KeyError):
                    # 이름만 .hwpx이고 실제로는 다른 형식(HWP 5.0 등)이거나 깨진 묶음
                    manifest.append(row | {"status": "형식 오류"})
                    continue
                if edit is None:
                    manifest.append(row | {"status": "해당 없음"})
                    continue
                body, detail = edit.data, edit.detail
            parsed = parser.parse(body, mime)
            rec = {
                "op": op,
                "blob": key[:12],
                "detail": detail,
                "status": parsed.status,
                "parsed": parsed.to_json(),
            }
            path.write_text(json.dumps(rec, ensure_ascii=False), "utf-8")
            manifest.append(row | {k: v for k, v in rec.items() if k != "parsed"})
        if (d + 1) % 20 == 0:
            print(f"문서 {d + 1}/{len(picked)}")
    (OUT / "manifest.json").write_text(
        json.dumps(
            {"seed": args.seed, "parser": parser.image, "cases": manifest},
            ensure_ascii=False,
            indent=1,
        ),
        "utf-8",
    )
    print(f"문서 {len(picked)}개(변경 연산자 {min(args.docs, len(picked))}개 문서), 결과 {OUT}")


def _segments(path: Path):
    rec = json.loads(path.read_text("utf-8"))
    if rec.get("status") != "ok":
        return None
    return segment_document(to_blocks(ParsedDocument.from_json(rec["parsed"])), source="att")


def _ms(seconds: float) -> str:
    return f"{seconds * 1000:,.0f}"


def measure(args) -> None:
    load_env()
    OUT = Path(args.out)
    manifest = json.loads((OUT / "manifest.json").read_text("utf-8"))
    by_doc: dict[int, dict[str, dict]] = defaultdict(dict)
    for row in manifest["cases"]:
        by_doc[row["doc"]][row["case"]] = row
    totals = {m: MatchScore() for m in MODES}
    by_op: dict[tuple[str, str], MatchScore] = defaultdict(MatchScore)
    shaky: Counter = Counter()
    cases: Counter = Counter()
    skipped: Counter = Counter()
    base_failed = 0
    for _d, rows in sorted(by_doc.items()):
        base_row = rows.get("base")
        if base_row is None or base_row.get("status") != "ok":
            if base_row is not None and base_row.get("status") != "형식 오류":
                base_failed += 1
            continue
        base = _segments(OUT / base_row["path"])
        for name, row in rows.items():
            if name == "base":
                continue
            op = ops.NOOP if name == "orig" else name
            if row.get("status") != "ok":
                skipped[op] += 1
                continue
            other = _segments(OUT / row["path"])
            # 음성: 원본 그대로 파싱한 것(옛 판) 대 다시 저장한 것(새 판). 변경: 다시 저장한 것 대 고친 것
            old, new = (other, base) if name == "orig" else (base, other)
            truth = derive_truth(op, [s.text for s in old], [s.text for s in new])
            if truth is None:
                shaky[op] += 1
                continue
            cases[op] += 1
            for mode, matcher in MODES.items():
                sc = score_match(matcher, old, new, truth)
                totals[mode] = totals[mode] + sc
                by_op[(mode, op)] = by_op[(mode, op)] + sc

    print(f"## 합성 정정 (시드 {manifest['seed']}, 파서 {manifest['parser']})\n")
    status = Counter(
        (ops.NOOP if r["case"] == "base" else r["case"], r.get("status"))
        for r in manifest["cases"]
        if r["case"] != "orig"
    )
    parse_failed: Counter = Counter()
    for (op, st), n in status.items():
        if st not in ("ok", "해당 없음", "형식 오류"):
            parse_failed[op] += n
    print(
        "| 연산자 | 채점 | 파서 흔들림(뺌) | 대상 없음 | 열 수 없는 파일 | 다시 파싱 실패 |\n"
        "|---|---|---|---|---|---|"
    )
    for op in (*ops.OPS, ops.NOOP):
        print(
            f"| {OP_NAMES[op]} | {cases[op]} | {shaky[op]} | {status[(op, '해당 없음')]} "
            f"| {status[(op, '형식 오류')]} | {parse_failed[op]} |"
        )
    print(f"\n다시 저장한 판을 파싱하지 못해 통째로 뺀 문서: {base_failed}개")
    print("\n변경 연산자 + 음성 전체:\n")
    print(
        "| 방식 | 바뀐 단위 | 놓침 | 그중 글이 아예 안 드러남 | 그대로인 짝 | 잘못 잡음 | 끊긴 수정 | 잘못 이음 | 바뀌었다고 한 글자 | 시간(ms) |\n"
        "|---|---|---|---|---|---|---|---|---|---|"
    )
    for mode, sc in totals.items():
        print(
            f"| {mode} | {sc.true_changes} | {sc.missed} | {sc.hidden} | {sc.unchanged_units:,} | {sc.false_changes} "
            f"| {sc.broken} | {sc.mispaired} | {sc.changed_chars:,} | {_ms(sc.seconds)} |"
        )
    print("\n연산자별 (놓침(그중 글이 아예 안 드러남) / 잘못 잡음 / 끊긴 수정 / 잘못 이음):\n")
    print("| 연산자 | " + " | ".join(MODES) + " |\n|---|" + "---|" * len(MODES))
    for op in (*ops.OPS, ops.NOOP):
        cells = []
        for mode in MODES:
            sc = by_op[(mode, op)]
            cells.append(
                f"{sc.missed}({sc.hidden}) / {sc.false_changes} / {sc.broken} / {sc.mispaired}"
            )
        print(f"| {OP_NAMES[op]} ({cases[op]}) | " + " | ".join(cells) + " |")

    with _session() as s:
        # only_changed=False: 운영 방식(해시+유사도)으로 변경이 비었던 정정도 넣는다(다른 방식은 다를 수 있다)
        chains = load_chains(s, split=None, only_changed=False)
    events = [ev for c in chains for ev in c.events]
    print(f"\n## 실제 정정 {len(events)}건 (판이 바뀐 사업 전부, 정답 없음)\n")
    print(
        "| 방식 | 바뀌었다고 한 조각 | 정정당 중앙값 | 글자 | 옮김을 못 알아봄 | 시간 합계(ms) | 가장 긴 정정(ms) |\n"
        "|---|---|---|---|---|---|---|"
    )
    for mode, matcher in MODES.items():
        total, per_event = RealStats(), []
        for ev in events:
            # 새 판에서 읽지 못한 첨부의 옛 조각은 '삭제'가 아니라 모름이다(운영의 unknown). 비교에서 뺀다
            old = [x for x in ev.old_segments if x.lineage_id not in ev.unknown]
            st = real_stats(matcher, old, ev.change.segments)
            total = total + st
            per_event.append(st.changed_segments)
        print(
            f"| {mode} | {total.changed_segments:,} | {statistics.median(per_event):g} | {total.changed_chars:,} "
            f"| {total.moved_as_change:,} | {_ms(total.seconds)} | {_ms(total.max_seconds)} |"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--docs", type=int, default=50, help="변경 연산자를 적용할 문서 수")
    b.add_argument(
        "--negatives", type=int, default=200, help="음성(다시 저장) 문서 수. 변경 문서를 포함한다"
    )
    b.add_argument("--seed", type=int, default=SEED)
    m = sub.add_parser("measure")
    for p in (b, m):
        p.add_argument("--out", default=str(OUT), help="합성 세트 폴더 (기본 data/rq2)")
    args = ap.parse_args()
    build(args) if args.cmd == "build" else measure(args)


if __name__ == "__main__":
    main()
