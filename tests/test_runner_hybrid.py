"""러너 하이브리드 검색: 조각 벡터(모델별)와 키워드를 RRF로 섞는다. 가짜 임베더만 쓴다."""

import hashlib
import json
import math

from noticedelta.runner import vectors
from noticedelta.runner.cli import main
from noticedelta.runner.search import hybrid, search
from noticedelta.runner.store import RunnerStore
from noticedelta.segments import Segment

AXES = {"해지": 0, "종료": 0, "끝낼": 0, "급여": 1, "임금": 1, "월급": 1}


class FakeEmbedder:
    """낱말 → 축 사전. 사전에 없는 글은 마지막 축으로 간다. 뜻이 같은 낱말은 같은 축."""

    def __init__(self, model="fake/3", dim=3):
        self.model, self.dim = model, dim
        self.calls = 0

    def embed(self, texts, *, kind):
        self.calls += len(texts)
        out = []
        for t in texts:
            v = [0.0] * self.dim
            for word, axis in AXES.items():
                if word in t:
                    v[axis] += 1
            if not any(v):
                v[-1] = 1.0
            n = math.sqrt(sum(x * x for x in v))
            out.append([x / n for x in v])
        return out


def seg(text, order, lineage=None):
    h = hashlib.sha256(text.encode()).hexdigest()
    return Segment("paragraph", text, h, {"block": order}, order, lineage or f"l{order}")


def put(store, key, texts, *, version_hash="h1"):
    segs = [seg(t, i) for i, t in enumerate(texts)]
    store.put_version(key, hash_=version_hash, size=1, mtime=1.0, segments=segs,
                      added=len(segs), removed=0, modified=0)  # fmt: skip


def _store(tmp_path):
    s = RunnerStore(tmp_path / "r.db")
    put(s, "계약.md", ["제12조 계약 종료 사유", "제7조 대금은 말일에 준다"])
    put(s, "급여.md", ["급여 지급일은 25일"])
    return s


def test_hybrid_finds_paraphrase(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    assert vectors.embed_pending(s, fake) == 3
    r = hybrid(s, "해지 조건", embedder=fake)
    assert r.used_vectors is True
    assert r.hits[0].text == "제12조 계약 종료 사유"
    assert search(s, "해지 조건") == []  # 바꿔 말해서 키워드만으로는 못 찾는다


def test_hybrid_keeps_exact_keyword(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    vectors.embed_pending(s, fake)
    assert hybrid(s, "제7조", embedder=fake).hits[0].text == "제7조 대금은 말일에 준다"


def test_hybrid_ignores_old_version_vectors(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    vectors.embed_pending(s, fake)
    old = {i for (i,) in s.db.execute("select id from segments where key = '계약.md'")}
    put(s, "계약.md", ["제12조 계약을 끝낼 수 있는 경우"], version_hash="h2")
    got = {i for i, _ in vectors.nearest(s, fake, "해지", limit=10)}
    assert not got & old
    assert vectors.embed_pending(s, fake) == 1  # 새 판 조각만
    assert hybrid(s, "해지", embedder=fake).hits[0].text == "제12조 계약을 끝낼 수 있는 경우"


def test_vectors_keyed_by_model(tmp_path):
    s = _store(tmp_path)
    a, b = FakeEmbedder("fake/3", 3), FakeEmbedder("fake/5", 5)
    vectors.embed_pending(s, a)
    assert vectors.count(s, "fake/3") == 3 and vectors.count(s, "fake/5") == 0
    assert vectors.nearest(s, b, "해지", limit=10) == []
    vectors.embed_pending(s, b)
    assert vectors.count(s, "fake/5") == 3
    assert all(-1.0001 <= score <= 1.0001 for _, score in vectors.nearest(s, b, "해지", limit=10))


def test_hybrid_without_vectors_falls_back(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    r = hybrid(s, "제7조", embedder=fake)
    assert r.used_vectors is False
    assert r.hits[0].text == "제7조 대금은 말일에 준다"
    assert fake.calls == 0  # 벡터가 없으면 질문도 임베딩하지 않는다


def test_keyword_branch_matches_any_term(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    r = hybrid(s, "지급일 대금은", embedder=fake)  # 두 낱말이 다른 조각에 있다
    texts = {h.text for h in r.hits}
    assert {"급여 지급일은 25일", "제7조 대금은 말일에 준다"} <= texts


def test_embed_pending_is_incremental(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    vectors.embed_pending(s, fake)
    assert vectors.embed_pending(s, fake) == 0


def test_cli_refuses_api_model(tmp_path):
    _store(tmp_path).db.close()
    lines = []
    code = main(["embed", "--db", str(tmp_path / "r.db"), "--model",
                 "openai/text-embedding-3-small"], out=lines.append)  # fmt: skip
    assert code == 2 and "바깥 API" in lines[0]


def test_cli_unknown_model(tmp_path):
    _store(tmp_path).db.close()
    lines = []
    assert main(["search", "x", "--db", str(tmp_path / "r.db"), "--model", "nope"],
                out=lines.append) == 2  # fmt: skip
    assert "모르는 모델" in lines[0]


def test_report_has_no_vectors(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    vectors.embed_pending(s, fake)
    text = json.dumps(s.report(runner_version="t"), ensure_ascii=False)
    assert "fake/3" not in text and "seg_vec" not in text


def test_watch_with_model_embeds_each_round(tmp_path, monkeypatch):
    from noticedelta.runner import cli

    fake = FakeEmbedder()
    monkeypatch.setattr(cli, "_embedder", lambda model: (fake, None))
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "a.md").write_text("계약을 끝낼 수 있다\n", encoding="utf-8")
    db = tmp_path / "w.db"
    code = main(["watch", str(folder), "--db", str(db), "--text-only", "--model", "x"],
                out=lambda _: None, sleep=lambda _: None, rounds=1)  # fmt: skip
    assert code == 0
    assert vectors.count(RunnerStore(db), "fake/3") >= 1


class _Broken(FakeEmbedder):
    def embed(self, texts, *, kind):
        raise RuntimeError("fastembed가 없습니다")


def test_watch_embed_failure_keeps_scan_summary(tmp_path, monkeypatch):
    from noticedelta.runner import cli

    monkeypatch.setattr(cli, "_embedder", lambda model: (_Broken(), None))
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "a.md").write_text("글\n", encoding="utf-8")
    lines = []
    main(["watch", str(folder), "--db", str(tmp_path / "w.db"), "--text-only", "--model", "x"],
         out=lines.append, sleep=lambda _: None, rounds=1)  # fmt: skip
    assert any(line.startswith("새 문서 1") for line in lines)
    assert any("임베딩하지 못했습니다" in line for line in lines)
    assert not any("훑기 실패" in line for line in lines)


def test_cli_local_model_without_fastembed(tmp_path, monkeypatch):
    import importlib.util

    _store(tmp_path).db.close()
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *a: None if name == "fastembed" else real(name, *a))  # fmt: skip
    lines = []
    code = main(["embed", "--db", str(tmp_path / "r.db"), "--model", "BAAI/bge-m3"],
                out=lines.append)  # fmt: skip
    assert code == 2 and "uv sync --extra embed" in lines[0]


def test_hybrid_reports_unembedded_segments(tmp_path):
    s, fake = _store(tmp_path), FakeEmbedder()
    vectors.embed_pending(s, fake)
    put(s, "새.md", ["새 문서 조각"])
    r = hybrid(s, "해지", embedder=fake)
    assert r.used_vectors is True and r.missing == 1
