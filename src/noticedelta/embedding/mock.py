"""가짜 API 임베더: 모델·종류·글의 해시로 벡터를 정한다. 바깥을 부르지 않는다(뜻은 담지 않는다)."""

from __future__ import annotations

import hashlib
import math
import struct
from collections.abc import Sequence

from noticedelta.embedding import Kind, ModelSpec


class MockEmbedder:
    def __init__(self, spec: ModelSpec):
        self.spec = spec
        self.model = spec.id
        self.dim = spec.dim

    def _one(self, text: str, kind: Kind) -> list[float]:
        seed = f"{self.model}\0{kind}\0{text}".encode()
        raw = bytearray()
        n = 0
        while len(raw) < self.dim * 4:
            raw += hashlib.sha256(seed + n.to_bytes(4, "big")).digest()
            n += 1
        ints = struct.unpack(f">{self.dim}I", bytes(raw[: self.dim * 4]))
        v = [i / 0x7FFFFFFF - 1.0 for i in ints]
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed(self, texts: Sequence[str], *, kind: Kind) -> list[list[float]]:
        return [self._one(t, kind) for t in texts]
