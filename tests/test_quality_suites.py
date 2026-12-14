"""1단계 (나) Task 3: 질문 모음 올리기·기록에서 담기·크기 검사."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import sessionmaker

from noticedelta.db import make_engine, models
from noticedelta.door import record
from noticedelta.quality import suites
from noticedelta.quality.suites import BadUpload, CaseIn

AT = datetime(2026, 12, 14, 3, 0, tzinfo=UTC)


def _factory(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 's.db'}")
    models.Base.metadata.create_all(engine)
    return sessionmaker(engine)


def test_json_list_with_shorthands():
    raw = json.dumps([
        {"question": "반품 기한은?", "system": "상담원이다", "expect_contains": "7일", "split": "holdout"},
        {"messages": [{"role": "user", "content": "배송비?"}], "expect": {"not_contains": ["무료"]},
         "response_format": {"type": "json_object"}},
    ], ensure_ascii=False).encode()  # fmt: skip
    a, b = suites.parse_upload(raw, "cases.json")
    assert a == CaseIn(
        input={
            "messages": [
                {"role": "system", "content": "상담원이다"},
                {"role": "user", "content": "반품 기한은?"},
            ]
        },
        expect={"contains": ["7일"]},
        split="holdout",
    )
    assert b.input["response_format"] == {"type": "json_object"} and b.split == "dev"


def test_jsonl_and_csv():
    jl = b'{"question": "a"}\n\n{"question": "b", "expect_not_contains": ["x", "y"]}\n'
    assert [c.expect for c in suites.parse_upload(jl, "c.jsonl")] == [
        {},
        {"not_contains": ["x", "y"]},
    ]
    csv = "question,expect_contains,split\n반품 기한은?,7일|영업일,dev\n교환은?,,holdout\n".encode(
        "utf-8-sig"
    )
    got = suites.parse_upload(csv, "c.csv")
    assert got[0].expect == {"contains": ["7일", "영업일"]} and got[1].split == "holdout"
    assert got[1].expect == {}


@pytest.mark.parametrize(
    ("raw", "name", "why"),
    [
        (b"{not json", "c.json", "JSON"),
        (b'[{"expect_contains": "x"}]', "c.json", "1번"),
        (b'[{"question": "a", "split": "test"}]', "c.json", "split"),
        (b'[{"question": "a", "expect": {"regex": "("}}]', "c.json", "regex"),
        (b'[{"question": "a", "expect": {"color": "red"}}]', "c.json", "color"),
        (b"title\nx\n", "c.csv", "question"),
        (b"[]", "c.json", "비었"),
        (b"x", "c.txt", "json"),
    ],
)
def test_bad_uploads_say_why(raw, name, why):
    with pytest.raises(BadUpload, match=why):
        suites.parse_upload(raw, name)


def test_case_input_size_limit():
    big = json.dumps([{"question": "가" * 70_000}]).encode()
    with pytest.raises(BadUpload, match="64"):
        suites.parse_upload(big, "c.json")


def test_suite_case_limit_and_holdout_reopens(tmp_path):
    factory = _factory(tmp_path)
    with factory() as s:
        suite = suites.create(s, "a", "반품", by="p", at=AT)
        suite.holdout_used_at = AT
        suites.add_cases(s, suite, [CaseIn({"messages": [{"role": "user", "content": "q"}]}, {}, "holdout")],
                         source="upload", at=AT)  # fmt: skip
        assert suite.holdout_used_at is None  # 새 보류 사례가 들어오면 다시 연다
        many = [
            CaseIn({"messages": [{"role": "user", "content": str(i)}]}, {}, "dev")
            for i in range(200)
        ]
        with pytest.raises(BadUpload, match="200"):
            suites.add_cases(s, suite, many, source="upload", at=AT)
        with pytest.raises(BadUpload, match="이름"):
            suites.create(s, "a", "반품", by="p", at=AT)


def test_case_from_call_needs_a_body(tmp_path):
    factory = _factory(tmp_path)
    with factory() as s:
        s.add(record.Call(id="01K000000000000000000000C1", app_id="a", app_version=1, created_at=AT,
                          outcome="ok").row())  # fmt: skip
        s.add(record.Call(id="01K000000000000000000000C2", app_id="a", app_version=1, created_at=AT,
                          outcome="ok").row())  # fmt: skip
        s.add(models.LlmBodyRow(call_id="01K000000000000000000000C2", level="masked", expires_at=AT,
                                request={"model": "maru:default", "stream": True, "user": "u1",
                                         "messages": [{"role": "user", "content": "반품 기한은?"}]},
                                response={}))  # fmt: skip
        s.commit()
        with pytest.raises(BadUpload, match="본문"):
            suites.case_from_call(s, "a", "01K000000000000000000000C1")
        with pytest.raises(BadUpload, match="없는 호출"):
            suites.case_from_call(s, "b", "01K000000000000000000000C2")
        got = suites.case_from_call(s, "a", "01K000000000000000000000C2")
    assert got.input == {"messages": [{"role": "user", "content": "반품 기한은?"}]}
    assert got.expect == {} and got.split == "dev"
