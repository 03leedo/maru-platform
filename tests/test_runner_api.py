"""러너 v0 R2 (docs/superpowers/specs/2026-12-03-runner-v0-design.md 5장): 마루 쪽 러너 토큰과 보고."""

from datetime import UTC, date, datetime

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from noticedelta import app_registry, people, runners  # noqa: E402
from noticedelta.db import make_engine, models  # noqa: E402
from noticedelta.web.app import create_app  # noqa: E402

AT = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
APP = "clinic-notes"


def report(**extra):
    return {
        "runner_version": "0.1",
        "documents": 3,
        "segments": 40,
        "failed": 0,
        "scanned_at": "2026-12-04T09:00:00+00:00",
        "changes": [
            {"doc": "0123456789abcdef", "version": 2, "added": 1, "removed": 0, "modified": 2,
             "at": "2026-12-04T08:59:00+00:00"},
        ],
        **extra,
    }  # fmt: skip


@pytest.fixture
def env(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'r.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as s:
        owner, owner_token = people.create(s, at=AT)
        manager, manager_token = people.create(s, at=AT)
        _, stranger_token = people.create(s, at=AT)
        app_registry.add_member(s, APP, owner.id, app_registry.OWNER, at=AT)
        app_registry.add_member(s, APP, manager.id, app_registry.MANAGER, at=AT, label="기관")
        s.commit()
    app = create_app(factory, today=lambda: date(2026, 12, 4))
    client = TestClient(app, follow_redirects=False)
    return (
        client,
        factory,
        {"owner": owner_token, "manager": manager_token, "stranger": stranger_token},
    )


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def issue(client, token, label="1층 상담실 PC"):
    return client.post(f"/api/console/apps/{APP}/runners", json={"label": label},
                       headers=bearer(token))  # fmt: skip


def test_owner_issues_a_token_once_and_it_is_stored_only_as_a_hash(env):
    client, factory, t = env
    r = issue(client, t["owner"])
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["label"] == "1층 상담실 PC" and len(body["token"]) >= 24
    with factory() as s:
        row = s.get(models.RunnerRow, body["id"])
        assert row.token_hash == people.hash_token(body["token"]) and body["token"] not in str(
            row.__dict__
        )
    listed = client.get(f"/api/console/apps/{APP}/runners", headers=bearer(t["owner"])).json()
    assert [x["id"] for x in listed["runners"]] == [body["id"]]
    assert "token" not in listed["runners"][0] and "token_hash" not in listed["runners"][0]


def test_only_owner_issues_and_revokes_members_read_strangers_get_nothing(env):
    client, _, t = env
    assert issue(client, t["manager"]).status_code == 403
    assert issue(client, t["stranger"]).status_code == 403
    rid = issue(client, t["owner"]).json()["id"]
    seen = client.get(f"/api/console/apps/{APP}/runners", headers=bearer(t["manager"]))
    assert seen.status_code == 200 and seen.json()["owner"] is False
    assert (
        client.get(f"/api/console/apps/{APP}/runners", headers=bearer(t["owner"])).json()["owner"]
        is True
    )
    assert (
        client.get(f"/api/console/apps/{APP}/runners", headers=bearer(t["stranger"])).status_code
        == 403
    )
    revoke = f"/api/console/apps/{APP}/runners/{rid}/revoke"
    assert client.post(revoke, json={}, headers=bearer(t["manager"])).status_code == 403
    assert client.post(f"/api/console/apps/other/runners/{rid}/revoke", json={},
                       headers=bearer(t["owner"])).status_code == 403  # fmt: skip


def test_labels_are_checked(env):
    client, _, t = env
    assert issue(client, t["owner"], label="  ").status_code == 400
    assert issue(client, t["owner"], label="가" * 51).status_code == 400
    r = client.post(
        f"/api/console/apps/{APP}/runners", data={"label": "x"}, headers=bearer(t["owner"])
    )
    assert r.status_code == 415


def test_report_updates_last_seen_and_shows_in_the_list(env):
    client, _, t = env
    token = issue(client, t["owner"]).json()["token"]
    r = client.post("/api/runner/report", json=report(), headers=bearer(token))
    assert r.status_code == 200 and r.json() == {"ok": True}
    got = client.get(f"/api/console/apps/{APP}/runners", headers=bearer(t["manager"])).json()
    one = got["runners"][0]
    assert one["last_seen_at"] and one["report"]["documents"] == 3
    assert one["report"]["changes"][0] == report()["changes"][0]


def test_revoked_and_wrong_tokens_are_refused(env):
    client, _, t = env
    made = issue(client, t["owner"]).json()
    assert (
        client.post("/api/runner/report", json=report(), headers=bearer("nope" * 8)).status_code
        == 401
    )
    assert client.post("/api/runner/report", json=report()).status_code == 401
    r = client.post(f"/api/console/apps/{APP}/runners/{made['id']}/revoke", json={},
                    headers=bearer(t["owner"]))  # fmt: skip
    assert r.status_code == 200
    assert (
        client.post("/api/runner/report", json=report(), headers=bearer(made["token"])).status_code
        == 401
    )
    listed = client.get(f"/api/console/apps/{APP}/runners", headers=bearer(t["owner"])).json()
    assert listed["runners"][0]["revoked_at"]
    # 사람 링크 토큰으로는 보고할 수 없고, 러너 토큰으로는 콘솔을 열 수 없다
    assert (
        client.post("/api/runner/report", json=report(), headers=bearer(t["owner"])).status_code
        == 401
    )
    fresh = issue(client, t["owner"]).json()["token"]
    assert client.get("/api/console", headers=bearer(fresh)).status_code == 401


@pytest.mark.parametrize(
    "bad",
    [
        report(changes=[{"doc": "김환자_상담.txt", "version": 1, "added": 0, "removed": 0,
                         "modified": 0, "at": "2026-12-04T08:59:00+00:00"}]),
        report(text="민감한 본문"),
        report(documents=-1),
        report(documents="3"),
        report(changes=[report()["changes"][0]] * 21),
        report(scanned_at="x" * 100),
        report(runner_version=None),
    ],
)  # fmt: skip
def test_reports_carry_only_counts_and_hashes(env, bad):
    client, factory, t = env
    token = issue(client, t["owner"]).json()["token"]
    assert client.post("/api/runner/report", json=bad, headers=bearer(token)).status_code == 400
    with factory() as s:
        assert s.query(models.RunnerRow).one().last_report is None


def test_reports_are_rate_limited_per_runner(env):
    client, _, t = env
    token = issue(client, t["owner"]).json()["token"]
    codes = [client.post("/api/runner/report", json=report(), headers=bearer(token)).status_code
             for _ in range(runners.REPORTS_PER_MINUTE + 1)]  # fmt: skip
    assert codes[:-1] == [200] * runners.REPORTS_PER_MINUTE and codes[-1] == 429


def test_link_sends_the_report_without_leaking_the_token(monkeypatch):
    from noticedelta.runner import link

    sent = {}

    class Resp:
        status_code = 200

    def post(url, json, headers, timeout):
        sent.update(url=url, json=json, headers=headers)
        return Resp()

    monkeypatch.setenv("NOTICEDELTA_RUNNER_URL", "https://maru.example/")
    monkeypatch.setenv("NOTICEDELTA_RUNNER_TOKEN", "secret-runner-token")
    cfg = link.from_env()
    assert cfg is not None and "secret-runner-token" not in repr(cfg)
    msg = link.send(cfg, report(), post=post)
    assert sent["url"] == "https://maru.example/api/runner/report"
    assert sent["headers"]["Authorization"] == "Bearer secret-runner-token"
    assert "secret-runner-token" not in msg

    def refused(url, json, headers, timeout):
        r = Resp()
        r.status_code = 401
        return r

    def down(url, json, headers, timeout):
        raise OSError("연결 거부: secret-runner-token")

    assert "401" in link.send(cfg, report(), post=refused)
    out = link.send(cfg, report(), post=down)
    assert "secret-runner-token" not in out and "보내지 못" in out
    monkeypatch.delenv("NOTICEDELTA_RUNNER_TOKEN")
    assert link.from_env() is None


def test_cli_scan_reports_when_linked(tmp_path, monkeypatch):
    from noticedelta.runner import cli, link

    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "a.txt").write_text("다음 면담은 금요일", encoding="utf-8")
    got = []
    monkeypatch.setattr(link, "send", lambda cfg, rep, **kw: got.append(rep) or "보고를 보냈습니다")
    monkeypatch.setenv("NOTICEDELTA_RUNNER_URL", "https://maru.example")
    monkeypatch.setenv("NOTICEDELTA_RUNNER_TOKEN", "tok")
    lines: list[str] = []
    assert cli.main(["scan", str(folder), "--db", str(tmp_path / "r.db"), "--text-only"],
                    out=lines.append) == 0  # fmt: skip
    assert got and got[0]["documents"] == 1 and "a.txt" not in str(got[0])
    assert lines[-1] == "보고를 보냈습니다"


