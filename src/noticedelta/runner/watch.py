"""폴더 지켜보기: 한 번 훑어 새 파일·고친 파일·지운 파일을 러너 DB에 맞춘다(폴링).

- 허락한 확장자만 읽는다. 숨긴 파일·폴더(.로 시작)는 건너뛴다.
- 폴더 밖을 가리키는 링크는 건너뛴다(읽지도 세지도 않는다).
- 크기와 수정 시각이 같고 그 시각이 지난 훑기보다 넉넉히 앞서면 해시도 보지 않는다(verify면 본다).
  지난 훑기 바로 전후에 고친 파일은 시각 단위가 거친 공유 폴더에서 같은 시각으로 남을 수 있어 해시를 본다.
- 해시가 바뀌어도 조각이 같으면(메타데이터만 바뀜) 판을 올리지 않는다.
- 한 파일이 실패해도 나머지는 돈다. 실패한 파일은 기록하지 않으므로 다음 훑기에 다시 시도한다.
- 폴더나 하위 폴더를 못 열면 그 훑기에서는 지운 파일을 처리하지 않는다(끊긴 공유 폴더가 색인을 비우지 않게).
"""

from __future__ import annotations

import base64
import hashlib
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from noticedelta.doc_tools import MAX_FILE_BYTES, MAX_TEXT_CHARS, DocumentReader
from noticedelta.matching import match_segments
from noticedelta.parsing import Parser
from noticedelta.runner.store import RunnerStore

PARSED = {".pdf", ".hwp", ".hwpx"}  # 격리 파서로 읽는다
TEXT = {".txt", ".md"}  # 글로 읽는다
RACY = 2.0  # 초. FAT·SMB의 수정 시각 단위(2초)를 덮는다


@dataclass
class ScanResult:
    added: int = 0
    changed: int = 0
    removed: int = 0
    failed: int = 0
    unchanged: int = 0
    unreadable: bool = False  # 폴더(또는 하위 폴더)를 못 열었다. 지우기를 건너뛰었다


def _files(root: Path, errors: list[OSError]):
    """폴더 안의 읽을 파일(상대 키, 경로). 숨긴 것, 허락 안 한 확장자, 폴더 밖 링크는 뺀다."""
    base = root.resolve()
    for dirpath, dirnames, filenames in os.walk(base, onerror=errors.append, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith(".") or Path(name).suffix.lower() not in PARSED | TEXT:
                continue
            p = Path(dirpath) / name
            try:
                real = p.resolve(strict=True)
            except OSError:
                continue
            if not real.is_relative_to(base) or not real.is_file():
                continue  # 폴더 밖을 가리키는 링크
            yield p.relative_to(base).as_posix(), p


def _decode(data: bytes) -> str:
    """UTF-8(머리표 허용), 안 되면 CP949(한국어 윈도우 메모장). 둘 다 아니면 UnicodeError."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp949")


def _read(reader: DocumentReader, path: Path, data: bytes):
    """해시를 낸 바로 그 바이트를 읽는다(파일을 다시 열지 않는다)."""
    if path.suffix.lower() in TEXT:
        text = _decode(data)[:MAX_TEXT_CHARS]
        return reader.load(text=text)[0] if text.strip() else []
    return reader.load(file_base64=base64.b64encode(data).decode(), filename=path.name)[0]


def scan(root: Path, store: RunnerStore, *, parser: Parser | None, now: datetime | None = None,
         verify: bool = False) -> ScanResult:  # fmt: skip
    at = now or datetime.now(UTC)
    out = ScanResult()
    if not root.is_dir():
        out.unreadable = True
        store.set_meta("last_scan", {"at": at.isoformat(), **out.__dict__})
        return out
    prev = (store.meta("last_scan") or {}).get("at")
    prev_ts = datetime.fromisoformat(prev).timestamp() if prev else None
    reader = DocumentReader(parser)
    errors: list[OSError] = []
    seen: set[str] = set()
    for key, path in _files(root, errors):
        seen.add(key)
        try:
            st = path.stat()
            if st.st_size > MAX_FILE_BYTES:
                out.failed += 1
                continue
            known = store.known(key)
            settled = prev_ts is not None and st.st_mtime < prev_ts - RACY
            if (known and not verify and settled and known.size == st.st_size
                    and known.mtime == st.st_mtime):  # fmt: skip
                out.unchanged += 1
                continue
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if known and known.hash == digest:
                store.touch(key, size=st.st_size, mtime=st.st_mtime)
                out.unchanged += 1
                continue
            new = _read(reader, path, data)
            change = match_segments(store.segments_of(key) if known else [], new)
            if known and change.is_empty:
                store.touch(key, size=st.st_size, mtime=st.st_mtime, hash_=digest)
                out.unchanged += 1
                continue
            store.put_version(key, hash_=digest, size=st.st_size, mtime=st.st_mtime,
                              segments=change.segments, added=len(change.added) if known else len(new),
                              removed=len(change.removed), modified=len(change.modified), at=at)  # fmt: skip
        except Exception:  # noqa: BLE001 — 한 파일 때문에 훑기 전체가 서지 않게
            out.failed += 1  # 이름은 기록에 남기지 않는다(민감할 수 있다)
            continue
        if known:
            out.changed += 1
        else:
            out.added += 1
    if errors:
        out.unreadable = True
    else:
        for key in set(store.documents()) - seen:
            store.remove(key, at=at)
            out.removed += 1
    store.set_meta("last_scan", {"at": at.isoformat(), **out.__dict__})
    return out
