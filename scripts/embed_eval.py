"""임베딩 재기: 가상 사내 문서에 바꿔 말한 질문을 던져 키워드만 / 키워드+임베딩의 recall@5와 시간을 잰다.

    uv run --extra embed python scripts/embed_eval.py demo-data/company-docs \
        demo-data/company-docs-queries.json --modes keyword,hybrid \
        --models intfloat/multilingual-e5-small,BAAI/bge-m3

맞음: 상위 5개 조각 가운데 문서가 같고 정답 글(answers) 하나가 든 조각이 있다.
러너 DB는 임시 폴더에 만들고, 모든 계산은 이 기계 안에서 한다.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from noticedelta import embedding
from noticedelta.runner import vectors
from noticedelta.runner.search import CLIP, hybrid, search
from noticedelta.runner.store import RunnerStore
from noticedelta.runner.watch import scan

K = 5


class _NoVectors:
    """벡터가 없는 모델: hybrid가 키워드(낱말 OR) 갈래만 쓴다. 임베딩이 더하는 몫을 가르려고 잰다."""

    model, dim = "none", 0

    def embed(self, texts, *, kind):  # pragma: no cover - 벡터가 없어 부르지 않는다
        return []


def _full(store: RunnerStore, h) -> str:
    """Hit.text는 화면용으로 잘려 있다. 정답은 조각 원문에서 찾는다."""
    if len(h.text) <= CLIP:
        return h.text
    row = store.db.execute(
        "select text from segments where key = ? and version = ? and substr(text, 1, ?) = ?",
        (h.doc, h.version, CLIP, h.text[:CLIP]),
    ).fetchone()
    return row[0] if row else h.text


def _hit(store: RunnerStore, hits, q: dict) -> bool:
    return any(h.doc == q["doc"] and any(a in _full(store, h) for a in q["answers"])
               for h in hits[:K])  # fmt: skip


def evaluate(folder: Path, queries: list[dict], *, mode: str, model: str | None, db: Path,
             embedder=None) -> dict:  # fmt: skip
    if mode not in ("keyword", "keyword_or", "hybrid"):
        raise ValueError(f"모르는 방식: {mode}")
    store = RunnerStore(db)
    try:
        return _run(store, folder, queries, mode=mode, model=model, embedder=embedder)
    finally:
        store.db.close()


def _run(store, folder, queries, *, mode, model, embedder) -> dict:
    t0 = time.perf_counter()
    scan(folder, store, parser=None)
    index_seconds = time.perf_counter() - t0
    embed_seconds = 0.0
    if mode == "hybrid":
        emb = embedder or embedding.get(model, sensitive=True)
        emb.embed(["준비"], kind="query")  # 모델 읽기(내려받기)는 시간에서 뺀다
        t0 = time.perf_counter()
        vectors.embed_pending(store, emb)
        embed_seconds = time.perf_counter() - t0
        find = lambda text: hybrid(store, text, embedder=emb, limit=K).hits  # noqa: E731
    elif mode == "keyword_or":
        find = lambda text: hybrid(store, text, embedder=_NoVectors(), limit=K).hits  # noqa: E731
    else:
        find = lambda text: search(store, text, limit=K)  # noqa: E731
    found, t1 = 0, time.perf_counter()
    for q in queries:
        found += _hit(store, find(q["q"]), q)
    ms = (time.perf_counter() - t1) * 1000 / max(len(queries), 1)
    return {"mode": mode, "model": model, "recall_at_5": found / max(len(queries), 1),
            "ms_per_query": ms, "index_seconds": index_seconds, "embed_seconds": embed_seconds,
            "n": len(queries)}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("queries", type=Path)
    ap.add_argument("--modes", default="keyword")
    ap.add_argument("--models", default="")
    args = ap.parse_args(argv)
    modes = args.modes.split(",")
    if "hybrid" in modes and not [m for m in args.models.split(",") if m]:
        ap.error("hybrid에는 --models가 필요합니다(예: intfloat/multilingual-e5-small)")
    queries = json.loads(args.queries.read_text(encoding="utf-8"))
    print("| 방식 | 모델 | recall@5 | ms/질문 | 색인 초 | 임베딩 초 |")
    print("|---|---|---|---|---|---|", flush=True)
    for mode in modes:
        models = [None] if mode != "hybrid" else [m for m in args.models.split(",") if m]
        for model in models:
            with tempfile.TemporaryDirectory() as tmp:
                r = evaluate(args.folder, queries, mode=mode, model=model,
                             db=Path(tmp) / "r.db")  # fmt: skip
            print(f"| {r['mode']} | {r['model'] or '-'} | {r['recall_at_5']:.2f} | "
              f"{r['ms_per_query']:.1f} | {r['index_seconds']:.1f} | {r['embed_seconds']:.1f} |", flush=True)  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
