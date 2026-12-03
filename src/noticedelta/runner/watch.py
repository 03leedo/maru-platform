"""폴더 지켜보기: 한 번 훑어 새 파일·고친 파일·지운 파일을 러너 DB에 맞춘다(폴링).

- 허락한 확장자만 읽는다. 숨긴 파일·폴더(.로 시작)는 건너뛴다.
- 폴더 밖을 가리키는 링크는 건너뛴다(읽지도 세지도 않는다).
- 크기와 수정 시각이 같으면 해시도 보지 않는다. 해시가 같으면 다시 읽지 않는다.
- 한 파일이 실패해도 나머지는 돈다. 실패한 파일은 기록하지 않으므로 다음 훑기에 다시 시도한다.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from noticedelta.doc_tools import MAX_FILE_BYTES, MAX_TEXT_CHARS, DocumentError, DocumentReader
from noticedelta.matching import match_segments
from noticedelta.parsing import Parser, ParserUnavailable
from noticedelta.runner.store import RunnerStore

PARSED = {".pdf", ".hwp", ".hwpx"}  # 격리 파서로 읽는다
TEXT = {".txt", ".md"}  # 글로 읽는다


@dataclass
class ScanResult:
    added: int = 0
    changed: int = 0
    removed: int = 0
    failed: int = 0
    unchanged: int = 0


def _files(root: Path):
    """폴더 안의 읽을 파일(상대 키, 경로). 숨긴 것, 허락 안 한 확장자, 폴더 밖 링크는 뺀다."""
    base = root.resolve()
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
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


def _read(reader: DocumentReader, path: Path):
    if path.suffix.lower() in TEXT:
        text = path.read_text(encoding="utf-8", errors="replace")[:MAX_TEXT_CHARS]
        return reader.load(text=text)[0] if text.strip() else []
    return reader.load(path=str(path))[0]


def scan(
    root: Path, store: RunnerStore, *, parser: Parser | None, now: datetime | None = None
) -> ScanResult:
    at = now or datetime.now(UTC)
    reader = DocumentReader(parser, roots=[root])
    out = ScanResult()
    seen: set[str] = set()
    for key, path in _files(root):
        seen.add(key)
        try:
            st = path.stat()
            if st.st_size > MAX_FILE_BYTES:
                out.failed += 1
                continue
            known = store.known(key)
            if known and known.size == st.st_size and known.mtime == st.st_mtime:
                out.unchanged += 1
                continue
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if known and known.hash == digest:
                store.touch(key, size=st.st_size, mtime=st.st_mtime)
                out.unchanged += 1
                continue
            new = _read(reader, path)
        except (DocumentError, ParserUnavailable, OSError, UnicodeError):
            out.failed += 1  # 이름은 기록에 남기지 않는다(민감할 수 있다)
            continue
        change = match_segments(store.segments_of(key) if known else [], new)
        store.put_version(key, hash_=digest, size=st.st_size, mtime=st.st_mtime,
                          segments=change.segments, added=len(change.added) if known else len(new),
                          removed=len(change.removed), modified=len(change.modified), at=at)  # fmt: skip
        if known:
            out.changed += 1
        else:
            out.added += 1
    for key in set(store.documents()) - seen:
        store.remove(key, at=at)
        out.removed += 1
    store.set_meta("last_scan", {"at": at.isoformat(), **out.__dict__})
    return out
