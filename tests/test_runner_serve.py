"""러너 로컬 화면: 127.0.0.1에서만, 검색과 바뀐 곳 보기. 가짜 임베더만 쓴다."""

import threading
import urllib.parse
import urllib.request

from test_runner_hybrid import FakeEmbedder, put, seg

from noticedelta.runner import serve, vectors
from noticedelta.runner.diff import compare
from noticedelta.runner.store import RunnerStore

HOST = "127.0.0.1:8765"


def _get(store, path, query=None, *, host=HOST, embedder=None, method="GET"):
    return serve.handle(store, method, path, query or {}, host, port=8765, embedder=embedder)


def _store(tmp_path):
    s = RunnerStore(tmp_path / "r.db")
    put(s, "contracts/a.md", ["제12조 계약 종료 사유", "납품 기한을 두 번 넘기면 끝낼 수 있다"])
    return s


def test_compare_pairs_by_lineage():
    a, b, c = seg("A", 0, "la"), seg("B", 1, "lb"), seg("C", 2, "lc")
    b2, d = seg("B 고침", 1, "lb"), seg("D", 2, "ld")
    got = compare([a, b, c], [a, b2, d])
    assert [(x.status, x.before, x.after) for x in got] == [
        ("modified", "B", "B 고침"),
        ("added", None, "D"),
        ("removed", "C", None),
    ]


def test_store_segments_at_and_versions(tmp_path):
    s = _store(tmp_path)
    put(s, "contracts/a.md", ["제12조 계약 종료 사유"], version_hash="h2")
    assert s.versions_of("contracts/a.md") == [1, 2]
    assert [g.text for g in s.segments_at("contracts/a.md", 1)] == [
        "제12조 계약 종료 사유", "납품 기한을 두 번 넘기면 끝낼 수 있다"]  # fmt: skip


def test_serve_search_shows_hits(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    vectors.embed_pending(s, fake)
    code, page = _get(s, "/", {"q": "해지 조건"}, embedder=fake)
    assert code == 200
    assert "제12조 계약 종료 사유" in page
    assert "노트북 밖으로 나가지 않습니다" in page


def test_serve_search_keyword_only_without_model(tmp_path):
    code, page = _get(_store(tmp_path), "/", {"q": "종료 사유"})
    assert code == 200 and "제12조 계약 종료 사유" in page and "키워드로만" in page


def test_serve_changes_list_and_detail(tmp_path):
    s = _store(tmp_path)
    put(s, "contracts/a.md", ["제12조 계약 종료 사유", "납품 기한을 세 번 넘기면 끝낼 수 있다"],
        version_hash="h2")  # fmt: skip
    code, page = _get(s, "/changes")
    assert code == 200 and "contracts/a.md" in page
    link = "/changes/" + urllib.parse.quote("contracts/a.md", safe="") + "/2"
    assert link in page
    code, page = _get(s, link)
    assert code == 200
    assert "두 번 넘기면" in page and "세 번 넘기면" in page


def test_serve_escapes_text(tmp_path):
    s = RunnerStore(tmp_path / "x.db")
    put(s, "x.md", ["<script>alert(1)</script> 계약"])
    code, page = _get(s, "/", {"q": "계약"})
    assert code == 200
    assert "&lt;script&gt;" in page and "<script>alert" not in page


def test_serve_rejects_foreign_host(tmp_path):
    s = _store(tmp_path)
    assert _get(s, "/", host="evil.test:8765")[0] == 400
    assert _get(s, "/", host="127.0.0.1:9999")[0] == 400
    assert _get(s, "/", host="localhost:8765")[0] == 200


def test_serve_unknown_and_method(tmp_path):
    s = _store(tmp_path)
    assert _get(s, "/nope")[0] == 404
    assert _get(s, "/", method="POST")[0] == 405
    assert _get(s, "/changes/" + urllib.parse.quote("없음.md", safe="") + "/1")[0] == 404
    assert _get(s, "/changes/contracts%2Fa.md/abc")[0] == 404


def test_run_binds_loopback_only(tmp_path):
    s = _store(tmp_path)
    server = serve.make_server(s, port=0, embedder=None)
    try:
        assert server.server_address[0] == "127.0.0.1"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/?q=" + urllib.parse.quote("종료")
        ) as r:
            assert r.status == 200
            assert "제12조" in r.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()


def test_cli_serve_needs_db(tmp_path):
    from noticedelta.runner import cli

    lines = []
    assert cli.main(["serve", "--db", str(tmp_path / "없음.db")], out=lines.append) == 2


def test_serve_notes_partial_embedding(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    vectors.embed_pending(s, fake)
    put(s, "새.md", ["새 문서 조각"])
    code, page = _get(s, "/", {"q": "해지"}, embedder=fake)
    assert code == 200 and "1개 조각은 아직 임베딩 전" in page


def test_server_is_single_threaded(tmp_path):
    from socketserver import ThreadingMixIn

    server = serve.make_server(_store(tmp_path), port=0, embedder=None)
    try:
        assert not isinstance(
            server, ThreadingMixIn
        )  # sqlite 연결 하나, 모델 하나를 나눠 쓰지 않게
    finally:
        server.server_close()


def test_cli_serve_port_in_use(tmp_path, monkeypatch):
    from noticedelta.runner import cli

    _store(tmp_path).db.close()

    def busy(*a, **k):
        raise OSError("in use")

    monkeypatch.setattr(cli.serve, "make_server", busy)
    lines = []
    assert cli.main(["serve", "--db", str(tmp_path / "r.db")], out=lines.append) == 2
    assert "8765" in lines[0] and "쓰고 있습니다" in lines[0]


def test_cli_serve_ctrl_c_is_clean(tmp_path, monkeypatch):
    from noticedelta.runner import cli

    _store(tmp_path).db.close()

    class Fake:
        server_address = ("127.0.0.1", 8790)
        closed = False

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            Fake.closed = True

    monkeypatch.setattr(cli.serve, "make_server", lambda *a, **k: Fake())
    lines = []
    assert cli.main(["serve", "--db", str(tmp_path / "r.db"), "--port", "8790"],
                    out=lines.append) == 0  # fmt: skip
    assert "http://127.0.0.1:8790" in lines[0] and Fake.closed
