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

from noticedelta.runner.search import search
from noticedelta.runner.store import RunnerStore
from noticedelta.runner.watch import scan

K = 5


def _hit(hits, q: dict) -> bool:
    return any(h.doc == q["doc"] and any(a in h.text for a in q["answers"]) for h in hits[:K])


def evaluate(folder: Path, queries: list[dict], *, mode: str, model: str | None, db: Path,
             embedder=None) -> dict:  # fmt: skip
    if mode != "keyword":
        raise ValueError(f"모르는 방식: {mode}")
    store = RunnerStore(db)
    t0 = time.perf_counter()
    scan(folder, store, parser=None)
    index_seconds = time.perf_counter() - t0
    found, t1 = 0, time.perf_counter()
    for q in queries:
        found += _hit(search(store, q["q"], limit=K), q)
    ms = (time.perf_counter() - t1) * 1000 / max(len(queries), 1)
    store.db.close()
    return {"mode": mode, "model": model, "recall_at_5": found / max(len(queries), 1),
            "ms_per_query": ms, "index_seconds": index_seconds, "n": len(queries)}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("queries", type=Path)
    ap.add_argument("--modes", default="keyword")
    ap.add_argument("--models", default="")
    args = ap.parse_args(argv)
    queries = json.loads(args.queries.read_text(encoding="utf-8"))
    runs = []
    for mode in args.modes.split(","):
        models = [None] if mode == "keyword" else [m for m in args.models.split(",") if m]
        for model in models:
            with tempfile.TemporaryDirectory() as tmp:
                runs.append(evaluate(args.folder, queries, mode=mode, model=model,
                                     db=Path(tmp) / "r.db"))  # fmt: skip
    print("| 방식 | 모델 | recall@5 | ms/질문 | 색인 초 |")
    print("|---|---|---|---|---|")
    for r in runs:
        print(f"| {r['mode']} | {r['model'] or '-'} | {r['recall_at_5']:.2f} | "
              f"{r['ms_per_query']:.1f} | {r['index_seconds']:.1f} |")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
