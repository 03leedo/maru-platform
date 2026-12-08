"""임베딩 모델 등록부. 직접 돌리는 모델(fastembed, ONNX)과 바깥 API 모델을 한 목록에 둔다.

API 모델은 지금 가짜(mock)다: 같은 글에 늘 같은 벡터를 주고 바깥을 부르지 않는다. 진짜로 켜는 것은
유료라 따로 정한다. 민감 자료(민감 등급 앱, 러너)는 글이 밖으로 나가는 API 모델을 고를 수 없다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

Kind = Literal["query", "passage"]


class Embedder(Protocol):
    model: str
    dim: int

    def embed(self, texts: Sequence[str], *, kind: Kind) -> list[list[float]]:
        """길이 1로 맞춘 벡터들."""
        ...


@dataclass(frozen=True)
class ModelSpec:
    id: str
    provider: str  # local | gemini | openai | voyage | pickle
    dim: int
    label: str
    query_prefix: str = ""
    passage_prefix: str = ""
    hf_source: str | None = None
    pooling: str = "mean"  # mean | cls
    model_file: str = "onnx/model.onnx"
    additional_files: tuple[str, ...] = ()  # 큰 ONNX의 따로 둔 가중치

    @property
    def external(self) -> bool:
        return self.provider != "local"


class NotAllowed(ValueError):
    pass


_E5 = {"query_prefix": "query: ", "passage_prefix": "passage: ", "pooling": "mean"}
_SPECS = [
    ModelSpec("intfloat/multilingual-e5-small", "local", 384, "e5-small(직접)",
              hf_source="intfloat/multilingual-e5-small", **_E5),
    ModelSpec("intfloat/multilingual-e5-base", "local", 768, "e5-base(직접)",
              hf_source="intfloat/multilingual-e5-base", **_E5),
    ModelSpec("BAAI/bge-m3", "local", 1024, "bge-m3(직접)", hf_source="BAAI/bge-m3",
              pooling="cls", additional_files=("onnx/model.onnx_data",)),
    ModelSpec("gemini/gemini-embedding-001", "gemini", 3072, "Gemini(가짜)"),
    ModelSpec("openai/text-embedding-3-small", "openai", 1536, "GPT small(가짜)"),
    ModelSpec("openai/text-embedding-3-large", "openai", 3072, "GPT large(가짜)"),
    ModelSpec("voyage/voyage-3.5", "voyage", 1024, "Voyage, Claude 권장(가짜)"),
    ModelSpec("pickle/openai/text-embedding-3-small", "pickle", 1536, "피클 경유 GPT small(가짜)"),
    ModelSpec("pickle/google/gemini-embedding-001", "pickle", 3072, "피클 경유 Gemini(가짜)"),
]  # fmt: skip
MODELS: dict[str, ModelSpec] = {s.id: s for s in _SPECS}


def get(model_id: str, *, sensitive: bool) -> Embedder:
    spec = MODELS[model_id]
    if sensitive and spec.external:
        raise NotAllowed(
            f"민감 자료에는 바깥 API 모델을 쓸 수 없습니다: {model_id}. "
            "직접 돌리는 모델(e5-small, e5-base, bge-m3)을 고르세요."
        )
    if spec.external:
        from noticedelta.embedding.mock import MockEmbedder

        return MockEmbedder(spec)
    from noticedelta.embedding.local import FastEmbedder

    return FastEmbedder(spec)
