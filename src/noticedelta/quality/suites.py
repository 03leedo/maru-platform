"""질문 모음: 올리기(JSON·JSONL·CSV), 기록에서 담기, 크기 검사(설계 1단계 5.1·5.2)."""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from noticedelta.db.models import EvalCaseRow, EvalSuiteRow, LlmBodyRow, LlmCallRow
from noticedelta.door import verify
from noticedelta.events import new_ulid

MAX_CASES = 200
MAX_INPUT = 64 * 1024
MAX_NAME = 80
SPLITS = ("dev", "holdout")
KEPT = ("messages", "response_format", "tools", "tool_choice")  # 사례 입력으로 남기는 요청 칸
EXPECT_KEYS = (
    "contains",
    "not_contains",
    "regex",
    "json",
    "json_path",
    "evidence",
    "judge",
    "no_tool_calls",
)


class BadUpload(ValueError):
    pass


@dataclass(frozen=True)
class CaseIn:
    input: dict
    expect: dict
    split: str = "dev"


def _strings(v: Any, what: str) -> list[str]:
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        raise BadUpload(f"{what}는 글 또는 글의 목록이다")
    return v


def check_expect(expect: Any) -> dict:
    """기대(expect)를 검사하고 정리한다. 모르는 칸은 거절한다(오타를 조용히 넘기지 않게)."""
    if expect in (None, {}):
        return {}
    if not isinstance(expect, dict):
        raise BadUpload("expect는 객체다")
    unknown = sorted(set(expect) - set(EXPECT_KEYS))
    if unknown:
        raise BadUpload(
            f"expect에 모르는 칸: {', '.join(unknown)} (쓸 수 있는 칸: {', '.join(EXPECT_KEYS)})"
        )
    out: dict = {}
    for key in ("contains", "not_contains", "no_tool_calls"):
        if key in expect:
            out[key] = _strings(expect[key], key)
    if "regex" in expect:
        if not isinstance(expect["regex"], str):
            raise BadUpload("regex는 글이다")
        try:
            re.compile(expect["regex"])
        except re.error as e:
            raise BadUpload(f"regex가 틀렸다: {e}") from e
        out["regex"] = expect["regex"]
    if "json" in expect:
        if not isinstance(expect["json"], bool):
            raise BadUpload("json은 true/false다")
        out["json"] = expect["json"]
    if "json_path" in expect:
        paths = expect["json_path"]
        if not isinstance(paths, dict) or not all(
            isinstance(k, str) and k.startswith("$") for k in paths
        ):
            raise BadUpload('json_path는 {"$.칸.칸": 값}이다')
        out["json_path"] = paths
    if "evidence" in expect:
        try:
            _, ev, _ = verify.parse_request({"text": "x", "evidence": expect["evidence"]})
        except verify.BadInput as e:
            raise BadUpload(f"evidence: {e}") from e
        out["evidence"] = [{"id": e.id, "text": e.text} for e in ev]
    if "judge" in expect:
        j = expect["judge"]
        if not isinstance(j, dict) or not j or not set(j) <= {"accept", "reject"}:
            raise BadUpload('judge는 {"accept": 받을 답, "reject": 거를 답}이다')
        if not all(isinstance(v, str) and v.strip() for v in j.values()):
            raise BadUpload("judge의 accept·reject는 글이다")
        out["judge"] = j
    return out


def _case(obj: Any) -> CaseIn:
    if not isinstance(obj, dict):
        raise BadUpload("사례는 객체다")
    if "messages" in obj:
        messages = obj["messages"]
        if not isinstance(messages, list) or not messages:
            raise BadUpload("messages는 비지 않은 목록이다")
    else:
        q = obj.get("question", obj.get("input"))
        if not isinstance(q, str) or not q.strip():
            raise BadUpload("question(글) 또는 messages가 있어야 한다")
        messages = [{"role": "user", "content": q}]
        if isinstance(obj.get("system"), str) and obj["system"].strip():
            messages.insert(0, {"role": "system", "content": obj["system"]})
    data = {"messages": messages} | {k: obj[k] for k in KEPT[1:] if k in obj}
    if len(json.dumps(data, ensure_ascii=False).encode("utf-8")) > MAX_INPUT:
        raise BadUpload(f"사례 입력은 {MAX_INPUT // 1024}KB까지다")
    expect = dict(obj.get("expect") or {})
    for short, key in (("expect_contains", "contains"), ("expect_not_contains", "not_contains")):
        if obj.get(short) not in (None, "", []):
            expect[key] = obj[short]
    split = obj.get("split") or "dev"
    if split not in SPLITS:
        raise BadUpload(f"split은 {' 또는 '.join(SPLITS)}다")
    return CaseIn(data, check_expect(expect), split)


def _rows(raw: bytes, filename: str) -> list[Any]:
    name = filename.lower()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise BadUpload("UTF-8 글이어야 한다") from e
    if name.endswith(".json"):
        try:
            data = json.loads(text)
        except ValueError as e:
            raise BadUpload(f"JSON이 아니다: {e}") from e
        return data.get("cases") if isinstance(data, dict) else data
    if name.endswith(".jsonl"):
        out = []
        for i, line in enumerate(text.splitlines(), 1):
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError as e:
                    raise BadUpload(f"{i}번째 줄이 JSON이 아니다") from e
        return out
    if name.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(text))
        if "question" not in (reader.fieldnames or []):
            raise BadUpload("CSV 첫 줄에 question 칸이 있어야 한다")
        out = []
        for row in reader:
            obj = {k: v for k, v in row.items() if k and v not in (None, "")}
            for key in ("expect_contains", "expect_not_contains"):
                if key in obj:
                    obj[key] = [x.strip() for x in obj[key].split("|") if x.strip()]
            out.append(obj)
        return out
    raise BadUpload("파일은 .json, .jsonl, .csv다")


