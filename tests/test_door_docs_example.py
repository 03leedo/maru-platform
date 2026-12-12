"""LLM 문 0단계 (나) Task 7: 5분 시작 문서(docs/llm-door.md)가 실제로 돈다.

문서의 첫 파이썬 블록을 꺼내 따로 띄운 파이썬으로 돌린다. 받는 쪽은 로컬 uvicorn에 띄운 문이고,
업스트림(피클)은 httpx.MockTransport로 가짜를 단다. 독자가 넣는 것은 환경 변수 두 개뿐이다.
"""

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import sqlalchemy as sa
from sqlalchemy.orm import sessionmaker

from noticedelta import people
from noticedelta.db import make_engine, models
from noticedelta.door import keys
from noticedelta.door.apps import AgentApp, register_agent
from noticedelta.door.insight import OUTCOMES
from noticedelta.door.proxy import DoorConfig
from noticedelta.vault import Cipher
from noticedelta.web.app import create_app

uvicorn = pytest.importorskip("uvicorn")
pytest.importorskip("openai")

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "llm-door.md"
REPLY = "(가상) 상담 요약: 일정 조정 요청, 서류 보완, 다음 주 재상담"


def first_python_block(text: str) -> str:
    found = re.search(r"```python\n(.*?)```", text, re.S)
    assert found, "문서에 파이썬 블록이 없다"
    return found.group(1)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def served(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'q.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    now = datetime.now(UTC)
    seen = []

    def upstream(request):
        seen.append(json.loads(request.content))
        msg = {"role": "assistant", "content": REPLY}
        usage = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}
        return httpx.Response(200, json={"id": "x", "object": "chat.completion", "model": "m", "usage": usage,
                                         "choices": [{"index": 0, "finish_reason": "stop", "message": msg}]})  # fmt: skip

    data = {"kind": "agent", "id": "quick-start", "version": 1, "title": "(가상) 빠른 시작",
            "owner": "x", "sensitivity": "personal", "llm": {}}  # fmt: skip
    with factory() as s:
        owner, _ = people.create(s, at=now)
        register_agent(s, AgentApp.model_validate(data), by=owner.id, at=now)
        _, key = keys.issue(s, "quick-start", "서버", by=owner.id, at=now)
        s.commit()
    cfg = DoorConfig(transport=httpx.MockTransport(upstream), resolve=lambda h: ["93.184.216.34"],
                     pickle_key="pk-test", pickle_base="https://llm.pcl.kr/v1", writer_thread=False)  # fmt: skip
    app = create_app(factory, cipher=Cipher(Cipher.new_key()), door=cfg)
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        assert time.monotonic() < deadline, "uvicorn이 뜨지 않았다"
        time.sleep(0.05)
    yield SimpleNamespace(
        base=f"http://127.0.0.1:{port}/v1", key=key, factory=factory, app=app, seen=seen
    )
    server.should_exit = True
    thread.join(10)


def test_quickstart_python_block_runs(served, tmp_path):
    script = tmp_path / "quick.py"
    script.write_text(first_python_block(DOC.read_text(encoding="utf-8")), encoding="utf-8")
    env = os.environ | {"MARU_BASE_URL": served.base, "MARU_KEY": served.key,
                        "PYTHONIOENCODING": "utf-8", "NO_PROXY": "127.0.0.1,localhost"}  # fmt: skip
    out = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, encoding="utf-8",
                         timeout=60, cwd=tmp_path)  # fmt: skip
    assert out.returncode == 0, out.stderr[-3000:]
    assert REPLY in out.stdout
    assert (
        len(served.seen) == 1 and served.seen[0]["model"] == "pickle-general"
    )  # maru:default → 피클 무료
    served.app.state.door.writer.flush()
    with served.factory() as s:
        rows = list(s.scalars(sa.select(models.LlmCallRow)))
    assert [(r.outcome, r.session, r.step) for r in rows] == [("ok", "run-001", "요약")]


def test_doc_lists_every_outcome_code():
    text = DOC.read_text(encoding="utf-8")
    assert [o for o in OUTCOMES if f"`{o}`" not in text] == []


def test_doc_lists_every_error_code():
    """문이 내는 오류 code(error.code)가 문서 표에 다 있다. 코드에서 새 code를 만들면 문서도 고친다."""
    door = ROOT / "src" / "noticedelta" / "door"
    codes = set()
    for path in door.glob("*.py"):
        codes |= set(re.findall(r'Fail\(\s*\d+,\s*"([a-z_]+)"', path.read_text(encoding="utf-8")))
    assert {"invalid_api_key", "model_not_found", "blocked_budget"} <= codes
    text = DOC.read_text(encoding="utf-8")
    assert sorted(c for c in codes if f"`{c}`" not in text) == []