# --- 리뷰(PR 104)에서 나온 경우들 ---


@pytest.mark.parametrize(
    "bad",
    [
        report(scanned_at="김환자_상담.txt"),
        report(scanned_at="2026-12-04T09:00:00"),  # 시간대 없는 시각
        report(changes=[{**report()["changes"][0], "at": "김환자_상담.txt"}]),
        report(runner_version="김환자"),
    ],
)
def test_times_and_versions_cannot_carry_names(env, bad):
    client, _, t = env
    token = issue(client, t["owner"]).json()["token"]
    assert client.post("/api/runner/report", json=bad, headers=bearer(token)).status_code == 400


def test_times_are_stored_in_one_shape(env):
    client, factory, t = env
    token = issue(client, t["owner"]).json()["token"]
    got = report(scanned_at="2026-12-04T18:00:00+09:00")
    assert client.post("/api/runner/report", json=got, headers=bearer(token)).status_code == 200
    with factory() as s:
        assert (
            s.query(models.RunnerRow).one().last_report["scanned_at"] == "2026-12-04T09:00:00+00:00"
        )


def test_valid_runner_is_not_blocked_by_other_failures_from_the_same_address(env):
    client, _, t = env
    token = issue(client, t["owner"]).json()["token"]
    for _ in range(200):  # 같은 주소(기관 NAT)에서 틀린 토큰이 한도를 채운다
        client.get("/api/console", headers=bearer("wrong-token-xxxxxxxxxxxx"))
    assert (
        client.post("/api/runner/report", json=report(), headers=bearer("still-wrong")).status_code
        == 429
    )
    assert (
        client.post("/api/runner/report", json=report(), headers=bearer(token)).status_code == 200
    )


