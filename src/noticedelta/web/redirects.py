"""옛 주소 넘기기 (docs/superpowers/specs/2026-12-03-front-split-design.md 3장, PR D2).

프론트 주소(NOTICEDELTA_FRONT_URL)가 있으면 옛 화면 주소(GET)를 프론트의 같은 화면으로 302로 넘긴다.
경로에 있던 링크 토큰은 프론트 주소의 # 뒤로 옮긴다(# 뒤는 프론트 서버로도 가지 않는다).
첫 요청 한 번은 경로에 토큰이 남는다. 이미 그렇게 저장된 즐겨찾기라 피할 수 없다.

백엔드에 남는 것은 넘기지 않는다: /api/, /mcp, /metrics, /static/, /p/<토큰>/calendar.ics(달력 앱은
헤더를 못 보내 경로 토큰을 그대로 쓴다).
"""

from __future__ import annotations

from urllib.parse import parse_qsl, quote, unquote, urlencode

# /p/<토큰>/<이것> → 프론트 화면
MINE = {
    "": "/me", "list": "/me", "edit": "/me/edit", "delete": "/me/delete", "alerts": "/me/alerts",
    "console": "/console", "apps": "/console/apps", "sources": "/console/sources",
    "approvals": "/console/approvals", "manage": "/console/manage", "managers": "/console/managers",
}  # fmt: skip
# /p/<토큰>/<이것>/<값> → (프론트 화면, 값을 담을 쿼리 이름). invite는 값을 # 뒤에 둔다
WITH_VALUE = {"alerts": ("/me/alert", "id"), "a": ("/me/a", "app"), "apps": ("/console/app", "app")}


def _url(front: str, page: str, query: dict[str, str], hash_: dict[str, str]) -> str:
    q = f"?{urlencode(query)}" if query else ""
    h = f"#{urlencode(hash_)}" if hash_ else ""
    return f"{front.rstrip('/')}{page}{q}{h}"


def _first(name: str, value: str, old: dict[str, str]) -> dict[str, str]:
    """경로에서 꺼낸 값을 앞에 두고, 쿼리에 같은 이름이 있으면 뺀다(경로의 값이 이긴다)."""
    return {name: value, **{k: v for k, v in old.items() if k != name}}


def raw_path(raw: bytes | None, path: str) -> str:
    """요청의 날 경로(퍼센트 인코딩 그대로). %2F가 든 토큰을 나누지 않으려고 풀린 경로 대신 쓴다.
    인코딩하지 않은 UTF-8 바이트가 와도 글자로 읽는다. 날 경로가 없으면 풀린 경로를 다시 인코딩한다."""
    if raw:
        return raw.decode("utf-8", "surrogateescape")
    return quote(path, safe="/")


def front_redirect(path: str, query: str, front: str) -> str | None:
    """옛 주소(경로는 퍼센트 인코딩 그대로, 쿼리는 원문)를 넘길 프론트 주소로. 넘기지 않으면 None."""
    old = dict(parse_qsl(query, keep_blank_values=True))
    parts = [unquote(p) for p in path.strip("/").split("/")] if path.strip("/") else []
    if not parts:
        return None
    head, rest = parts[0], parts[1:]
    if head == "p":
        if not rest or not rest[0]:
            return None
        token, sub = rest[0], rest[1:]
        if sub == ["calendar.ics"]:
            return None  # 달력 구독은 백엔드에 남는다
        mark = {"token": token}
        if len(sub) == 2 and sub[0] == "invite":
            return _url(front, "/invite", {}, {"code": sub[1], **mark})
        if len(sub) == 2 and sub[0] in WITH_VALUE:
            page, name = WITH_VALUE[sub[0]]
            return _url(front, page, _first(name, sub[1], old), mark)
        page = MINE.get(sub[0] if len(sub) == 1 else "", "/me") if len(sub) <= 1 else "/me"
        return _url(front, page, old, mark)
    if head in ("grants", "privacy") and not rest:
        return _url(front, f"/{head}", old, {})
    if head == "programs" and len(rest) == 1:
        return _url(front, "/programs", {"id": rest[0]}, {})
    if head == "a" and len(rest) == 1:
        return _url(front, "/a", _first("app", rest[0], old), {})
    if head == "invite" and len(rest) == 1:
        return _url(front, "/invite", {}, {"code": rest[0]})
    return None
