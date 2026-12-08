"""임베딩 모델 등록부: 직접 돌리는 모델과 가짜 API 모델, 민감 자료 규칙."""

import pytest

from noticedelta import embedding


def test_registry_has_local_and_mock_api_models():
    providers = {m.provider for m in embedding.MODELS.values()}
    assert providers == {"local", "gemini", "openai", "voyage", "pickle"}
    assert embedding.MODELS["BAAI/bge-m3"].dim == 1024
    assert embedding.MODELS["intfloat/multilingual-e5-small"].dim == 384
    assert not embedding.MODELS["BAAI/bge-m3"].external
    assert embedding.MODELS["voyage/voyage-3.5"].external


def test_sensitive_refuses_external_models():
    with pytest.raises(embedding.NotAllowed, match="바깥 API"):
        embedding.get("openai/text-embedding-3-small", sensitive=True)


def test_sensitive_allows_local_without_loading_model():
    e = embedding.get("intfloat/multilingual-e5-small", sensitive=True)
    assert e.dim == 384  # 만들기만 해서는 모델을 내려받지 않는다(첫 embed 때 읽는다)
    assert e.model == "intfloat/multilingual-e5-small"


def test_mock_is_deterministic_unit_and_sized():
    e = embedding.get("gemini/gemini-embedding-001", sensitive=False)
    a = e.embed(["계약 해지"], kind="query")
    b = e.embed(["계약 해지"], kind="query")
    assert a == b and len(a[0]) == 3072
    assert abs(sum(x * x for x in a[0]) - 1) < 1e-6
    assert e.embed(["다른 글"], kind="query") != a


def test_mock_every_api_provider_works():
    for spec in embedding.MODELS.values():
        if spec.external:
            [v] = embedding.get(spec.id, sensitive=False).embed(["글"], kind="passage")
            assert len(v) == spec.dim


def test_unknown_model():
    with pytest.raises(KeyError):
        embedding.get("nope", sensitive=False)


def test_model_cache_is_durable(monkeypatch, tmp_path):
    from noticedelta.embedding import local

    monkeypatch.delenv("NOTICEDELTA_EMBED_CACHE", raising=False)
    assert local.cache_dir().parts[-2:] == ("data", "models")  # 임시 폴더가 아니다
    monkeypatch.setenv("NOTICEDELTA_EMBED_CACHE", str(tmp_path))
    assert local.cache_dir() == tmp_path
