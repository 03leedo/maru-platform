"""러너 명령 (scripts/runner.py).

    runner.py scan   <폴더> [--db 러너.db]           한 번 훑는다
    runner.py watch  <폴더> [--db ...] [--every 60]   N초마다 훑는다(멈추려면 Ctrl+C).
                                                     VERIFY_EVERY번에 한 번은 모든 파일의 해시를 본다
    runner.py search "질문" [--db ...] [--limit 10]    러너 안에서 찾는다

PDF·HWP·HWPX는 마루와 같은 격리 파서로 읽는다(Docker, 또는 NOTICEDELTA_PARSER_URL). --text-only면
.txt·.md만 읽고 나머지는 실패로 센다. 출력에는 문서 이름이 나온다: 러너를 띄운 기관 안의 화면이다.

NOTICEDELTA_RUNNER_URL과 NOTICEDELTA_RUNNER_TOKEN이 있으면 훑기마다 마루에 보고한다(수와 해시만, link.py).
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from noticedelta.parsing import Parser, parser_from_env
from noticedelta.runner import link
from noticedelta.runner.search import search
from noticedelta.runner.store import RunnerStore
from noticedelta.runner.watch import ScanResult, scan

DEFAULT_DB = "runner.db"
RUNNER_VERSION = "0.1"
VERIFY_EVERY = 60  # 수정 시각을 지키는 복사(robocopy·rsync -t)로 들어온 다른 판도 결국 잡는다


MIN_EVERY, MAX_EVERY = (
    10.0,
    300.0,
)  # 보고 한도(runners.REPORTS_PER_MINUTE)와 콘솔의 멈춤 기준(10분) 안


def _every(value: str) -> float:
    n = float(value)
    if not MIN_EVERY <= n <= MAX_EVERY:
        raise argparse.ArgumentTypeError(f"{MIN_EVERY:g}~{MAX_EVERY:g}초 사이로 준다")
    return n


def _parser(text_only: bool) -> Parser | None:
    return None if text_only else parser_from_env()


def main(argv: Sequence[str] | None = None, *, out: Callable[[str], None] = print,
         sleep: Callable[[float], None] = time.sleep, rounds: int | None = None) -> int:  # fmt: skip
    ap = argparse.ArgumentParser(prog="runner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "watch"):
        p = sub.add_parser(name)
        p.add_argument("folder", type=Path)
        p.add_argument("--db", default=DEFAULT_DB)
        p.add_argument("--text-only", action="store_true")
        if name == "watch":
            p.add_argument("--every", type=_every, default=60.0)
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--db", default=DEFAULT_DB)
    s.add_argument("--limit", type=int, default=10)
    args = ap.parse_args(argv)
    if args.cmd == "search":
        if not Path(args.db).is_file():  # 오타 난 경로에 빈 DB를 만들지 않는다
            out(f"러너 DB가 없습니다: {args.db}")
            return 2
        hits = search(RunnerStore(args.db), args.query, limit=args.limit)
        if not hits:
            out("찾은 조각이 없습니다.")
        for h in hits:
            out(f"{h.doc} (판 {h.version}): {h.text}")
        return 0
    if not args.folder.is_dir():
        out(f"폴더가 없습니다: {args.folder}")
        return 2
    store = RunnerStore(args.db)
    parser = _parser(args.text_only)
    try:
        linked = link.from_env()
    except link.BadLink as e:
        out(str(e))
        return 2
    n = 0
    while True:
        try:
            r = scan(args.folder, store, parser=parser,
                     verify=args.cmd == "watch" and n > 0 and n % VERIFY_EVERY == 0)  # fmt: skip
        except Exception as e:  # noqa: BLE001 — 지켜보기는 다음 훑기에 다시 해 본다
            r = None
            failed = f"이번 훑기 실패({type(e).__name__}). 다음 훑기에 다시 해 봅니다"
        if linked is not None:  # 훑기가 실패해도 살아 있다고 보고한다(콘솔이 꺼진 러너와 가른다)
            try:
                said = link.send(linked, store.report(runner_version=RUNNER_VERSION))
            except Exception as e:  # noqa: BLE001
                said = f"보고를 만들지 못했습니다({type(e).__name__})"
            if said == link.REFUSED:
                linked = None  # 끊긴 러너는 더 보내지 않는다
        else:
            said = None
        if r is None:
            if said:
                out(said)
            out(failed)
        elif isinstance(r, ScanResult):
            s = store.summary()
            note = " 폴더를 못 열어 지운 문서는 이번에 처리하지 않았습니다." if r.unreadable else ""
            out(f"새 문서 {r.added}, 바뀐 문서 {r.changed}, 지운 문서 {r.removed}, 실패 {r.failed}. "
                f"지금 문서 {s['documents']}개, 조각 {s['segments']}개.{note}")  # fmt: skip
            if said:
                out(said)
        n += 1
        if args.cmd == "scan" or (rounds is not None and n >= rounds):
            return 0
        sleep(args.every)
