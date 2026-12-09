"""러너 화면 떠 오기 (발표 설계 2026-12-08 5장): serve.py가 그린 화면을 정적 HTML로 남긴다.

    runner.py capture --db 러너.db --out 폴더 --q "질문1" --q "질문2" [--model BAAI/bge-m3]

발표는 학교 컴퓨터에서 하므로 러너를 거기서 돌리지 않는다. 노트북의 러너가 정해 둔 질문과 바뀐 곳 화면을
그대로 떠서 슬라이드(web/public/talk/runner/)에 넣는다. 떠 온 화면끼리 링크가 이어지고, 질문 칸 대신
정해 둔 질문 목록이 있다. 위에 "노트북에서 떠 온 화면"이라고 적는다.

떠 온 화면에는 문서 본문이 담긴다. 가상 문서로 돌린 러너만 떠야 한다. 이 모듈은 DB가 가상 문서인지
알 수 없으므로, 명령(cli capture)은 --fictional로 사람이 확인해야만 뜬다.

다시 뜨면 out의 지난 떠 온 화면(index, changes, q-N, change-N)을 먼저 지운다. 띠에는 날짜만 넣어,
내용이 그대로면 파일도 그대로다.
"""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from noticedelta.embedding import Embedder
from noticedelta.runner import serve
from noticedelta.runner.store import RunnerStore

CHANGES = 50
OLD = re.compile(r"^(index|changes|q-\d+|change-\d+)\.html$")
BANNER_CSS = (
    ".captured{margin:0;padding:8px 28px;background:#ffe7bf;color:#6b4100;font-size:13px;font-weight:700}"
    ".asked{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}"
    ".asked a{padding:6px 12px;border:1px solid var(--line);border-radius:999px;background:var(--panel);"
    "text-decoration:none}.asked a.on{background:var(--accent);color:#fff;border-color:var(--accent)}"
)
FORM = re.compile(r"<form .*?</form>", re.S)


def _asked(questions: Sequence[str], on: int | None) -> str:
    links = "".join(
        f'<a href="q-{n}.html"{' class="on"' if n == on else ""}>{serve._e(q)}</a>'
        for n, q in enumerate(questions, start=1)
    )
    return f'<nav class="asked" aria-label="정해 둔 질문">{links}</nav>'


def _finish(page: str, change_files: dict[str, str], at: str) -> str:
    page = page.replace("</style>", BANNER_CSS + "</style>", 1)
    page = page.replace(
        "<body>",
        f'<body><p class="captured">노트북에서 떠 온 화면입니다({at}). 링크는 눌리지만 새 질문은 넣을 수 없습니다.</p>',
        1,
    )
    for live, static in change_files.items():
        page = page.replace(f'href="{live}"', f'href="{static}"')
    page = page.replace('href="/changes"', 'href="changes.html"').replace(
        'href="/"', 'href="index.html"'
    )
    return page


def capture(store: RunnerStore, out: Path, questions: Sequence[str], *,
            embedder: Embedder | None, now: datetime | None = None) -> list[str]:  # fmt: skip
    """out에 index.html, q-N.html, changes.html, change-N.html을 쓰고 쓴 파일 이름을 준다."""
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file() and OLD.match(old.name):
            old.unlink()
    at = (now or datetime.now(UTC)).strftime("%Y-%m-%d")
    changes = store.changes(CHANGES)
    change_files = {
        f"/changes/{urllib.parse.quote(c.doc, safe='')}/{c.version}": f"change-{n}.html"
        for n, c in enumerate(changes, start=1)
    }
    pages: dict[str, str] = {}

    def page(title: str, body: str, on: str) -> str:
        return _finish(serve._page(store, title, body, on=on, embedder=embedder), change_files, at)

    empty = '<div class="empty">위의 질문을 누르면 이 노트북의 문서에서 근거 조각을 찾은 화면이 열립니다.</div>'
    pages["index.html"] = page("찾기", _asked(questions, None) + empty, "search")
    for n, q in enumerate(questions, start=1):
        body = FORM.sub("", serve._search(store, q, embedder), count=1)
        pages[f"q-{n}.html"] = page("찾기", _asked(questions, n) + body, "search")
    pages["changes.html"] = page("바뀐 곳", serve._changes(store, changes), "changes")
    for n, c in enumerate(changes, start=1):
        body = (
            serve._detail(store, c.doc, c.version)
            or '<div class="empty">조각은 그대로입니다.</div>'
        )
        pages[f"change-{n}.html"] = page("바뀐 곳", body, "changes")
    for name, html in pages.items():
        (out / name).write_text(html, encoding="utf-8", newline="\n")
    return list(pages)
