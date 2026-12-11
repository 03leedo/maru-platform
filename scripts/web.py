"""판정 화면을 띄운다 (작업 목록 7번).

    uv sync --extra web --extra mcp     # 원격 MCP(NOTICEDELTA_MCP_HTTP=1)를 켜려면 mcp가 필요하다
    uv run python scripts/web.py --demo     # data/demo.db에 가상 사업 셋과 콘솔 데모를 넣고 띄운다
    uv run python scripts/web.py            # .env의 DATABASE_URL(기본 sqlite:///data/dev.db)

http://127.0.0.1:8000 은 마루 소개 홈이다. /grants 에서 조건을 넣으면 개인 링크가 생기고, 콘솔은
/p/<토큰>/console, 앱의 앞문은 /a/<앱>이다. NOTICEDELTA_MCP_HTTP=1이면 원격 MCP(/mcp)도 연다(docs/mcp.md). 실제 공고는 AI 추출(5번)을 붙인 뒤에
자격 규칙이 생기므로, 그 전에는 --demo로 확인한다.
NOTICEDELTA_DOOR=1이면 OpenAI 호환 LLM 문(/v1/chat/completions 등)도 연다.
"""

from __future__ import annotations

import argparse
import os
from datetime import UTC, date, datetime
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
from noticedelta.config import load_env, open_db  # noqa: E402
from noticedelta.door.proxy import DoorConfig  # noqa: E402
from noticedelta.web.app import create_app  # noqa: E402
from noticedelta.web.demo import seed_console_demo, seed_demo  # noqa: E402
from noticedelta.web.redirects import front_redirect  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="가상 사업이 든 data/demo.db로 띄운다")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1", help="컨테이너에서는 0.0.0.0")
    args = ap.parse_args()
    load_env()
    _, factory = open_db(f"sqlite:///{ROOT / 'data' / 'demo.db'}" if args.demo else None)
    snapshots = link = None
    front = os.environ.get("NOTICEDELTA_FRONT_URL") or None
    if args.demo:
        with factory() as s:
            print(f"가상 사업 {seed_demo(s, date.today())}개를 넣었습니다")
            s.commit()
        snapshots = ROOT / "data" / "demo-snapshots"  # 데모의 수집 기록(가상)
        link = seed_console_demo(factory, now=datetime.now(UTC), root=snapshots)
        if front:  # 프론트의 콘솔(토큰은 # 뒤). 그 프론트가 이 데모 백엔드를 부를 때만 열린다
            print(f"데모 콘솔: {front_redirect(link, '', front)}")
            print(
                f"  (그 프론트의 NEXT_PUBLIC_API_URL이 http://{args.host}:{args.port} 이어야 합니다)"
            )
        else:
            print(f"데모 콘솔: http://{args.host}:{args.port}{link}")
    app = create_app(
        factory,
        metrics_token=os.environ.get("NOTICEDELTA_METRICS_TOKEN"),
        contact=os.environ.get("NOTICEDELTA_CONTACT"),
        snapshots=snapshots,
        demo_link=link,
        # 원격 MCP(/mcp): 앱 소유자·관리자와 허락한 사람(사람 id를 쉼표로)만. docs/mcp.md
        mcp=os.environ.get("NOTICEDELTA_MCP_HTTP") == "1",
        mcp_allow={
            p.strip() for p in os.environ.get("NOTICEDELTA_MCP_ALLOW", "").split(",") if p.strip()
        },
        # 떼어 낸 프론트(web/, Vercel): 주소가 있으면 / 는 그리로 가고, 대시보드 API의 CORS를 연다
        front_url=front,
        front_origins=[
            o.strip()
            for o in os.environ.get("NOTICEDELTA_FRONT_ORIGINS", "").split(",")
            if o.strip()
        ],
        # 배포 신호(POST /api/deploy-hook): GitHub Actions가 서명해 부른다. 없으면 닫힌다
        deploy_secret=os.environ.get("NOTICEDELTA_DEPLOY_SECRET") or None,
        # LLM 문(/v1/*, docs/superpowers/specs/2026-12-11-phase0-llm-door-design.md). 피클 키는 PICKLE_API_KEY
        door=DoorConfig.from_env() if os.environ.get("NOTICEDELTA_DOOR") == "1" else None,
    )
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
