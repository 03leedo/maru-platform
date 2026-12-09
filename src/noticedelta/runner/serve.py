"""러너 로컬 화면: 이 기계(127.0.0.1)에서만 여는 작은 웹 화면. 찾기와 바뀐 곳 보기.

    runner.py serve [--db 러너.db] [--port 8765] [--model BAAI/bge-m3]

문서 본문이 나오는 화면이라 다른 기계에서 붙지 못하게 127.0.0.1에만 붙고, Host 머리글이 이 주소가
아니면 거절한다(다른 사이트가 DNS를 바꿔 이 화면을 읽는 길을 막는다). 바깥 자원(글꼴, 스크립트)을 부르지 않는다.
"""

from __future__ import annotations

import html
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

from noticedelta.embedding import Embedder
from noticedelta.runner import vectors
from noticedelta.runner.diff import compare
from noticedelta.runner.search import hybrid, search
from noticedelta.runner.store import RunnerStore
from noticedelta.web import brand  # 이름은 brand.py 한 곳에만

LIMIT = 20
STATUS = {"added": "더함", "removed": "뺌", "modified": "고침"}

CSS = """
:root{--ink:#1d2433;--sub:#5b6475;--line:#d9dee7;--bg:#f3f5f8;--panel:#fff;--band:#1f3a5f;
--add:#e3f4e8;--del:#fbe6e4;--mod:#fff4d6;--accent:#2f6fb2}
*{box-sizing:border-box}body{margin:0;font:15px/1.6 system-ui,"Malgun Gothic",sans-serif;
color:var(--ink);background:var(--bg)}
header{background:var(--band);color:#fff;padding:14px 28px;display:flex;gap:28px;align-items:center;
flex-wrap:wrap}
header b{font-size:17px}header nav a{color:#cfe0f5;margin-right:16px;text-decoration:none}
header nav a.on{color:#fff;border-bottom:2px solid #fff}
.local{margin-left:auto;font-size:13px;color:#cfe0f5}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;padding:16px 28px 0}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:10px 14px}
.stat span{display:block;font-size:12px;color:var(--sub)}.stat strong{font-size:20px}
main{padding:16px 28px 40px}
form{display:flex;gap:8px;margin-bottom:12px}
input[type=search]{flex:1;padding:10px 12px;font:inherit;border:1px solid var(--line);border-radius:6px}
button{padding:10px 18px;font:inherit;background:var(--accent);color:#fff;border:0;border-radius:6px}
.note{color:var(--sub);font-size:13px;margin:0 0 10px}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line)}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{background:#e9edf3;font-size:13px;color:var(--sub);font-weight:600}
td.doc{white-space:nowrap;color:var(--sub);font-size:13px}
tr.added td.t{background:var(--add)}tr.removed td.t{background:var(--del)}
tr.modified td.t{background:var(--mod)}
a{color:var(--accent)}.empty{padding:28px;text-align:center;color:var(--sub);background:var(--panel);
border:1px dashed var(--line);border-radius:6px}
"""


def _e(text: object) -> str:
    return html.escape(str(text), quote=True)


def _page(store: RunnerStore, title: str, body: str, *, on: str, embedder: Embedder | None) -> str:
    s = store.summary()
    vec = vectors.count(store, embedder.model) if embedder else 0
    model = embedder.model if embedder else "끔(키워드만)"
    stats = "".join(
        f'<div class="stat"><span>{_e(k)}</span><strong>{_e(v)}</strong></div>'
        for k, v in (("문서", s["documents"]), ("조각", s["segments"]),
                     ("벡터가 있는 조각", vec), ("임베딩 모델", model))
    )  # fmt: skip
    nav = "".join(
        f'<a href="{href}"{" class=on" if on == key else ""}>{label}</a>'
        for key, href, label in (("search", "/", "찾기"), ("changes", "/changes", "바뀐 곳"))
    )
    return (
        f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{_e(title)}</title>'
        f'<meta name="viewport" content="width=device-width,initial-scale=1"><style>{CSS}</style>'
        f"</head><body><header><b>러너 문서 도우미</b><nav>{nav}</nav>"
        f'<span class="local">이 화면과 문서는 이 노트북 밖으로 나가지 않습니다</span></header>'
        f'<div class="stats">{stats}</div><main>{body}</main></body></html>'
    )


def _where(locator: dict) -> str:
    return " · ".join(f"{k} {v}" for k, v in locator.items() if k != "source") or "-"


