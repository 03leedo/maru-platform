"""배포 직후 확인: 백엔드와 떼어 낸 프론트가 제대로 이어졌는지 본다(docs/deploy.md).

    uv run python scripts/smoke.py --api https://<백엔드> [--front https://<프론트>]

토큰은 쓰지 않는다. 대시보드 API가 토큰 없이는 401을 주는지, 프론트 출처에만 CORS를 여는지,
/ 가 프론트로 가는지, 프론트의 홈·대시보드·데모 자료가 뜨는지를 본다. 하나라도 틀리면 1로 끝난다.
"""

from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

Get = Callable[..., tuple[int, dict[str, str], str]]
PROBE_APP = "x"  # 없는 앱. 토큰이 없으니 401이어야 한다(앱이 있는지는 드러나지 않는다)


@dataclass(frozen=True)
class Result:
    name: str
    ok: bool
    detail: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # 302를 따라가지 않고 그대로 본다
        return None


def http_get(url: str, headers: dict[str, str] | None = None, method: str = "GET"):
    req = urllib.request.Request(url, headers=headers or {}, method=method)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=15) as r:
            body = r.read(200_000).decode("utf-8", "replace")
            return r.status, {k.lower(): v for k, v in r.headers.items()}, body
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, ""


def run(api: str, front: str | None, *, get: Get = http_get) -> list[Result]:
    api, front = api.rstrip("/"), (front or "").rstrip("/") or None
    out: list[Result] = []

    def check(name: str, ok: bool, detail: str) -> None:
        out.append(Result(name, ok, detail))

    probe = f"{api}/api/apps/{PROBE_APP}/dashboard"
    status, headers, _ = get(probe)
    check("api_needs_token", status == 401 and "bearer" in headers.get("www-authenticate", "").lower(),
          f"토큰 없이 {status}")  # fmt: skip
    status, _, body = get(f"{api}/privacy")
    check("backend_up", status == 200, f"/privacy {status}")
    if front is None:
        return out

    status, headers, _ = get(f"{api}/")
    location = headers.get("location", "").rstrip("/")
    check("home_redirects", status in (301, 302, 307, 308) and location == front,
          f"/ → {status} {location or '(없음)'}")  # fmt: skip
    pre = {"Origin": front, "Access-Control-Request-Method": "GET",
           "Access-Control-Request-Headers": "authorization"}  # fmt: skip
    status, headers, _ = get(probe, headers=pre, method="OPTIONS")
    allowed = headers.get("access-control-allow-origin", "")
    check(
        "api_cors",
        status == 200 and allowed == front,
        f"preflight {status}, 허용 출처 {allowed or '(없음)'}",
    )
    for name, path in (("front_home", "/"), ("front_dashboard", "/dashboard"),
                       ("front_demo", "/demo/dashboard.json")):  # fmt: skip
        status, _, body = get(front + path)
        check(name, status == 200 and bool(body), f"{path} {status}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--api", required=True, help="백엔드 주소")
    ap.add_argument("--front", help="떼어 낸 프론트 주소(있으면 이어짐까지 본다)")
    args = ap.parse_args()
    results = run(args.api, args.front)
    for r in results:
        print(f"{'통과' if r.ok else '실패'}  {r.name}: {r.detail}")
    sys.exit(0 if all(r.ok for r in results) else 1)


if __name__ == "__main__":
    main()
