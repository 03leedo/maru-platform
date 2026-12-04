"""러너 v0 (docs/superpowers/specs/2026-12-03-runner-v0-design.md): 폴더 지켜보기, 판 비교, 러너 안 검색."""

import contextlib
import json
import os

import pytest

from noticedelta.parsing import ParsedDocument, ParserUnavailable
from noticedelta.runner.search import search
from noticedelta.runner.store import RunnerStore
from noticedelta.runner.watch import scan

PDF = b"%PDF-1.7 fake|"


class Versions:
    """파일 내용 뒤쪽 이름으로 다른 문서를 돌려주는 가짜 파서."""

    def __init__(self, docs):
        self.docs, self.calls = docs, 0

    def parse(self, data, mime):
        self.calls += 1
        name = data.split(b"|")[-1].decode()
        if name == "broken":
            raise ParserUnavailable("down")
        return ParsedDocument("ok", "fake", "1", blocks=self.docs[name])


def para(text):
    return {"type": "paragraph", "text": text, "level": None, "page": 1}


DOCS = {
    "v1": [para("상담 일지: 첫 면담에서 불면 호소"), para("다음 면담은 12월 10일")],
    "v2": [para("상담 일지: 첫 면담에서 불면 호소"), para("다음 면담은 12월 17일로 미룸")],
}


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "shared"
    root.mkdir()
    return root, RunnerStore(tmp_path / "runner.db")


def test_new_file_becomes_version_one_and_is_searchable(folder):
    root, store = folder
    (root / "memo.txt").write_text("보호자 연락: 어머니가 오후에 방문 예정", encoding="utf-8")
    out = scan(root, store, parser=None)
    assert out.added == 1 and out.changed == 0 and out.failed == 0
    hits = search(store, "어머니가")
    assert [h.doc for h in hits] == ["memo.txt"] and hits[0].version == 1
    assert "어머니가" in hits[0].text


def test_same_file_is_skipped_and_edited_file_gets_a_new_version_with_counts(folder):
    root, store = folder
    parser = Versions(DOCS)
    (root / "a.pdf").write_bytes(PDF + b"v1")
    scan(root, store, parser=parser)
    again = scan(root, store, parser=parser)
    assert again.added == again.changed == 0 and parser.calls == 1  # 해시가 같으면 다시 읽지 않는다
    (root / "a.pdf").write_bytes(PDF + b"v2")
    out = scan(root, store, parser=parser)
    assert out.changed == 1
    change = store.changes(limit=1)[0]
    assert (change.version, change.modified, change.added, change.removed) == (2, 1, 0, 0)
    assert [h.version for h in search(store, "12월 17일")] == [2]
    assert search(store, "12월 10일") == []  # 옛 판의 조각은 나오지 않는다


def test_deleted_files_leave_the_index(folder):
    root, store = folder
    (root / "gone.md").write_text("퇴원 요약: 약 복용 지속", encoding="utf-8")
    scan(root, store, parser=None)
    (root / "gone.md").unlink()
    out = scan(root, store, parser=None)
    assert out.removed == 1 and search(store, "퇴원 요약") == []
    assert store.summary()["documents"] == 0


