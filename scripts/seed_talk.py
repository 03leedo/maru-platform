"""발표용 서버 데모를 넣는다(talk_demo). 서버에서 한 번 돌린다. 다시 돌려도 늘지 않는다.

    uv run python scripts/seed_talk.py                          # 처음: 데모 소유자 토큰을 한 번 찍는다
    TALK_OWNER_TOKEN=<토큰> uv run python scripts/seed_talk.py   # 다시: 빠진 것만 채운다

토큰은 이 터미널에만 찍힌다. 파일이나 로그에 남기지 않는다. 콘솔은 https://maru.pusan.dev 에서 연다.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from noticedelta.config import load_env, open_db  # noqa: E402
from noticedelta.talk_demo import SeedRefused, seed_talk  # noqa: E402


def main(argv: list[str] | None = None, *, factory=None, out=print) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    token = os.environ.get("TALK_OWNER_TOKEN") or None  # 명령줄에 두지 않는다(셸 기록에 남는다)
    if factory is None:
        load_env()
        _, factory = open_db()
    with factory() as s:
        try:
            done = seed_talk(s, root=ROOT, now=datetime.now(UTC), owner_token=token)
        except SeedRefused as e:
            out(f"멈췄습니다: {e}")
            return 2
        s.commit()
    out(f"앱: {', '.join(done['apps'])}. 올린 판: "
        + ", ".join(f"{k} {v}개" for k, v in done["sources"].items()))  # fmt: skip
    if done["repaired"]:
        out(f"출처 장을 고쳤습니다: {', '.join(done['repaired'])}")
    if done["token"]:
        out("데모 소유자 토큰(지금 한 번만 보입니다. 안전한 곳에 적어 두세요):")
        out(done["token"])
    else:
        out("이미 있는 것은 그대로 두었습니다.")
    out("판은 다음 수집(noticedelta-collect.timer) 때 조각과 벡터가 됩니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
