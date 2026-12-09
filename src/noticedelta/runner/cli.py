"""러너 명령 (scripts/runner.py).

    runner.py scan   <폴더> [--db 러너.db]           한 번 훑는다
    runner.py watch  <폴더> [--db ...] [--every 60]   N초마다 훑는다(멈추려면 Ctrl+C).
                                                     VERIFY_EVERY번에 한 번은 모든 파일의 해시를 본다
    runner.py search "질문" [--db ...] [--limit 10] [--model M]   러너 안에서 찾는다(--model: 키워드+임베딩)
    runner.py embed  --model M [--db ...]            지금 판 조각 가운데 벡터가 없는 것을 임베딩한다
    runner.py serve  [--db ...] [--port 8765] [--model M]   이 기계에서만 여는 찾기·바뀐 곳 화면(serve.py)
    runner.py capture --out 폴더 --q "질문" [--q ...] --fictional [--db ...] [--model M]
                                                     그 화면을 정적 HTML로 떠 온다(발표용, capture.py).
                                                     문서 본문이 담기므로 가상 문서로 돌린 러너만 뜬다:
                                                     --fictional로 그렇다고 밝혀야 뜬다

watch에 --model을 주면 훑기마다 새 조각을 임베딩한다. 러너는 늘 민감 자료로 본다: 글이 밖으로 나가는
API 모델은 고를 수 없고 직접 돌리는 모델(uv sync --extra embed)만 쓴다.

PDF·HWP·HWPX는 마루와 같은 격리 파서로 읽는다(Docker, 또는 NOTICEDELTA_PARSER_URL). --text-only면
.txt·.md만 읽고 나머지는 실패로 센다. 출력에는 문서 이름이 나온다: 러너를 띄운 기관 안의 화면이다.

NOTICEDELTA_RUNNER_URL과 NOTICEDELTA_RUNNER_TOKEN이 있으면 훑기마다 마루에 보고한다(수와 해시만, link.py).
"""

from __future__ import annotations

import argparse
import importlib.util
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from noticedelta import embedding
from noticedelta.parsing import Parser, parser_from_env
from noticedelta.runner import capture, link, serve, vectors
from noticedelta.runner.search import hybrid, search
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


def _embedder(model: str) -> tuple[embedding.Embedder | None, str | None]:
    """러너는 늘 민감 자료로 본다. 고를 수 없는 모델이면 (None, 알릴 글)."""
    try:
        emb = embedding.get(model, sensitive=True)
    except KeyError:
        local = ", ".join(m.id for m in embedding.MODELS.values() if not m.external)
        return None, f"모르는 모델입니다: {model}. 고를 수 있는 모델: {local}"
    except embedding.NotAllowed as e:
        return None, str(e)
    if importlib.util.find_spec("fastembed") is None:  # 직접 돌리는 모델은 첫 embed 때 읽는다
        return None, f"직접 돌리는 모델({model})에는 fastembed가 필요합니다: uv sync --extra embed"
    return emb, None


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
            p.add_argument("--model")
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--db", default=DEFAULT_DB)
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--model")
    e = sub.add_parser("embed")
    e.add_argument("--db", default=DEFAULT_DB)
    e.add_argument("--model", required=True)
    v = sub.add_parser("serve")
    v.add_argument("--db", default=DEFAULT_DB)
    v.add_argument("--port", type=int, default=8765)
    v.add_argument("--model")
    c = sub.add_parser("capture")
    c.add_argument("--db", default=DEFAULT_DB)
    c.add_argument("--out", required=True)
    c.add_argument("--q", action="append", default=[], help="정해 둔 질문(여러 번)")
    c.add_argument("--model")
    c.add_argument(
        "--fictional",
        action="store_true",
        help="이 러너 DB는 가상 문서만 담는다(본문이 화면에 담긴다)",
    )
    args = ap.parse_args(argv)
    emb = None
    if getattr(args, "model", None):
        emb, why = _embedder(args.model)
        if emb is None:
            out(why)
            return 2
    if args.cmd in ("search", "embed", "serve", "capture") and not Path(args.db).is_file():
        out(f"러너 DB가 없습니다: {args.db}")  # 오타 난 경로에 빈 DB를 만들지 않는다
        return 2
    if args.cmd == "serve":
        try:
            server = serve.make_server(RunnerStore(args.db), port=args.port, embedder=emb)
        except OSError:
            out(f"포트 {args.port}를 다른 프로그램이 쓰고 있습니다. --port로 다른 포트를 고르세요.")
            return 2
        port = server.server_address[1]
        out(f"러너 화면: http://127.0.0.1:{port} (이 기계에서만 열립니다. 멈추려면 Ctrl+C)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0
    if args.cmd == "capture" and not args.fictional:
        out(
            "떠 온 화면에는 문서 본문이 담깁니다. 가상 문서로 돌린 러너만 뜹니다. 그렇다면 --fictional을 붙이세요."
        )
        return 2
    if args.cmd == "capture" and not args.q:
        out("정해 둔 질문을 --q로 하나 이상 주세요.")
        return 2
    if args.cmd == "capture":
        names = capture.capture(RunnerStore(args.db), Path(args.out), args.q, embedder=emb)
        out(f"떠 온 화면 {len(names)}개를 {args.out}에 썼습니다(지난 떠 온 화면은 지웠습니다).")
        return 0
    if args.cmd == "embed":
        store = RunnerStore(args.db)
        n = vectors.embed_pending(store, emb)
        out(
            f"임베딩한 조각 {n}개. 지금 판 조각 가운데 {vectors.count(store, emb.model)}개에 벡터가 있습니다."
        )
        return 0
    if args.cmd == "search":
        store = RunnerStore(args.db)
        if emb is None:
            hits = search(store, args.query, limit=args.limit)
        else:
            r = hybrid(store, args.query, embedder=emb, limit=args.limit)
            hits = r.hits
            if not r.used_vectors:
                out(
                    f"이 모델의 임베딩이 아직 없습니다(runner embed --model {emb.model}). 키워드로만 찾았습니다."
                )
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
        embed_note = None
        if (
            r is not None and emb is not None
        ):  # 임베딩이 안 돼도 훑기는 성공이다(키워드 검색은 된다)
            try:
                vectors.embed_pending(store, emb)
            except Exception as e:  # noqa: BLE001
                embed_note = (f"새 조각을 임베딩하지 못했습니다({type(e).__name__}). "
                              "키워드 검색은 됩니다. 다음 훑기에 다시 해 봅니다")  # fmt: skip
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
        if embed_note:
            out(embed_note)
        n += 1
        if args.cmd == "scan" or (rounds is not None and n >= rounds):
            return 0
        sleep(args.every)
