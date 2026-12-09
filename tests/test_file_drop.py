"""파일 올리기 출처(file_drop): 사람이 목록 파일의 새 판을 올리고, 판 사이의 변경을 찾는다 (source-catalog.md 3장)."""

import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import sqlalchemy as sa
from sqlalchemy.orm import sessionmaker

from noticedelta import people, programs, user_sources
from noticedelta.blobstore import LocalBlobStore
from noticedelta.db import make_engine, models
from noticedelta.grants import APP
from noticedelta.snapshot import run_snapshot
from noticedelta.source_tools import source_tools
from noticedelta.sources import file_drop
from noticedelta.sources.base import SourceError
from noticedelta.tool_gateway import ToolGateway

T0 = datetime(2026, 11, 27, 9, tzinfo=UTC)
V1 = "번호,사업명,마감,링크\n1,청년 창업 지원,2026-12-10,https://org.example/1\n2,수출 바우처,2026-12-20,\n3,R&D 과제,2027-01-05,\n"
V2 = "번호,사업명,마감,링크\n1,청년 창업 지원,2026-12-15,https://org.example/1\n3,R&D 과제,2027-01-05,\n4,판로 개척,2027-01-10,\n"


def test_files_are_read_as_rows_with_limits():
    rows = file_drop.parse(("﻿" + V1).encode("utf-8"), "csv")
    assert rows[0] == {"번호": "1", "사업명": "청년 창업 지원", "마감": "2026-12-10",
                       "링크": "https://org.example/1"}  # fmt: skip
    assert file_drop.parse(V1.encode("cp949"), "csv") == rows  # 엑셀이 낸 CP949도
    as_json = json.dumps({"items": [{"no": 1, "title": "가", "open": True, "x": None}]})
    assert file_drop.parse(as_json.encode(), "json") == [
        {"no": "1", "title": "가", "open": "true", "x": ""}]  # fmt: skip
    for bad, fmt, why in (
        (b'[{"a": {"b": 1}}]', "json", "객체나 배열"),
        (b'{"a": 1}', "json", "객체의 배열"),
        (b"a,a\n1,2\n", "csv", "같은 이름"),
        (b"a,b\n,\n", "csv", "줄이 하나도"),
        (b"x" * (file_drop.MAX_BYTES + 1), "csv", "너무 크다"),
    ):
        with pytest.raises(SourceError, match=why):
            file_drop.parse(bad, fmt)
    assert file_drop.format_of("list.bin", b'  [{"a":1}]') == "json"


def test_the_platform_proposes_id_title_and_link_columns():
    rows = file_drop.parse(V1.encode(), "csv")
    assert file_drop.propose(rows) == {"id": "번호", "title": "사업명", "url": "링크"}
    assert file_drop.id_problem(rows + [dict(rows[0])], "번호").endswith("달라야 한다)")
    no_id = file_drop.parse(b"kind,title\na,x\na,y\n", "csv")
    assert file_drop.propose(no_id)["id"] == "title"  # 겹치지 않는 칸을 고른다