def test_only_allowed_files_inside_the_folder_are_read(folder, tmp_path):
    root, store = folder
    (root / "photo.jpg").write_bytes(b"\xff\xd8")
    (root / ".hidden.txt").write_text("숨긴 파일 내용입니다", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("폴더 밖의 비밀 문서", encoding="utf-8")
    with contextlib.suppress(
        OSError, NotImplementedError
    ):  # 윈도우에서 못 만들면 이 갈래는 건너뛴다
        os.symlink(outside, root / "link.txt")
    sub = root / "sub"
    sub.mkdir()
    (sub / "deep.txt").write_text("하위 폴더의 문서 내용", encoding="utf-8")
    out = scan(root, store, parser=None)
    assert out.added == 1 and search(store, "하위 폴더") and not search(store, "폴더 밖의")
    assert [d for d in store.documents()] == ["sub/deep.txt"]


def test_one_bad_file_does_not_stop_the_others(folder):
    root, store = folder
    (root / "bad.pdf").write_bytes(PDF + b"broken")
    (root / "ok.txt").write_text("정상 문서 내용입니다", encoding="utf-8")
    out = scan(root, store, parser=Versions(DOCS))
    assert out.failed == 1 and out.added == 1 and search(store, "정상 문서")
    retry = scan(root, store, parser=Versions(DOCS))
    assert retry.failed == 1  # 실패한 파일은 다음 훑기에 다시 시도한다


def test_short_queries_fall_back_and_results_are_clipped(folder):
    root, store = folder
    (root / "long.txt").write_text("불면 " + "가" * 2000, encoding="utf-8")
    scan(root, store, parser=None)
    hits = search(store, "불면")  # 2글자: trigram 색인 대신 LIKE
    assert hits and len(hits[0].text) <= 401


def test_summary_and_changes_carry_no_names_or_text(folder):
    root, store = folder
    (root / "김환자_상담.txt").write_text("민감한 상담 내용", encoding="utf-8")
    scan(root, store, parser=None)
    report = store.report(runner_version="0.1")
    raw = json.dumps(report, ensure_ascii=False)
    assert "김환자" not in raw and "상담 내용" not in raw
    assert report["documents"] == 1 and report["segments"] >= 1
    assert len(report["changes"][0]["doc"]) == 16  # 경로 대신 해시


def test_cli_scans_watches_and_searches(folder, tmp_path):
    from noticedelta.runner.cli import main

    root, _ = folder
    db = str(tmp_path / "cli.db")
    (root / "memo.txt").write_text("다음 면담은 금요일 오후", encoding="utf-8")
    lines: list[str] = []
    assert main(["scan", str(root), "--db", db, "--text-only"], out=lines.append) == 0
    assert lines[-1].startswith("새 문서 1,")
    naps: list[float] = []
    main(["watch", str(root), "--db", db, "--text-only", "--every", "15"], out=lines.append,
         sleep=naps.append, rounds=2)  # fmt: skip
    assert naps == [15.0] and lines[-1].startswith("새 문서 0, 바뀐 문서 0")
    lines.clear()
    main(["search", "면담은", "--db", db], out=lines.append)
    assert lines == ["memo.txt (판 1): 다음 면담은 금요일 오후"]
    assert main(["scan", str(root / "nope"), "--db", db], out=lines.append) == 2


# --- 리뷰(PR 103)에서 나온 경우들 ---


def test_unreadable_folder_does_not_wipe_the_index(folder, monkeypatch):
    root, store = folder
    (root / "a.txt").write_text("지워지면 안 되는 문서", encoding="utf-8")
    scan(root, store, parser=None)
    from noticedelta.runner import watch

    def broken_walk(top, onerror=None, **kw):
        if onerror:
            onerror(PermissionError("공유 폴더가 끊김"))
        return iter(())

    monkeypatch.setattr(watch.os, "walk", broken_walk)
    out = scan(root, store, parser=None)
    assert out.removed == 0 and store.summary()["documents"] == 1
    monkeypatch.undo()
    root.rename(root.with_name("moved"))  # 폴더 자체가 안 보일 때도
    out = scan(root, store, parser=None)
    assert out.removed == 0 and store.summary()["documents"] == 1


def test_report_refs_are_keyed_per_runner_not_a_plain_hash(folder, tmp_path):
    import hashlib

    root, store = folder
    (root / "김환자_상담.txt").write_text("민감한 상담 내용", encoding="utf-8")
    scan(root, store, parser=None)
    other = RunnerStore(tmp_path / "other.db")
    scan(root, other, parser=None)
    mine, theirs = (s.report(runner_version="0.1")["changes"][0]["doc"] for s in (store, other))
    plain = hashlib.sha256("김환자_상담.txt".encode()).hexdigest()[:16]
    assert len(mine) == 16 and mine != plain and mine != theirs
    assert (
        RunnerStore(tmp_path / "runner.db").report(runner_version="0.1")["changes"][0]["doc"]
        == mine
    )


def test_same_size_and_mtime_edit_right_after_a_scan_is_still_seen(folder):
    root, store = folder
    f = root / "note.txt"
    f.write_text("다음 면담은 월요일 오전", encoding="utf-8")
    scan(root, store, parser=None)
    st = f.stat()
    f.write_text("다음 면담은 화요일 오전", encoding="utf-8")  # 같은 길이
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    out = scan(root, store, parser=None)
    assert out.changed == 1 and search(store, "화요일")


def test_verify_rehashes_old_files_with_preserved_mtime(folder):
    root, store = folder
    f = root / "old.txt"
    f.write_text("보관 문서 첫째 판입니다", encoding="utf-8")
    os.utime(f, (1_000_000, 1_000_000))  # 오래된 시각
    scan(root, store, parser=None)
    f.write_text("보관 문서 둘째 판입니다", encoding="utf-8")
    os.utime(f, (1_000_000, 1_000_000))  # 시각을 지키는 복사
    assert scan(root, store, parser=None).changed == 0
    assert scan(root, store, parser=None, verify=True).changed == 1


def test_cp949_text_files_are_read_and_undecodable_ones_fail(folder):
    root, store = folder
    (root / "상담.txt").write_bytes("보호자 면담 기록".encode("cp949"))
    (root / "bom.md").write_bytes("﻿머리표 있는 문서".encode())
    (root / "junk.txt").write_bytes(b"\xff\xfe\xfa\xfb" * 10)
    out = scan(root, store, parser=None)
    assert search(store, "보호자 면담") and search(store, "머리표 있는")
    assert out.failed == 1 and "junk.txt" not in store.documents()


def test_unexpected_error_on_one_file_is_counted_and_scan_finishes(folder):
    root, store = folder

    class Boom:
        def parse(self, data, mime):
            raise RuntimeError("파서 안에서 예상 못 한 오류")

    (root / "bad.pdf").write_bytes(PDF + b"x")
    (root / "ok.txt").write_text("정상 문서 내용입니다", encoding="utf-8")
    out = scan(root, store, parser=Boom())
    assert out.failed == 1 and out.added == 1 and store.meta("last_scan")


def test_watch_survives_a_failing_round(folder, tmp_path, monkeypatch):
    from noticedelta.runner import cli

    root, _ = folder
    calls = []

    def flaky(*a, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database is locked")
        return cli.ScanResult()

    monkeypatch.setattr(cli, "scan", flaky)
    lines: list[str] = []
    rc = cli.main(["watch", str(root), "--db", str(tmp_path / "w.db"), "--text-only", "--every", "10"],
                  out=lines.append, sleep=lambda s: None, rounds=2)  # fmt: skip
    assert rc == 0 and len(calls) == 2 and "실패" in lines[0]


def test_file_is_read_once_and_parsed_from_the_hashed_bytes(folder, monkeypatch):
    root, store = folder
    (root / "a.pdf").write_bytes(PDF + b"v1")
    from pathlib import Path

    real = Path.read_bytes
    reads = []
    monkeypatch.setattr(Path, "read_bytes", lambda self: reads.append(self.name) or real(self))
    scan(root, store, parser=Versions(DOCS))
    assert reads == ["a.pdf"]


def test_unchanged_segments_do_not_bump_the_version(folder):
    root, store = folder
    docs = {"v1": DOCS["v1"], "v1b": DOCS["v1"]}  # 바이트는 다르고 조각은 같다(메타데이터만 바뀜)
    (root / "a.pdf").write_bytes(PDF + b"v1")
    scan(root, store, parser=Versions(docs))
    (root / "a.pdf").write_bytes(PDF + b"v1b")
    out = scan(root, store, parser=Versions(docs))
    assert out.changed == 0 and out.unchanged == 1
    assert [c.version for c in store.changes()] == [1]
    assert scan(root, store, parser=Versions(docs)).unchanged == 1


def test_cli_rejects_missing_db_for_search_and_bad_intervals(folder, tmp_path):
    from noticedelta.runner.cli import main

    root, _ = folder
    lines: list[str] = []
    missing = tmp_path / "runer.db"
    assert main(["search", "면담", "--db", str(missing)], out=lines.append) == 2
    assert not missing.exists()
    assert main(["scan", str(root / "nope"), "--db", str(missing)], out=lines.append) == 2
    assert not missing.exists()
    with pytest.raises(SystemExit):
        main(["watch", str(root), "--every", "0"], out=lines.append)
