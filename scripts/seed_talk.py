"""발표용 서버 데모를 넣는다(talk_demo). 서버에서 한 번 돌린다. 다시 돌려도 늘지 않는다.

    uv run python scripts/seed_talk.py              # 처음이면 데모 소유자 토큰을 한 번 찍는다
    uv run python scripts/seed_talk.py --new-link   # 토큰을 잃었으면 같은 사람에게 새 토큰

토큰은 이 터미널에만 찍힌다. 파일이나 로그에 남기지 않는다. 콘솔은 https://maru.pusan.dev 에서 연다.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from noticedelta.config import load_env, open_db  # noqa: E402
from noticedelta.talk_demo import seed_talk  # noqa: E402


def main(argv: list[str] | None = None, *, factory=None, out=print) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--new-link", action="store_true", help="데모 소유자에게 새 토큰을 낸다")
    args = ap.parse_args(argv)
    if factory is None:
        load_env()
        _, factory = open_db()
    with factory() as s:
        done = seed_talk(s, root=ROOT, now=datetime.now(UTC), new_link=args.new_link)
        s.commit()
    out(f"앱: {', '.join(done['apps'])}. 올린 판: "
        + ", ".join(f"{k} {v}개" for k, v in done["sources"].items()))  # fmt: skip
    if done["token"]:
        out("데모 소유자 토큰(지금 한 번만 보입니다. 안전한 곳에 적어 두세요):")
        out(done["token"])
    else:
        out("토큰은 다시 찍지 않습니다(잃었으면 --new-link).")
    out("판은 다음 수집(noticedelta-collect.timer) 때 조각과 벡터가 됩니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