@pytest.fixture
def env(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'f.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    tools = source_tools(factory, http=lambda: None, resolve=lambda h: True, now=lambda: T0)
    gate = ToolGateway(tools, chosen=[t.name for t in tools])
    with factory() as s:
        ids = {}
        for p in ("p1", "p2"):
            ids[p] = gate.open_session(s, app_id=APP.id, agent="a", person_id=p, now=T0).id
        s.commit()
    return factory, gate, ids


def call(env, who, name, **args):
    factory, gate, ids = env
    with factory() as s:
        return gate.call(s, ids[who], name, args, now=T0)


def register(env) -> str:
    factory, gate, _ = env
    probe = call(
        env, "p1", "probe_file", content=V1, filename="programs.csv", title="기관 사업 목록"
    )
    assert "3줄" in probe["say"] and "「번호」" in probe["say"]
    draft = probe["draft"]
    assert (
        draft["connector"] == {"kind": "file_drop", "format": "csv"} and draft["id"] == "f_programs"
    )
    out = call(env, "p1", "register_source", draft=draft)["action"]
    assert out["status"] == "held"  # 등록은 늘 사람이 확인한다
    with factory() as s:
        gate.approve(s, out["id"], by="person:p1", now=T0)
        s.commit()
        gate.commit_due(s, now=T0 + timedelta(minutes=10))
        assert s.get(models.Source, draft["id"]).base_url is None
    return draft["id"]


def test_only_the_owner_drops_editions_and_undo_withdraws(env):
    factory, gate, _ = env
    sid = register(env)
    first = call(env, "p1", "drop_file", source_id=sid, content=V1, filename="v1.csv")
    assert first["edition"] == 1 and first["rows"] == 3 and first["new"]
    assert call(env, "p1", "drop_file", source_id=sid, content=V1)["new"] is False  # 같은 파일
    assert (
        "내가 등록한"
        in call(env, "p2", "drop_file", source_id=sid, content=V2)["blocked"]["reason"]
    )
    dup = V2 + "4,또 판로,2027-01-11,\n"
    assert (
        "겹치는 값" in call(env, "p1", "drop_file", source_id=sid, content=dup)["blocked"]["reason"]
    )
    second = call(env, "p1", "drop_file", source_id=sid, content=V2, filename="v2.csv")
    assert second["edition"] == 2
    with factory() as s:
        assert user_sources.current_drop(s, sid).seq == 2
        gate.undo(s, second["action"]["id"], by="person:p1", now=T0)
        assert user_sources.current_drop(s, sid).seq == 1  # 거두면 앞의 판을 읽는다


def test_editions_are_collected_and_changes_found_between_them(env, tmp_path):
    factory, _, _ = env
    sid = register(env)
    root = tmp_path / "snap"
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))

    def collect(hour: int) -> None:
        def page(n: int):
            with factory() as s:
                return user_sources.read_current(s, sid) if n == 1 else []

        run_snapshot({sid: page}, http=http, root=root, now=lambda: datetime(2026, 11, 27, hour))

    collect(10)  # 올린 판이 없으면 빈 목록
    for hour, text in ((11, V1), (12, V2)):
        with factory() as s:
            user_sources.drop(s, sid, text.encode(), f"{hour}.csv", by="p1", at=T0)
            s.commit()
        collect(hour)
    with factory() as s:
        for path in sorted((root / "runs").glob("*.json")):
            programs.load_run(s, path, LocalBlobStore(root / "blobs"), programs.LoadSummary())
        s.commit()
        notices = {n.external_id: n for n in s.scalars(sa.select(models.Notice))}
        assert {k: n.status for k, n in notices.items()} == {
            "1": "open",
            "2": "closed",
            "3": "open",
            "4": "open",
        }  # 판에서 빠진 줄은 닫는다
        versions = s.scalars(sa.select(models.NoticeVersion).where(
            models.NoticeVersion.notice_id == notices["1"].id)).all()  # fmt: skip
        assert len(versions) == 2  # 마감이 바뀌었다
        assert notices["1"].url == "https://org.example/1" and notices["2"].url is None


def test_forgetting_a_person_stops_their_sources_and_clears_files(env):
    factory, _, _ = env
    sid = register(env)
    call(env, "p1", "drop_file", source_id=sid, content=V1)
    with factory() as s:
        assert user_sources.forget(s, "p1", at=T0) == 2
        s.commit()
        assert sid not in user_sources.sheets(s)
        [row] = user_sources.drops(s, sid)
        assert row.body is None and row.withdrawn_at is not None and row.rows == 3


