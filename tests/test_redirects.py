"""옛 주소 넘기기 (프론트 분리 D2). 경로의 토큰은 프론트 주소의 # 뒤로 옮긴다."""

import pytest

from noticedelta.web.redirects import front_redirect

F = "https://maru.example"


@pytest.mark.parametrize(
    ("path", "query", "want"),
    [
        ("/p/T", "", "/me#token=T"),
        ("/p/T/", "", "/me#token=T"),
        ("/p/T", "group=near", "/me?group=near#token=T"),
        ("/p/T/list", "group=near", "/me?group=near#token=T"),
        ("/p/T/edit", "", "/me/edit#token=T"),
        ("/p/T/delete", "", "/me/delete#token=T"),
        ("/p/T/alerts", "", "/me/alerts#token=T"),
        ("/p/T/alerts/A1", "", "/me/alert?id=A1#token=T"),
        ("/p/T/a/watch-board", "", "/me/a?app=watch-board#token=T"),
        ("/p/T/console", "", "/console#token=T"),
        ("/p/T/apps", "", "/console/apps#token=T"),
        ("/p/T/apps/my-watch", "a=1&b=2", "/console/app?app=my-watch&a=1&b=2#token=T"),
        ("/p/T/sources", "", "/console/sources#token=T"),
        ("/p/T/approvals", "", "/console/approvals#token=T"),
        ("/p/T/manage", "", "/console/manage#token=T"),
        ("/p/T/managers", "", "/console/managers#token=T"),
        ("/p/T/invite/C9", "", "/invite#code=C9&token=T"),
        ("/p/T/something-new", "", "/me#token=T"),  # 모르는 하위 경로는 내 화면으로
        ("/p/a%2Fb/edit", "", "/me/edit#token=a%2Fb"),
        ("/grants", "deleted=1", "/grants?deleted=1"),
        ("/privacy", "", "/privacy"),
        ("/programs/demo-youth", "", "/programs?id=demo-youth"),
        ("/a/watch-board", "q=청년", "/a?app=watch-board&q=%EC%B2%AD%EB%85%84"),
        ("/invite/C9", "", "/invite#code=C9"),
    ],
)
def test_old_paths_go_to_the_front_with_the_token_after_hash(path, query, want):
    assert front_redirect(path, query, F + "/") == F + want


@pytest.mark.parametrize(
    "path",
    [
        "/p/T/calendar.ics",
        "/api/me/programs",
        "/mcp",
        "/metrics",
        "/static/console.css",
        "/",
        "/p/",
    ],
)
def test_what_stays_on_the_backend_is_not_moved(path):
    assert front_redirect(path, "", F) is None


def test_a_front_url_turns_old_screens_into_redirects(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from noticedelta.db import make_engine, models
    from noticedelta.web.app import create_app

    engine = make_engine(f"sqlite:///{tmp_path / 'r.db'}")
    models.Base.metadata.create_all(engine)
    client = TestClient(create_app(sessionmaker(engine), front_url=F), follow_redirects=False)
    r = client.get("/p/secret-token/alerts")
    assert r.status_code == 302 and r.headers["location"] == F + "/me/alerts#token=secret-token"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"
    assert client.post("/p/secret-token/delete").status_code != 302  # 넘기는 것은 GET만
    assert (
        client.get("/p/secret-token/calendar.ics").status_code == 404
    )  # 달력은 백엔드에(없는 링크)
    plain = TestClient(create_app(sessionmaker(engine)), follow_redirects=False)
    assert plain.get("/grants").status_code == 200  # 프론트 주소가 없으면 옛 화면 그대로
