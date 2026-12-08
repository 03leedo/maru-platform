"""발표용 서버 데모 넣기(talk_demo.seed_talk): 쇼핑몰 출처·판·앱, 사내 문서(러너) 앱, 데모 소유자."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from noticedelta import app_registry, people, user_sources
from noticedelta.db import make_engine, models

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
        for app_id in ("shop-help", "company-docs"):
            assert app_registry.OWNER in app_registry.roles_of(s, app_id, out["owner"])
        assert user_sources.current_drop(s, "shop_terms").filename == "terms-v1.json"


def test_second_run_changes_nothing_and_prints_no_token(factory):
    first = _seed(factory)
    again = _seed(factory)
    assert again["token"] is None and again["owner"] == first["owner"]
    assert again["sources"] == {"shop_help": 1, "shop_terms": 1}
    with factory() as s:
        assert s.query(models.Person).count() == 1
        assert len(user_sources.drops(s, "shop_help")) == 1


def test_new_link_gives_the_same_owner_a_new_token(factory):
    first = _seed(factory)
    out = _seed(factory, new_link=True)
    assert out["token"] and out["token"] != first["token"]
    with factory() as s:
        assert people.resolve(s, out["token"]) == first["owner"]


def test_someone_elses_source_is_not_taken_over(factory):
    from noticedelta.sources import CATALOG
    from noticedelta.talk_demo import SourceOwnedByOther, _sheet

    with factory() as s:
        other, _ = people.create(s, at=NOW)
        sheet = _sheet("shop_terms", "남의 약관", ["title", "body"], other.id)
        user_sources.register(s, sheet, owner=other.id, at=NOW, operator=CATALOG)
        s.commit()
    with pytest.raises(SourceOwnedByOther):
        _seed(factory)


def test_script_prints_token_once(factory):
    import importlib.util

    spec = importlib.util.spec_from_file_location("seed_talk", ROOT / "scripts" / "seed_talk.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    first, again = [], []
    assert mod.main([], factory=factory, out=first.append) == 0
    assert mod.main([], factory=factory, out=again.append) == 0
    assert any("한 번만" in line for line in first) and not any("한 번만" in x for x in again)