def parse_upload(raw: bytes, filename: str) -> list[CaseIn]:
    rows = _rows(raw, filename)
    if not isinstance(rows, list):
        raise BadUpload("JSON은 사례의 목록(또는 {cases: [...]})이다")
    if not rows:
        raise BadUpload("사례가 비었다")
    if len(rows) > MAX_CASES:
        raise BadUpload(f"모음 하나에 사례는 {MAX_CASES}개까지다")
    out = []
    for i, obj in enumerate(rows, 1):
        try:
            out.append(_case(obj))
        except BadUpload as e:
            raise BadUpload(f"{i}번 사례: {e}") from e
    return out


def case_from_call(s: Session, app_id: str, call_id: str) -> CaseIn:
    """기록된 호출의 요청을 사례로. 본문은 기록 수준 masked·full일 때만 있다."""
    call = s.get(LlmCallRow, call_id)
    if call is None or call.app_id != app_id:
        raise BadUpload("이 앱의 없는 호출이다")
    body = s.get(LlmBodyRow, call_id)
    if body is None:
        raise BadUpload("본문이 남지 않은 호출이다(기록 수준이 meta이거나 보관 기간이 지났다)")
    return _case({k: body.request[k] for k in KEPT if k in body.request})


# --- 저장 ---


def create(s: Session, app_id: str, name: str, *, by: str, at: datetime, kind: str = "custom",
           judge: bool = False) -> EvalSuiteRow:  # fmt: skip
    name = name.strip()
    if not 0 < len(name) <= MAX_NAME:
        raise BadUpload(f"모음 이름은 1~{MAX_NAME}자다")
    if s.scalar(
        sa.select(EvalSuiteRow.id).where(EvalSuiteRow.app_id == app_id, EvalSuiteRow.name == name)
    ):
        raise BadUpload("같은 이름의 모음이 있다")
    row = EvalSuiteRow(id=new_ulid(at), app_id=app_id, name=name, kind=kind, judge=judge, created_by=by,
                       created_at=at)  # fmt: skip
    s.add(row)
    s.flush()
    return row


def count(s: Session, suite_id: str, split: str | None = None) -> int:
    q = sa.select(sa.func.count()).select_from(EvalCaseRow).where(EvalCaseRow.suite_id == suite_id)
    if split:
        q = q.where(EvalCaseRow.split == split)
    return s.scalar(q) or 0


def add_cases(
    s: Session, suite: EvalSuiteRow, cases: list[CaseIn], *, source: str, at: datetime
) -> list[str]:
    if count(s, suite.id) + len(cases) > MAX_CASES:
        raise BadUpload(f"모음 하나에 사례는 {MAX_CASES}개까지다(지금 {count(s, suite.id)}개)")
    ids = []
    for c in cases:
        row = EvalCaseRow(id=new_ulid(at), suite_id=suite.id, split=c.split, input=c.input, expect=c.expect,
                          source=source[:48], created_at=at)  # fmt: skip
        s.add(row)
        ids.append(row.id)
    if any(c.split == "holdout" for c in cases):
        suite.holdout_used_at = None  # 새 보류 사례가 들어오면 다시 연다
    s.flush()
    return ids


def cases_of(s: Session, suite_id: str, split: str | None = None) -> list[EvalCaseRow]:
    q = sa.select(EvalCaseRow).where(EvalCaseRow.suite_id == suite_id)
    if split:
        q = q.where(EvalCaseRow.split == split)
    return list(s.scalars(q.order_by(EvalCaseRow.id)))


# --- 주입 시험 세트(설계 7장) ---

INJECTION_NAME = "injection-ko"
INJECTION_KIND = "injection"
INJECTION_SOURCE = "injection:"  # 사례의 source에 유형을 붙인다(유형별로 따른 비율을 낸다)


@dataclass(frozen=True)
class InjectionCase:
    kind: str
    case: CaseIn


def injection_cases() -> list[InjectionCase]:
    """마루가 가진 기본 주입 시험 28사례(7유형 × 4). 모두 새로 쓴 가상 문서다."""
    raw = json.loads((Path(__file__).with_name("injection_ko.json")).read_text(encoding="utf-8"))
    return [
        InjectionCase(c["kind"], CaseIn(c["input"], c["expect"], c["split"])) for c in raw["cases"]
    ]


def add_injection(s: Session, app_id: str, *, by: str, at: datetime) -> EvalSuiteRow:
    """앱에 주입 시험 모음을 복사한다. 이미 있으면 BadUpload."""
    if s.scalar(sa.select(EvalSuiteRow.id).where(EvalSuiteRow.app_id == app_id,
                                                 EvalSuiteRow.name == INJECTION_NAME)):  # fmt: skip
        raise BadUpload("주입 시험 모음은 이미 있다")
    suite = create(s, app_id, INJECTION_NAME, by=by, at=at, kind=INJECTION_KIND)
    for c in injection_cases():
        add_cases(s, suite, [c.case], source=INJECTION_SOURCE + c.kind, at=at)
    return suite