def test_reports_every_ten_seconds_fit_the_limit():
    from noticedelta.runner import cli

    assert 60 / cli.MIN_EVERY < runners.REPORTS_PER_MINUTE


def test_link_wants_https_except_on_this_machine(monkeypatch):
    from noticedelta.runner import link

    monkeypatch.setenv("NOTICEDELTA_RUNNER_TOKEN", "tok")
    for url, ok in [("http://maru.example", False), ("https://maru.example", True),
                    ("http://localhost:8765", True), ("http://127.0.0.1:8765", True), ("ftp://x", False)]:  # fmt: skip
        monkeypatch.setenv("NOTICEDELTA_RUNNER_URL", url)
        if ok:
            assert link.from_env() is not None, url
        else:
            with pytest.raises(link.BadLink):
                link.from_env()

    class Moved:
        status_code = 308

    cfg = link.Link("https://maru.example", "tok")
    assert "주소" in link.send(cfg, report(), post=lambda *a, **k: Moved())


def test_watch_reports_even_when_a_scan_fails_and_stops_after_401(tmp_path, monkeypatch):
    from noticedelta.runner import cli, link

    folder = tmp_path / "f"
    folder.mkdir()
    monkeypatch.setenv("NOTICEDELTA_RUNNER_URL", "https://maru.example")
    monkeypatch.setenv("NOTICEDELTA_RUNNER_TOKEN", "tok")
    monkeypatch.setattr(cli, "scan", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    sent = []

    def send(cfg, rep, **kw):
        sent.append(rep)
        return link.REFUSED if len(sent) == 2 else "보고를 보냈습니다"

    monkeypatch.setattr(link, "send", send)
    lines: list[str] = []
    cli.main(["watch", str(folder), "--db", str(tmp_path / "r.db"), "--text-only", "--every", "10"],
             out=lines.append, sleep=lambda s: None, rounds=4)  # fmt: skip
    assert len(sent) == 2  # 실패한 훑기에도 살아 있다고 보고하고, 401 뒤에는 보내지 않는다
    assert lines[-1].startswith("이번 훑기 실패")


def test_cli_watch_interval_is_bounded(tmp_path):
    from noticedelta.runner import cli

    for every in ("5", "301"):
        with pytest.raises(SystemExit):
            cli.main(["watch", str(tmp_path), "--every", every], out=lambda s: None)
