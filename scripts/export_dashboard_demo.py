"""프론트(web/)의 데모 대시보드 자료를 만든다: 데모 DB의 watch-board 대시보드를 API와 같은 코드로 뽑는다.

    uv run --extra web python scripts/export_dashboard_demo.py      # web/public/demo/dashboard.json

API 주소가 없거나 닿지 않을 때 프론트가 이 자료로 그린다. 날짜가 들어 있으니 올리기 전에 다시 만든다.
"""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sqlalchemy.orm import sessionmaker  # noqa: E402

from noticedelta import app_registry  # noqa: E402
from noticedelta.db import make_engine, models  # noqa: E402
from noticedelta.web import dashboard  # noqa: E402
from noticedelta.web.demo import WATCH_APP, seed_console_demo  # noqa: E402

OUT = ROOT / "web" / "public" / "demo" / "dashboard.json"


def export(now: datetime) -> dict:
    """빈 임시 DB에 콘솔 데모를 넣고 watch-board의 켠 판 대시보드를 API 모양으로 낸다."""
    with tempfile.TemporaryDirectory() as tmp:
        engine = make_engine(f"sqlite:///{Path(tmp) / 'demo.db'}")
        models.Base.metadata.create_all(engine)
        factory = sessionmaker(engine)
        root = Path(tmp) / "snapshots"
        seed_console_demo(factory, now=now, root=root)
        with factory() as s:
            app = app_registry.current(s, WATCH_APP)
            body = dashboard.build(s, app, now=now, root=root)
        engine.dispose()
    return body | {"enabled_version": app.version, "preview": False, "demo": True}


def main() -> None:
    body = export(datetime.now(UTC))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{OUT.relative_to(ROOT)}: 블록 {len(body['blocks'])}개")


if __name__ == "__main__":
    main()