def _search(store, q: str, embedder) -> str:
    form = (f'<form method="get" action="/"><input type="search" name="q" value="{_e(q)}" '
            f'placeholder="무엇을 찾을까요? 예: A사 계약 해지 조건" autofocus>'
            f"<button>찾기</button></form>")  # fmt: skip
    if not q.strip():
        return (
            form
            + '<div class="empty">질문을 넣으면 이 노트북의 문서에서 근거 조각을 찾습니다.</div>'
        )
    if embedder is None:
        hits, note = (
            search(store, q, limit=LIMIT),
            "키워드로만 찾았습니다(임베딩 모델이 꺼져 있습니다).",
        )
    else:
        r = hybrid(store, q, embedder=embedder, limit=LIMIT)
        hits = r.hits
        note = (f"키워드와 임베딩({embedder.model})을 섞어 찾았습니다." if r.used_vectors
                else "이 모델의 임베딩이 아직 없어 키워드로만 찾았습니다.")  # fmt: skip
        if r.used_vectors and r.missing:
            note += f" {r.missing}개 조각은 아직 임베딩 전이라 키워드로만 찾습니다(runner embed)."
    if not hits:
        return (
            form + f'<p class="note">{_e(note)}</p><div class="empty">찾은 조각이 없습니다.</div>'
        )
    rows = "".join(
        f'<tr><td class="doc">{_e(h.doc)}<br>판 {h.version}</td><td class="t">{_e(h.text)}</td></tr>'
        for h in hits
    )
    return (form + f'<p class="note">{_e(note)} {len(hits)}개.</p>'
            f"<table><tr><th>문서</th><th>근거 조각</th></tr>{rows}</table>")  # fmt: skip


def _changes(store, cs=None) -> str:
    """cs를 주면 그 목록을 그린다(capture.py가 링크를 바꿔 끼울 목록과 같게)."""
    cs = store.changes(50) if cs is None else cs
    if not cs:
        return '<div class="empty">아직 판이 바뀐 문서가 없습니다.</div>'
    rows = "".join(
        f'<tr><td><a href="/changes/{urllib.parse.quote(c.doc, safe="")}/{c.version}">{_e(c.doc)}</a>'
        f"</td><td>판 {c.version}</td><td>더함 {c.added} · 뺌 {c.removed} · 고침 {c.modified}</td>"
        f'<td class="doc">{_e(c.at[:19].replace("T", " "))}</td></tr>'
        for c in cs
    )
    return ('<p class="note">문서가 새 판이 될 때마다 남습니다. ' + brand.PLATFORM_NAME + ' 콘솔에는 이 수와 문서 지문만 갑니다.</p>'
            f"<table><tr><th>문서</th><th>판</th><th>바뀐 조각</th><th>때(UTC)</th></tr>{rows}</table>")  # fmt: skip


def _detail(store, key: str, version: int) -> str | None:
    if version not in store.versions_of(key):
        return None
    old = store.segments_at(key, version - 1) if version > 1 else []
    diffs = compare(old, store.segments_at(key, version))
    head = f'<p class="note"><a href="/changes">바뀐 곳</a> / {_e(key)} 판 {version - 1} → {version}</p>'
    if not diffs:
        return head + '<div class="empty">조각은 그대로입니다.</div>'
    rows = "".join(
        f'<tr class="{d.status}"><td class="doc">{STATUS[d.status]}<br>{_e(_where(d.locator))}</td>'
        f'<td class="t">{_e(d.before or "")}</td><td class="t">{_e(d.after or "")}</td></tr>'
        for d in diffs
    )
    return head + f"<table><tr><th>무엇</th><th>전</th><th>후</th></tr>{rows}</table>"


def handle(store: RunnerStore, method: str, path: str, query: dict[str, str], host: str, *,
           port: int, embedder: Embedder | None) -> tuple[int, str]:  # fmt: skip
    """(상태, HTML). 소켓 없이 부를 수 있게 따로 둔다."""
    if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
        return 400, "이 화면은 이 기계에서만 엽니다."
    if method != "GET":
        return 405, "읽기만 합니다."
    if path == "/":
        body = _search(store, query.get("q", ""), embedder)
        return 200, _page(store, "찾기", body, on="search", embedder=embedder)
    if path == "/changes":
        return 200, _page(store, "바뀐 곳", _changes(store), on="changes", embedder=embedder)
    parts = path.split("/")
    if len(parts) == 4 and parts[1] == "changes" and parts[3].isdigit():
        body = _detail(store, urllib.parse.unquote(parts[2]), int(parts[3]))
        if body is not None:
            return 200, _page(store, "바뀐 곳", body, on="changes", embedder=embedder)
    return 404, "없는 화면입니다."


def make_server(store: RunnerStore, *, port: int = 8765, embedder: Embedder | None
                ) -> HTTPServer:  # fmt: skip
    """요청을 하나씩 받는다: 한 사람이 쓰는 화면이고, sqlite 연결과 모델 하나를 스레드끼리 나누지 않는다."""

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, method: str) -> None:
            url = urllib.parse.urlsplit(self.path)
            query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
            code, page = handle(store, method, url.path, query, self.headers.get("Host", ""),
                                port=self.server.server_address[1], embedder=embedder)  # fmt: skip
            data = page.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header(
                "Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'"
            )
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            self._reply("GET")

        def do_POST(self):  # noqa: N802
            self._reply("POST")

        def log_message(self, *args):  # 질문 글이 터미널 기록에 남지 않게
            pass

    return HTTPServer(("127.0.0.1", port), Handler)


def run(store: RunnerStore, *, port: int = 8765, embedder: Embedder | None) -> None:
    server = make_server(store, port=port, embedder=embedder)
    try:
        server.serve_forever()
    finally:
        server.server_close()
