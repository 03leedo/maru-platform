""".env.example: load_env는 줄 끝 주석을 떼지 않는다. 값 줄에 설명을 붙이면 설명이 값이 된다."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_env_example_has_no_inline_comments_after_values():
    bad = []
    for n, line in enumerate((ROOT / ".env.example").read_text(encoding="utf-8").splitlines(), 1):
        body = line.lstrip("# ").strip()  # 주석 처리한 값 줄도 #를 지우면 그대로 값 줄이 된다
        if re.match(r"^[A-Z][A-Z0-9_]*=", body) and re.search(r"\s#", body):
            bad.append(f"{n}: {line}")
    assert not bad, "설명은 윗줄 주석으로: " + "; ".join(bad)


def test_load_env_keeps_what_follows_the_equals_sign(tmp_path, monkeypatch):
    from noticedelta.config import load_env

    monkeypatch.delenv("AX_TEST_VALUE", raising=False)
    (tmp_path / ".env").write_text("AX_TEST_VALUE=abc  # 설명\n", encoding="utf-8")
    load_env(tmp_path / ".env")
    import os

    assert (
        os.environ["AX_TEST_VALUE"] == "abc  # 설명"
    )  # 그래서 .env.example에 줄 끝 주석을 두지 않는다
