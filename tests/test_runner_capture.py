"""러너 화면 떠 오기: serve가 그린 찾기·바뀐 곳 화면을 정적 HTML로. 링크는 떠 온 화면끼리 잇는다."""

import re

from test_runner_hybrid import FakeEmbedder, put

from noticedelta.runner import capture, vectors
from noticedelta.runner.store import RunnerStore


def _store(tmp_path):
    s = RunnerStore(tmp_path / "r.db")
    put(s, "contracts/a.md", ["제12조 계약 종료 사유", "납품 기한을 두 번 넘기면 끝낼 수 있다"])
    put(s, "contracts/a.md", ["제12조 계약 종료 사유", "납품 기한을 세 번 넘기면 끝낼 수 있다"],
        version_hash="h2")  # fmt: skip
    return s


def _links(page):
    return re.findall(r'href="([^"]+)"', page)


def test_capture_writes_question_and_change_pages_linked_to_each_other(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    vectors.embed_pending(s, fake)
    out = tmp_path / "out"
    names = capture.capture(s, out, ["계약 해지 조건", "납품 기한"], embedder=fake)
    assert set(names) == {
        "index.html",
        "q-1.html",
        "q-2.html",
        "changes.html",
        "change-1.html",
        "change-2.html",
    }
    q1 = (out / "q-1.html").read_text(encoding="utf-8")
    assert "제12조 계약 종료 사유" in q1
    assert "노트북에서 떠 온 화면" in q1
    assert "<form" not in q1  # 새 질문은 넣을 수 없다
    for page in names:
        for href in _links((out / page).read_text(encoding="utf-8")):
            assert href in names, (
                page,
                href,
            )  # 떠 온 화면 밖(/, /changes, 바깥)으로 가는 링크가 없다
    detail = (out / "change-1.html").read_text(encoding="utf-8")
    assert "두 번" in detail and "세 번" in detail


def test_capture_marks_the_current_question(tmp_path):
    s = _store(tmp_path)
    out = tmp_path / "out"
    capture.capture(s, out, ["계약", "납품"], embedder=None)
    q2 = (out / "q-2.html").read_text(encoding="utf-8")
    assert re.search(r'<a href="q-2.html" class="on">납품</a>', q2)
    assert "키워드로만 찾았습니다" in q2


def test_capture_escapes_question_text(tmp_path):
    s = _store(tmp_path)
    out = tmp_path / "out"
    capture.capture(s, out, ["<script>x</script>"], embedder=None)
    page = (out / "q-1.html").read_text(encoding="utf-8")
    assert "<script>" not in page


def test_cli_capture_writes_pages(tmp_path):
    from noticedelta.runner import cli

    _store(tmp_path)
    said = []
    rc = cli.main(["capture", "--db", str(tmp_path / "r.db"), "--out", str(tmp_path / "o"), "--q", "계약"],
                  out=said.append)  # fmt: skip
    assert rc == 0 and (tmp_path / "o" / "q-1.html").is_file()
    assert "가상 문서만" in said[-1]


def test_cli_capture_refuses_a_missing_db(tmp_path):
    from noticedelta.runner import cli

    said = []
    assert cli.main(["capture", "--db", str(tmp_path / "x.db"), "--out", str(tmp_path / "o")],
                    out=said.append) == 2  # fmt: skip
    assert not (tmp_path / "x.db").exists()
