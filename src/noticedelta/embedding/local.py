"""직접 돌리는 임베더(fastembed, ONNX). 첫 embed 때 모델을 읽는다(내려받기는 그때 한 번).

fastembed 기본 목록에 없는 모델(e5-small, bge-m3 등)은 Hugging Face의 ONNX 파일로 등록해 쓴다.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Sequence
from pathlib import Path

from noticedelta.embedding import Kind, ModelSpec


ROOT = Path(__file__).resolve().parents[3]


def cache_dir() -> Path:
    """모델을 두는 곳. fastembed 기본(임시 폴더)은 지워질 수 있어 data/models에 둔다."""
    return Path(os.environ.get("NOTICEDELTA_EMBED_CACHE") or ROOT / "data" / "models")


class FastEmbedder:
    def __init__(self, spec: ModelSpec):
        self.spec = spec
        self.model = spec.id
        self.dim = spec.dim
        self._m = None
        self._lock = threading.Lock()  # 모델(수 GB)을 한 번만 읽는다

    def _load(self):
        with self._lock:
            return self._load_locked()

    def _load_locked(self):
        if self._m is not None:
            return self._m
        try:
            from fastembed import TextEmbedding
            from fastembed.common.model_description import ModelSource, PoolingType
        except ImportError as e:  # pragma: no cover - 선택 의존성
            raise RuntimeError("fastembed가 없습니다: uv sync --extra embed") from e
        known = {m["model"] for m in TextEmbedding.list_supported_models()}
        if self.spec.id not in known:
            TextEmbedding.add_custom_model(
                model=self.spec.id,
                pooling=PoolingType.CLS if self.spec.pooling == "cls" else PoolingType.MEAN,
                normalization=True,
                sources=ModelSource(hf=self.spec.hf_source or self.spec.id),
                dim=self.spec.dim,
                model_file=self.spec.model_file,
                additional_files=list(self.spec.additional_files) or None,
            )
        self._m = TextEmbedding(self.spec.id, cache_dir=str(cache_dir()))
        return self._m

    def embed(self, texts: Sequence[str], *, kind: Kind) -> list[list[float]]:
        if not texts:
            return []
        prefix = self.spec.query_prefix if kind == "query" else self.spec.passage_prefix
        m = self._load()
        return [[float(x) for x in v] for v in m.embed([prefix + t for t in texts])]