def test_upload_and_withdraw_on_the_web(env):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from noticedelta.web.app import create_app
    from noticedelta.web.demo import seed_demo

    factory, _, _ = env
    with factory() as s:
        seed_demo(s, date(2026, 11, 27))
        p, token = people.create(s, at=T0)
        other, other_token = people.create(s, at=T0)
        for who in (p, other):
            s.add(models.Profile(person_id=who.id, attributes={}))
        s.commit()
        pid = p.id
    sheet = call(env, "p1", "probe_file", content=V1, filename="programs.csv")["draft"]
    sheet.update(owner=f"person:{pid}", id="f_web")
    with factory() as s:
        from noticedelta.catalog import SourceSheet

        user_sources.register(s, SourceSheet.model_validate(sheet), owner=pid, at=T0)
        s.commit()
    app = create_app(factory, today=lambda: date(2026, 11, 27), now=lambda: T0,
                     preview=lambda d, o: {})  # fmt: skip
    client = TestClient(app, follow_redirects=False)
    files = {"file": ("v1.csv", V1.encode("cp949"), "text/csv")}
    assert client.post(f"/p/{token}/sources/f_web/drop", files=files).status_code == 303
    page = client.get(f"/p/{token}/sources").text
    assert "f_web" in page and "v1.csv" in page and "거두기" in page
    bad = {"file": ("bad.csv", b"x,y\n1,2\n", "text/csv")}
    assert client.post(f"/p/{token}/sources/f_web/drop", files=bad).status_code == 400
    assert client.post(f"/p/{other_token}/sources/f_web/drop", files=files).status_code == 404
    with factory() as s:
        [d] = user_sources.drops(s, "f_web")
    assert client.post(f"/p/{other_token}/sources/drops/{d.id}/withdraw").status_code == 404
    assert client.post(f"/p/{token}/sources/drops/{d.id}/withdraw").status_code == 303
    assert "거둠" in client.get(f"/p/{token}/sources").text

    # 콘솔 쓰기 API(front-split PR B): 같은 일을 Bearer로
    auth = {"Authorization": f"Bearer {token}"}
    up = client.post("/api/console/sources/f_web/drop", files=files, headers=auth)
    assert up.status_code == 200 and up.json()["edition"] == 2
    bad_up = client.post("/api/console/sources/f_web/drop", files=bad, headers=auth)
    assert bad_up.status_code == 400 and bad_up.json()["error"]
    theirs = {"Authorization": f"Bearer {other_token}"}
    assert client.post("/api/console/sources/f_web/drop", files=files,
                       headers=theirs).status_code == 404  # fmt: skip
    assert client.post("/api/console/sources/f_web/drop", headers=auth).status_code == 400
    with factory() as s:
        newest = user_sources.drops(s, "f_web")[0]
    withdraw = f"/api/console/sources/drops/{newest.id}/withdraw"
    assert client.post(withdraw, json={}, headers=theirs).status_code == 404
    assert client.post(withdraw, json={}, headers=auth).status_code == 200


def test_review_fixes_detection_ignore_columns_and_odd_json(env, monkeypatch):
    # 이름 없이 넘긴 JSON은 내용으로 가른다
    probe = call(
        env,
        "p1",
        "probe_file",
        content='[{"no": 1, "title": "가나다"}, {"no": 2, "title": "라마"}]',
    )
    assert probe["draft"]["connector"]["format"] == "json" and probe["draft"]["id"] == "f_list"
    # 아주 큰 정수, 공백만 다른 칸 이름
    with pytest.raises(SourceError, match="JSON을 읽지 못했다"):
        file_drop.parse(b'[{"id": ' + b"1" * 5000 + b"}]", "json")
    with pytest.raises(SourceError, match="같은 이름"):
        file_drop.parse('[{"사업명": "a", "사업명 ": "b"}]'.encode(), "json")
    # 장의 ignore.keys는 바뀌어도 새 판이 아니다
    from noticedelta.catalog import SourceSheet

    draft = call(env, "p1", "probe_file", content=V1, filename="p.csv")["draft"]
    sheet = SourceSheet.model_validate(
        {**draft, "owner": "person:p1", "ignore": {"keys": ["링크"]}}
    )
    convert = file_drop.to_record("f_p", sheet)
    a, b = (convert({**file_drop.parse(V1.encode(), "csv")[0], "링크": u}) for u in ("x", "y"))
    assert a.content_hash == b.content_hash
    # 칸이 빠지거나 이름이 바뀐 판은 받지 않는다(모든 줄이 변경으로 잡히지 않게). 새 칸은 알린다
    sid = register(env)
    renamed = V1.replace("마감", "마감일")
    assert (
        "칸이 파일에 없다"
        in call(env, "p1", "drop_file", source_id=sid, content=renamed)["blocked"]["reason"]
    )
    no_id = "사업명,마감,링크\n가,2026-12-01,\n"
    assert "번호" in call(env, "p1", "drop_file", source_id=sid, content=no_id)["blocked"]["reason"]
    wider = V1.replace("링크\n", "링크,담당\n").replace("org.example/1\n", "org.example/1,김\n")
    assert call(env, "p1", "drop_file", source_id=sid, content=wider)["ignored_columns"] == ["담당"]
    # 동시에 올려 판 번호가 겹치면 다시 세어 넣는다
    factory, _, _ = env
    real, stale = user_sources._next_seq, iter([1])
    monkeypatch.setattr(user_sources, "_next_seq", lambda s, i: next(stale, None) or real(s, i))
    with factory() as s:
        row, new = user_sources.drop(s, sid, V2.encode(), "v2.csv", by="p1", at=T0)
        s.commit()
        assert new and row.seq == 2
    with factory() as s:
        user_sources.forget(s, "p1", at=T0)
        s.commit()
        assert {d.filename for d in user_sources.drops(s, sid)} == {""}  # 파일 이름도 지운다


