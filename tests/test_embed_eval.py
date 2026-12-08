"""임베딩 재기 스크립트와 가상 사내 문서 자료."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("embed_eval", ROOT / "scripts" / "embed_eval.py")
embed_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(embed_eval)


def _corpus(tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "a.md").write_text(
        "# 계약서\n\n## 제12조 계약 종료 사유\n\n납품 기한을 두 번 넘기면 계약을 끝낼 수 있다.\n\n"
        "## 제7조 대금\n\n대금은 매월 말일에 지급한다.\n",
        encoding="utf-8",
    )
    (folder / "b.md").write_text("# 급여\n\n급여는 매달 25일에 넣는다.\n", encoding="utf-8")
    queries = [
        {"q": "매월 말일에 지급", "doc": "a.md", "answers": ["말일에 지급"]},
        {"q": "월급날", "doc": "b.md", "answers": ["25일"]},
    ]
    return folder, queries


def test_evaluate_keyword_on_tiny_corpus(tmp_path):
    folder, queries = _corpus(tmp_path)
    r = embed_eval.evaluate(folder, queries, mode="keyword", model=None, db=tmp_path / "r.db")
    assert r["n"] == 2
    assert r["recall_at_5"] == 0.5  # 낱말 그대로는 찾고, 바꿔 말한 '월급날'은 놓친다
    assert r["mode"] == "keyword" and r["ms_per_query"] >= 0


def test_queries_file_is_well_formed():
    data = ROOT / "demo-data"
    queries = json.loads((data / "company-docs-queries.json").read_text(encoding="utf-8"))
    assert len(queries) == 30
    assert sum(q["exact"] for q in queries) == 5
    for q in queries:
        text = (data / "company-docs" / q["doc"]).read_text(encoding="utf-8")
        assert any(a in text for a in q["answers"]), q


def test_revised_contract_changes_three_places():
    data = ROOT / "demo-data"
    old = (data / "company-docs/contracts/a-supply-contract.md").read_text(encoding="utf-8")
    new = (data / "company-docs-v2/contracts/a-supply-contract.md").read_text(encoding="utf-8")
    a = {c.strip() for c in old.split("\n\n")}
    b = {c.strip() for c in new.split("\n\n")}
    assert len(b - a) == 3  # 대금 지급, 종료 사유, 새 분쟁 조항(머리+본문이 한 덩어리)


class _Fake:
    model, dim = "fake/2", 2

    def embed(self, texts, *, kind):
        return [[1.0, 0.0] if ("월급" in t or "급여" in t) else [0.0, 1.0] for t in texts]


def test_evaluate_hybrid_with_fake(tmp_path):
    folder, queries = _corpus(tmp_path)
    r = embed_eval.evaluate(folder, queries, mode="hybrid", model="fake/2",
                            db=tmp_path / "h.db", embedder=_Fake())  # fmt: skip
    assert r["recall_at_5"] == 1.0  # '월급날'을 벡터가 '급여' 조각으로 잇는다
    assert r["embed_seconds"] >= 0


def test_evaluate_keyword_or_counts_any_term(tmp_path):
    folder, queries = _corpus(tmp_path)
    queries = [{"q": "말일에 지급 없는낱말", "doc": "a.md", "answers": ["말일에 지급"]}]
    r = embed_eval.evaluate(folder, queries, mode="keyword_or", model=None, db=tmp_path / "o.db")
    assert r["recall_at_5"] == 1.0


def test_hit_uses_full_text_beyond_clip(tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "long.md").write_text("가" * 450 + " 정답낱말 계약\n", encoding="utf-8")
    queries = [{"q": "계약", "doc": "long.md", "answers": ["정답낱말"]}]
    r = embed_eval.evaluate(folder, queries, mode="keyword_or", model=None, db=tmp_path / "l.db")
    assert r["recall_at_5"] == 1.0


def test_hybrid_mode_needs_models(tmp_path, capsys):
    import pytest

    folder, queries = _corpus(tmp_path)
    q = tmp_path / "q.json"
    q.write_text(json.dumps(queries, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(SystemExit):
        embed_eval.main([str(folder), str(q), "--modes", "keyword,hybrid"])
