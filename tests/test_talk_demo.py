"""발표용 서버 데모 넣기(talk_demo.seed_talk): 쇼핑몰 출처·판·앱, 사내 문서(러너) 앱, 데모 소유자."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from noticedelta import app_registry, people, user_sources
from noticedelta.db import make_engine, models
from noticedelta.sources import CATALOG

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 9, tzinfo=UTC)


@pytest.fixture
def factory(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 't.db'}")
    models.Base.metadata.create_all(engine)
    return sessionmaker(engine)


def _seed(factory, **kw):
    from noticedelta.talk_demo import seed_talk

    with factory() as s:
        out = seed_talk(s, root=ROOT, now=NOW, **kw)
        s.commit()
    return out


def _stranger_source(factory, sid):
    from noticedelta.talk_demo import _sheet

    with factory() as s:
        other = people.create(s, at=NOW)[0].id
        user_sources.register(s, _sheet(sid, "남의 것", ["id", "title", "body"], other),
                              owner=other, at=NOW, operator=CATALOG)  # fmt: skip
        s.commit()
    return other


def test_first_run_creates_owner_sources_and_apps(factory):
    out = _seed(factory)
    assert out["token"]
    assert out["sources"] == {"shop_help": 1, "shop_terms": 1}
    assert sorted(out["apps"]) == ["company-docs@1", "shop-help@1"]
    with factory() as s:
        assert people.resolve(s, out["token"]) == out["owner"]
        shop = app_registry.current(s, "shop-help")
        assert shop.owner == f"person:{out['owner']}" and shop.search.public is not None
        docs = app_registry.current(s, "company-docs")
        assert docs.sensitivity == "personal" and docs.search is None
        assert "바람마켓" not in docs.dashboard.title
        assert [u.id for u in docs.sources] == ["garam_docs"]
        for app_id in ("shop-help", "company-docs"):
            assert app_registry.OWNER in app_registry.roles_of(s, app_id, out["owner"])
        assert user_sources.current_drop(s, "shop_terms").filename == "terms-v1.json"


def test_rerun_with_owner_token_changes_nothing(factory):
    first = _seed(factory)
    again = _seed(factory, owner_token=first["token"])
    assert again["token"] is None and again["owner"] == first["owner"]
    assert again["sources"] == {"shop_help": 1, "shop_terms": 1}
    with factory() as s:
        assert s.query(models.Person).count() == 1
        assert len(user_sources.drops(s, "shop_help")) == 1


def test_rerun_without_token_is_refused(factory):
    from noticedelta.talk_demo import SeedRefused

    _seed(factory)
    with pytest.raises(SeedRefused, match="TALK_OWNER_TOKEN"):
        _seed(factory)


def test_wrong_or_forgotten_owner_token_is_refused(factory):
    from noticedelta.talk_demo import SeedRefused

    first = _seed(factory)
    with pytest.raises(SeedRefused):
        _seed(factory, owner_token="nope")
    with factory() as s:
        people.forget(s, first["owner"], at=NOW)
        s.commit()
    with pytest.raises(SeedRefused):
        _seed(factory, owner_token=first["token"])


@pytest.mark.parametrize("sid", ["shop_help", "shop_terms", "garam_docs"])
def test_someone_elses_source_is_not_taken_over(factory, sid):
    from noticedelta.talk_demo import SeedRefused

    _stranger_source(factory, sid)
    with pytest.raises(SeedRefused):
        _seed(factory)
    with factory() as s:  # 남의 출처에 판이 올라가지 않았고 아무것도 만들지 않았다
        assert user_sources.current_drop(s, sid) is None
        assert app_registry.exists(s, "shop-help") is False
        assert s.query(models.Person).count() == 1


def test_someone_elses_source_is_refused_even_with_owner_token(factory):
    from noticedelta.talk_demo import SeedRefused

    with factory() as s:
        _, token = people.create(s, at=NOW)
        s.commit()
    _stranger_source(factory, "shop_terms")
    with pytest.raises(SeedRefused, match="shop_terms"):
        _seed(factory, owner_token=token)


def test_someone_elses_app_is_refused(factory):
    from noticedelta.talk_demo import SeedRefused

    first = _seed(factory)
    with factory() as s:
        other, _ = people.create(s, at=NOW)
        for row in s.query(models.AppMemberRow).filter_by(app_id="company-docs").all():
            s.delete(row)
        s.flush()
        app_registry.add_member(s, "company-docs", other.id, app_registry.OWNER, at=NOW)
        s.commit()
    with pytest.raises(SeedRefused, match="company-docs"):
        _seed(factory, owner_token=first["token"])


def test_removed_source_is_refused_clearly(factory):
    from noticedelta.talk_demo import SeedRefused

    first = _seed(factory)
    with factory() as s:
        assert user_sources.remove(s, "shop_terms", owner=first["owner"], at=NOW)
        s.commit()
    with pytest.raises(SeedRefused, match="거둔"):
        _seed(factory, owner_token=first["token"])


def test_script_prints_token_once_and_reads_owner_token_from_env(factory, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("seed_talk", ROOT / "scripts" / "seed_talk.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.delenv("TALK_OWNER_TOKEN", raising=False)
    first, again = [], []
    assert mod.main([], factory=factory, out=first.append) == 0
    at = next(i for i, x in enumerate(first) if "한 번만" in x)
    token = first[at + 1]
    assert mod.main([], factory=factory, out=again.append) == 2  # 토큰 없이 다시: 멈춘다
    monkeypatch.setenv("TALK_OWNER_TOKEN", token)
    again.clear()
    assert mod.main([], factory=factory, out=again.append) == 0
    assert not any("한 번만" in x for x in again)


def test_demo_sheets_keep_the_item_id_and_old_sheets_are_repaired(factory):
    from noticedelta.catalog import SourceSheet
    from noticedelta.sources import file_drop

    first = _seed(factory)
    with factory() as s:
        for sid in ("shop_help", "shop_terms"):
            sheet = SourceSheet.model_validate(s.get(models.UserSourceRow, sid).body)
            convert = file_drop.to_record(sid, sheet)
            [row] = file_drop.parse(user_sources.current_drop(s, sid).body, "json")[:1]
            rec = convert(row)
            assert convert(rec.raw).external_id == rec.external_id  # 적재가 원본에서 다시 바꾼다
        row = s.get(models.UserSourceRow, "shop_help")  # 예전 장(id 칸 없음)으로 되돌린다
        row.body = {
            **row.body,
            "title": "콘솔에서 바꾼 제목",
            "keys": {k: v for k, v in row.body["keys"].items() if k != "id"},
        }
        s.commit()
    out = _seed(factory, owner_token=first["token"])
    assert out["repaired"] == ["shop_help"]
    with factory() as s:
        body = s.get(models.UserSourceRow, "shop_help").body
        assert "id" in body["keys"] and body["title"] == "콘솔에서 바꾼 제목"  # keys만 고친다


def test_worker_revive_flag_commits_even_with_status(monkeypatch):
    src = (ROOT / "scripts" / "worker.py").read_text(encoding="utf-8")
    at = src.index("args.revive_loads")
    assert "s.commit()" in src[at : src.index("if not args.status", at)]
