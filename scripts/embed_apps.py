"""검색에 임베딩을 켠 앱의 출처 조각 벡터를 채운다. 수집 뒤에 한 번 돈다(noticedelta-collect.service).

    uv run --extra embed python scripts/embed_apps.py

fastembed가 없으면(--extra embed 없이 깐 서버) 한 줄 알리고 끝낸다. 그 앱은 키워드로만 찾는다.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from noticedelta.app_search import default_embedder_for, fill_apps  # noqa: E402
from noticedelta.config import load_env, open_db  # noqa: E402


def main(argv: list[str] | None = None, *, factory=None, embedder_for=None, out=print) -> int:
    if embedder_for is None and importlib.util.find_spec("fastembed") is None:
        out(
            "fastembed가 없어 임베딩을 건너뜁니다(uv sync --extra embed). 앱 검색은 키워드로만 합니다."
        )
        return 0
    if factory is None:
        load_env()
        _, factory = open_db()
    with factory() as s:
        done = fill_apps(s, embedder_for or default_embedder_for())
        s.commit()
    out("임베딩한 조각: " + (", ".join(f"{a} {n}개" for a, n in done.items()) or "없음"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