def test_one_broken_user_source_does_not_block_the_load(env, tmp_path):
    """장의 keys에 항목 id가 빠진 출처(예전에 등록된 것)는 그 실행에서 건너뛰고 나머지는 넣는다."""
    factory, _, _ = env
    good = register(env)
    with factory() as s:
        user_sources.drop(s, good, V1.encode(), "v1.csv", by="p1", at=T0)
        body = dict(s.get(models.UserSourceRow, good).body)
        body = {**body, "id": "f_broken", "keys": {k: v for k, v in body["keys"].items()
                                                    if k != "번호"}}  # fmt: skip
        s.add(models.Source(id="f_broken", name="깨진 장"))
        s.add(models.UserSourceRow(id="f_broken", owner="p1", body=body, registered_at=T0))
        s.flush()
        user_sources.drop(s, "f_broken", V1.encode(), "v1.csv", by="p1", at=T0)
        s.commit()
    root = tmp_path / "snap"
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))

    def page(sid):
        def read(n):
            with factory() as s:
                return user_sources.read_current(s, sid) if n == 1 else []

        return read

    run_snapshot({good: page(good), "f_broken": page("f_broken")}, http=http, root=root,
                 now=lambda: datetime(2026, 11, 27, 11))  # fmt: skip
    summary = programs.LoadSummary()
    with factory() as s:
        [path] = sorted((root / "runs").glob("*.json"))
        programs.load_run(s, path, LocalBlobStore(root / "blobs"), summary)
        s.commit()
        sources = set(s.scalars(sa.select(models.Notice.source_id)))
    assert sources == {good}
    assert "f_broken" in summary.skipped


def test_a_file_sheet_without_its_id_column_in_keys_is_refused(env):
    probe = call(env, "p1", "probe_file", content=V1, filename="programs.csv", title="목록")
    draft = probe["draft"]
    draft["keys"] = {k: v for k, v in draft["keys"].items() if k != draft["item"]["id"]}
    err = call(env, "p1", "register_source", draft=draft)["error"]
    assert "keys" in err and "번호" in err


def test_direct_registration_checks_the_sheet_too(env):
    factory, _, _ = env
    probe = call(env, "p1", "probe_file", content=V1, filename="programs.csv", title="목록")
    draft = {**probe["draft"], "owner": "person:p1", "status": "private"}
    draft["keys"] = {k: v for k, v in draft["keys"].items() if k != "번호"}
    from noticedelta.catalog import SourceSheet
    from noticedelta.sources import CATALOG

    with factory() as s, pytest.raises(ValueError, match="번호"):
        user_sources.register(s, SourceSheet.model_validate(draft), owner="p1", at=T0,
                              operator=CATALOG)  # fmt: skip


def test_skipped_user_sources_show_as_errors_in_the_run_event():
    from noticedelta.pipeline import run_sources

    run = {"sources": {"kstartup": {"count": 3, "changed": 1, "error": None},
                       "f_broken": {"count": 2, "changed": 2, "error": None}}}  # fmt: skip
    summary = programs.LoadSummary(skipped={"f_broken": "항목 id 칸(번호)이 비었다"})
    out = run_sources(run, summary)
    assert out["kstartup"]["error"] is None
    assert "적재 건너뜀" in out["f_broken"]["error"] and "번호" in out["f_broken"]["error"]


def test_a_missing_blob_in_a_user_source_is_skipped_too(env, tmp_path):
    factory, _, _ = env
    good = register(env)
    with factory() as s:
        user_sources.drop(s, good, V1.encode(), "v1.csv", by="p1", at=T0)
        s.commit()
    root = tmp_path / "snap"
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))

    def read(n):
        with factory() as s:
            return user_sources.read_current(s, good) if n == 1 else []

    run_snapshot({good: read}, http=http, root=root, now=lambda: datetime(2026, 11, 27, 11))
    for blob in (root / "blobs").rglob("*"):
        if blob.is_file():
            blob.unlink()
    summary = programs.LoadSummary()
    with factory() as s:
        [path] = sorted((root / "runs").glob("*.json"))
        programs.load_run(s, path, LocalBlobStore(root / "blobs"), summary)
    assert good in summary.skipped
