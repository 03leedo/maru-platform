"""팀 서비스의 LLM 호출을 고치지 않고 LLM 문에 붙여 본다 (F21). 로컬 전용: 팀 저장소에는 아무것도 쓰지 않는다.

    uv run --with python-dotenv python scripts/door_team_check.py ribbon <리본 backend 폴더> [결과.json]
    uv run --with python-dotenv python scripts/door_team_check.py neuringo [결과.json]
    uv run --with python-dotenv python scripts/door_team_check.py features

- ribbon: 리본(강원대 4팀)의 `app.agent.llm.StructuredLLMClient`를 그대로 불러, 설정 세 줄
  (CHAT_PROXY_URL·PROXY_TOKEN·OPENAI_MODEL)만 문으로 돌린다.
- neuringo: 느링고(전남대 4팀)는 Spring AI 2.0(JVM)이라 빌드하지 않고, 그 클라이언트가 보내는 모양
  (model·messages·max_completion_tokens·reasoning_effort, OpenAI 자바 SDK 머리글)을 그대로 보낸다.
- features: 피클 무료 모델이 문을 지나며 도구 호출·스트리밍·구조화 출력(json_schema)을 하는지 본다.

임시 DB(운영 dev.db 아님)에 가상 에이전트 앱을 만들고, 가상 이름 한 명을 명단에 넣는다. 업스트림은 피클
(pickle-general, 무료)이고 키는 .env의 PICKLE_API_KEY다(출력하지 않는다). 상류로 나간 본문에 실명이 있었는지,
돌아온 답에 실명이 되돌아왔는지, 호출 기록 한 줄을 결과로 낸다.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
import sqlalchemy as sa
from dotenv import dotenv_values
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from noticedelta import people  # noqa: E402
from noticedelta.db import make_engine, models  # noqa: E402
from noticedelta.db.models import LlmBodyRow, LlmCallRow  # noqa: E402
from noticedelta.door import app_secrets, keys  # noqa: E402
from noticedelta.door.apps import AgentApp, register_agent  # noqa: E402
from noticedelta.door.proxy import DoorConfig  # noqa: E402
from noticedelta.door.spec import DEFAULT_ALIAS  # noqa: E402
from noticedelta.vault import Cipher  # noqa: E402
from noticedelta.web.app import create_app  # noqa: E402

CASES = {
    "ribbon": {
        "person": {"full": "한가람", "aliases": ["가람이"]},
        "messages": [
            {
                "role": "system",
                "content": "너는 상담 기록을 한 문장으로 요약한다. 학생 이름을 넣어 요약한다.",
            },
            {
                "role": "user",
                "content": "가람이가 오늘 상담에서 학교 적응이 어렵다고 했다. 한가람 학생은 다음 주에 다시 온다.",
            },
        ],
    },
    "neuringo": {
        "person": {"full": "박서윤", "aliases": ["서윤이"]},
        "messages": [
            {"role": "system", "content": "너는 아이의 말하기 연습 리포트를 두 문장으로 쓴다."},
            {
                "role": "user",
                "content": "서윤이는 오늘 역할놀이에서 인사말을 세 번 먼저 꺼냈다. 박서윤 어린이는 질문에 답하는 시간이 줄었다.",
            },
        ],
    },
}


def door(case: str):
    pickle_key = dotenv_values(ROOT.parent / "noticedelta" / ".env").get(
        "PICKLE_API_KEY"
    ) or dotenv_values(ROOT / ".env").get("PICKLE_API_KEY")
    if not pickle_key:
        raise SystemExit(".env에 PICKLE_API_KEY가 없다")
    engine = make_engine(f"sqlite:///{Path(tempfile.mkdtemp()) / 'door.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    cipher = Cipher(Cipher.new_key())
    now = datetime.now(UTC)
    app_id = f"{case}-local"
    with factory() as s:
        owner, _ = people.create(s, at=now)
        agent = {"kind": "agent", "id": app_id, "version": 1, "title": f"{case} 로컬 검증", "owner": "x",
                 "sensitivity": "personal", "llm": {"record": "masked"}}  # fmt: skip
        register_agent(s, AgentApp.model_validate(agent), by=owner.id, at=now)
        app_secrets.put_names(s, cipher, app_id, [CASES[case]["person"]], by=owner.id, at=now)
        _, key = keys.issue(s, app_id, "로컬", by=owner.id, at=now)
        s.commit()
    app = create_app(
        factory, cipher=cipher, door=DoorConfig(pickle_key=pickle_key, writer_thread=False)
    )
    return app, factory, key


async def ribbon(app, key: str, backend: Path) -> tuple[str, dict]:
    sys.path.insert(0, str(backend))
    from app.agent.llm import StructuredLLMClient  # 리본 코드 그대로
    from pydantic import BaseModel

    class Reply(BaseModel):
        summary: str
        follow_up: bool

    # 리본 쪽에서 바꾼 것: 이 설정 세 줄뿐(코드 0줄)
    env = {
        "CHAT_PROXY_URL": "http://127.0.0.1/v1",
        "PROXY_TOKEN": key,
        "OPENAI_MODEL": DEFAULT_ALIAS,
    }
    async with StructuredLLMClient.from_env(
        environ=env, transport=httpx.ASGITransport(app=app)
    ) as client:
        reply = await client.generate(Reply, CASES["ribbon"]["messages"], schema_name="reply")
    return reply.summary, {}


async def neuringo(app, key: str) -> tuple[str, dict]:
    body = {"model": DEFAULT_ALIAS, "max_completion_tokens": 2000, "reasoning_effort": "low", "stream": False,
            "messages": CASES["neuringo"]["messages"]}  # fmt: skip
    headers = {
        "Authorization": f"Bearer {key}",
        "X-Stainless-Lang": "java",
        "User-Agent": "OpenAI/Java 4.0.0",
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://door"
    ) as c:
        r = await c.post("/v1/chat/completions", json=body, headers=headers, timeout=300)
        no_v1 = await c.post("/chat/completions", json=body, headers=headers)
    text = r.json()["choices"][0]["message"]["content"] if r.status_code == 200 else r.text[:300]
    return text, {"status": r.status_code, "without_v1_prefix": no_v1.status_code}


async def features(app, key: str) -> tuple[str, dict]:
    h = {"Authorization": f"Bearer {key}"}
    msg = [{"role": "user", "content": "가람이의 다음 상담을 12월 18일로 잡아 줘."}]
    tool = [{"type": "function", "function": {"name": "book", "description": "상담 예약", "parameters": {
        "type": "object", "properties": {"student": {"type": "string"}, "date": {"type": "string"}},
        "required": ["student", "date"]}}}]  # fmt: skip
    schema = {"type": "json_schema", "json_schema": {"name": "r", "strict": True, "schema": {
        "type": "object", "properties": {"student": {"type": "string"}}, "required": ["student"],
        "additionalProperties": False}}}  # fmt: skip
    out: dict = {}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://door", timeout=300
    ) as c:
        r = await c.post(
            "/v1/chat/completions",
            headers=h,
            json={"model": DEFAULT_ALIAS, "messages": msg, "tools": tool},
        )
        m = r.json()["choices"][0]["message"] if r.status_code == 200 else {}
        fn = (m.get("tool_calls") or [{}])[0].get("function", {})
        out["tools"] = {
            "status": r.status_code,
            "called": bool(m.get("tool_calls")),
            "args": fn.get("arguments"),
        }
        chunks, text = 0, ""
        body = {"model": DEFAULT_ALIAS, "messages": msg, "stream": True}
        async with c.stream("POST", "/v1/chat/completions", headers=h, json=body) as s:
            async for line in s.aiter_lines():
                if line.startswith("data:") and "[DONE]" not in line:
                    chunks += 1
                    for ch in json.loads(line[5:]).get("choices", []):
                        text += (ch.get("delta") or {}).get("content") or ""
        out["stream"] = {"status": s.status_code, "chunks": chunks}
        r = await c.post("/v1/chat/completions", headers=h,
                         json={"model": DEFAULT_ALIAS, "messages": msg, "response_format": schema})  # fmt: skip
        content = r.json()["choices"][0]["message"]["content"] if r.status_code == 200 else ""
        try:
            out["json_schema"] = {"status": r.status_code, "parsed": json.loads(content)}
        except ValueError:
            out["json_schema"] = {"status": r.status_code, "parsed": None}
    return text, out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # 윈도 콘솔(cp949)이 못 쓰는 글자가 답에 섞인다
    case = sys.argv[1]
    app, factory, key = door("ribbon" if case == "features" else case)
    if case == "ribbon":
        text, extra = asyncio.run(ribbon(app, key, Path(sys.argv[2])))
        out = sys.argv[3] if len(sys.argv) > 3 else None
    else:
        text, extra = asyncio.run(neuringo(app, key) if case == "neuringo" else features(app, key))
        out = sys.argv[2] if len(sys.argv) > 2 else None
    app.state.door.writer.flush()
    name = CASES["ribbon" if case == "features" else case]["person"]["full"][1:]
    with factory() as s:
        calls = s.scalars(sa.select(LlmCallRow)).all()
        sent = json.dumps([b.request for b in s.scalars(sa.select(LlmBodyRow))], ensure_ascii=False)
    result = {"reply": text, "real_name_in_reply": name in text, "real_name_sent_upstream": name in sent, **extra,
              "calls": [{"outcome": c.outcome, "upstream": c.upstream, "model": c.model, "input": c.input_tokens,
                         "output": c.output_tokens, "mask": c.mask_counts, "elapsed_ms": c.elapsed_ms,
                         "stream": c.stream, "ttft_ms": c.ttft_ms}
                        for c in calls]}  # fmt: skip
    if out:
        Path(out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
