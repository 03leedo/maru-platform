"""가상 쇼핑몰(바람마켓) 고객센터: 자료, 앱 정의, 공개 검색을 부르는 정적 사이트."""

import json
from pathlib import Path

from noticedelta.appspec import check_app
from noticedelta.sources import file_drop

ROOT = Path(__file__).resolve().parents[1]
SHOP = ROOT / "demo-data" / "shop"
SITE = ROOT / "web" / "public" / "shop"


def _rows(name):
    return file_drop.parse((SHOP / name).read_bytes(), "json")


def test_shop_app_definition_validates():
    data = json.loads((SHOP / "shop-help.app.json").read_text(encoding="utf-8"))
    app, problems = check_app(data)
    assert problems == [] and app is not None
    assert app.sensitivity == "public" and app.search.public.origins[0] == "https://maru.pusan.dev"
    assert app.search.embedding == "intfloat/multilingual-e5-small"
    assert {u.id for u in app.sources} == {"shop_help", "shop_terms"}


def test_help_rows_are_file_drop_ready():
    rows = _rows("help.json")
    assert len(rows) == 40
    assert file_drop.propose(rows)["id"] == "id"
    assert {r["category"] for r in rows} == {"주문", "배송", "교환반품", "결제", "회원"}


def test_terms_v2_changes_three_articles():
    v1 = {r["id"]: r for r in _rows("terms-v1.json")}
    v2 = {r["id"]: r for r in _rows("terms-v2.json")}
    assert len(v1) == 12 and len(v2) == 13
    changed = [k for k in v1 if v1[k] != v2[k]]
    added = set(v2) - set(v1)
    assert len(changed) == 2 and len(added) == 1


def test_site_never_uses_innerhtml_for_results():
    js = (SITE / "shop.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "textContent" in js
    html = (SITE / "index.html").read_text(encoding="utf-8")
    assert 'data-api="https://maru-api.pusan.dev"' in html and 'data-app="shop-help"' in html
