"""러너 v0을 띄운다. 기관 안의 폴더를 지켜보고, 판 비교하고, 러너 안에서 검색한다.

    uv run python scripts/runner.py scan   D:/공유/상담 --db data/runner.db
    uv run python scripts/runner.py watch  D:/공유/상담 --db data/runner.db --every 60
    uv run python scripts/runner.py search "다음 면담" --db data/runner.db

설계: docs/superpowers/specs/2026-12-03-runner-v0-design.md
"""

from noticedelta.runner.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
