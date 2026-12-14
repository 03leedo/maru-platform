"""콘솔 데모 자료: 가상 앱 둘, 파일 출처, 주의할 일, 수집 기록 (콘솔 설계 "데모 자료")."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import sessionmaker

from noticedelta import app_registry, user_sources, vault
from noticedelta.appspec import check_app
from noticedelta.db import make_engine, models
from noticedelta.sources import CATALOG
from noticedelta.web.demo import (
    DEMO_APPS,
    DEMO_SOURCE,
    DEMO_TOKEN,
    refresh_console_demo,
    seed_console_demo,
    seed_demo,
)

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from noticedelta.web.app import create_app  # noqa: E402

T0 = datetime(2026, 12, 1, 0, tzinfo=UTC)  # 한국 시간 9시
TABLES = (models.Person, models.AppDefinitionRow, models.AppMemberRow, models.UserSourceRow,
          models.SourceDropRow, models.SourceDrift, models.OutboxAlert, models.ToolActionRow,
          models.RecordRow, models.SubscriptionRow, models.Item, models.Notice)  # fmt: skip


def fresh_db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'demo.db'}")
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as s:
        seed_demo(s, date(2026, 12, 1))
        s.commit()
    return factory


def counts(factory):
    with factory() as s:
        return {t.__name__: s.scalar(sa.select(sa.func.count()).select_from(t)) for t in TABLES}


def held_enable_cards(factory):
    with factory() as s:
        return s.scalars(
            sa.select(models.ToolActionRow).where(
                models.ToolActionRow.tool == "enable_app", models.ToolActionRow.status == "held"
            )
        ).all()


def test_console_demo_fills_every_screen_and_is_idempotent(tmp_path):
    factory = fresh_db(tmp_path)
    root = tmp_path / "snap"
    link = seed_console_demo(factory, now=T0, root=root)
    assert link == f"/p/{DEMO_TOKEN}/console"
    before = counts(factory)
    assert seed_console_demo(factory, now=T0, root=root) == link
    assert counts(factory) == before  # 두 번 넣어도 늘지 않는다
    assert len(list((root / "runs").glob("*.json"))) == 28
    with factory() as s:
        sheets = {**CATALOG, **user_sources.sheets(s)}
        keys = {sid: sh.readable_keys() for sid, sh in sheets.items()}
        meta = {sid: set(sh.meta) for sid, sh in sheets.items()}
        for app_id in DEMO_APPS:  # 정의가 검증을 통과한다
            for row in s.scalars(
                sa.select(models.AppDefinitionRow).where(models.AppDefinitionRow.app_id == app_id)
            ):
                _, problems = check_app(row.body, sources=keys, meta=meta)
                assert problems == [], (app_id, row.version, problems)
        assert app_registry.current(s, "deadline-watch").version == 2
        assert app_registry.current(s, "busan-watch").version == 1
        assert DEMO_SOURCE in user_sources.sheets(s)

    c = TestClient(create_app(factory, now=lambda: T0, today=lambda: date(2026, 12, 1),
                              snapshots=root, demo_link=link,
                              cipher=vault.Cipher(vault.Cipher.new_key())))  # fmt: skip
    home = c.get(link).text
    for name in ("승인 기다림", "붙잡힌 알림", "출처 형식 변화", "하루 한도", "수집 문제"):
        assert name in home, name
    assert "18,400 / 20,000" in home and "판 3을 켜려 합니다" in home
    assert "알림 9개" in home and "알림 3개" in home  # 지난 7일 나간 알림(가상)
    assert "바뀌기 전" in home and "바뀐 뒤" in home  # 대비 무늬를 화면 읽기 프로그램도 읽는다
    detail = c.get(f"/p/{DEMO_TOKEN}/apps/deadline-watch").text
    assert "판 3" in detail and "초안" in detail
    sources = c.get(f"/p/{DEMO_TOKEN}/sources").text
    assert "(가상) 부산 창업지원단 공고 목록" in sources and "biz_trgt_age" in sources
    assert "(가상) 부산 보육기업 공고 알림" in sources  # 파일 출처를 읽는 앱
    assert f'href="{link}"' in c.get("/").text


def test_refresh_replaces_an_expired_request(tmp_path):
    factory = fresh_db(tmp_path)
    root = tmp_path / "snap"
    seed_console_demo(factory, now=T0, root=root)
    [first] = held_enable_cards(factory)
    refresh_console_demo(factory, now=T0 + timedelta(hours=25), root=root)  # 승인 기한(24시간) 지남
    with factory() as s:
        assert s.get(models.ToolActionRow, first.id).status == "discarded"
    [again] = held_enable_cards(factory)
    assert again.id != first.id
    refresh_console_demo(factory, now=T0 + timedelta(hours=26), root=root)
    assert [a.id for a in held_enable_cards(factory)] == [again.id]  # 기한 안이면 그대로


def test_refresh_tops_up_today_usage_once(tmp_path):
    from noticedelta import flight

    factory = fresh_db(tmp_path)
    root = tmp_path / "snap"
    seed_console_demo(factory, now=T0, root=root)
    refresh_console_demo(factory, now=T0 + timedelta(minutes=5), root=root)
    with factory() as s:
        ref = app_registry.usage_ref("deadline-watch", "grant-alerts")
        assert flight.spent_tokens(s, T0 - timedelta(hours=9), refs=[ref]) == 18_400
    nxt = T0 + timedelta(days=1)  # 다음 날 띄우면 그날 몫을 새로 남긴다
    refresh_console_demo(factory, now=nxt, root=root)
    with factory() as s:
        assert flight.spent_tokens(s, nxt - timedelta(hours=9), refs=[ref]) == 18_400


def test_demo_shows_the_held_source_on_every_app_that_reads_it(tmp_path):
    factory = fresh_db(tmp_path)
    root = tmp_path / "snap"
    link = seed_console_demo(factory, now=T0, root=root)
    c = TestClient(create_app(factory, now=lambda: T0, snapshots=root, demo_link=link,
                              cipher=vault.Cipher(vault.Cipher.new_key())))  # fmt: skip
    assert "출처 형식 변화" in c.get(f"/p/{DEMO_TOKEN}/apps/busan-watch").text  # kstartup을 읽는다


def test_refresh_drops_an_approved_request_the_worker_never_ran(tmp_path):
    from noticedelta.agent import build_gateway

    factory = fresh_db(tmp_path)
    root = tmp_path / "snap"
    seed_console_demo(factory, now=T0, root=root)
    [card] = held_enable_cards(factory)
    gate = build_gateway(factory)
    with factory() as s:
        gate.approve(s, card.id, by="person:demo", now=T0)  # 데모에는 워커가 없다
        s.commit()
    refresh_console_demo(factory, now=T0 + timedelta(hours=25), root=root)
    with factory() as s:
        assert s.get(models.ToolActionRow, card.id).status == "discarded"
    assert len(held_enable_cards(factory)) == 1  # 다음 데모에서 다시 승인할 수 있다


def test_demo_has_a_watchlist_app_with_a_watcher(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from noticedelta.web.app import create_app
    from noticedelta.web.demo import DEMO_WATCHER

    factory = fresh_db(tmp_path)
    seed_console_demo(factory, now=T0, root=tmp_path / "snap")
    before = counts(factory)
    seed_console_demo(factory, now=T0, root=tmp_path / "snap")
    assert counts(factory) == before  # 지켜보기 데모도 두 번 넣어도 늘지 않는다
    c = TestClient(create_app(factory, now=lambda: T0, cipher=vault.Cipher(vault.Cipher.new_key())))
    page = c.get("/a/watch-board").text
    assert "(가상) 공고 지켜보기" in page and "(가상) 2026 청년 창업 사관학교" in page
    mine = c.get(f"/p/{DEMO_WATCHER}/a/watch-board").text
    assert "12월 17일" in mine and "지켜보는 공고" in mine


def test_console_demo_has_an_agent_app_with_llm_calls(tmp_path):
    """콘솔 LLM 화면 데모: 가상 에이전트 앱 하나와 이틀치 호출 기록(실패·대체 섞임) (LLM 문 (나) Task 6)."""
    from noticedelta.door.apps import load
    from noticedelta.web.demo import DEMO_AGENT_APP

    factory = fresh_db(tmp_path)
    seed_console_demo(factory, now=T0, root=tmp_path / "snap")
    with factory() as s:
        n = s.scalar(sa.select(sa.func.count()).select_from(models.LlmCallRow))
        sessions = s.scalar(sa.select(sa.func.count(sa.distinct(models.LlmCallRow.session))))
        bad = s.scalar(
            sa.select(sa.func.count())
            .select_from(models.LlmCallRow)
            .where(models.LlmCallRow.outcome != "ok")
        )
        a = load(s, DEMO_AGENT_APP)
    assert (
        a is not None
        and a.title.startswith("(가상)")
        and n >= 60
        and sessions >= 40
        and 0 < bad < n // 3
    )
    seed_console_demo(factory, now=T0, root=tmp_path / "snap")
    with factory() as s:
        assert (
            s.scalar(sa.select(sa.func.count()).select_from(models.LlmCallRow)) == n
        )  # 두 번 넣어도 같다
    client = TestClient(create_app(factory, now=lambda: T0, door=_door_cfg()))
    d = client.get(
        f"/api/console/apps/{DEMO_AGENT_APP}/llm", headers={"Authorization": f"Bearer {DEMO_TOKEN}"}
    ).json()
    assert (
        d["owner"] is True
        and d["diagnosis"]["judged"] is True
        and len(d["runs"]) == 50
        and d["flows"]
    )


def _door_cfg():
    import httpx

    from noticedelta.door.proxy import DoorConfig

    return DoorConfig(
        transport=httpx.MockTransport(lambda r: httpx.Response(500)), writer_thread=False
    )


def test_agent_demo_follows_the_clock(tmp_path):
    """며칠 뒤에 띄워도 데모 에이전트 앱의 '오늘'이 비지 않는다: refresh가 호출 기록을 지금 쪽으로 옮긴다."""
    from noticedelta.web.demo import DEMO_AGENT_APP

    factory = fresh_db(tmp_path)
    seed_console_demo(factory, now=T0, root=tmp_path / "snap")
    later = T0 + timedelta(days=3, hours=5)
    refresh_console_demo(factory, now=later, root=tmp_path / "snap")
    with factory() as s:
        newest = s.scalar(sa.select(sa.func.max(models.LlmCallRow.created_at)).where(
            models.LlmCallRow.app_id == DEMO_AGENT_APP))  # fmt: skip
    newest = newest if newest.tzinfo else newest.replace(tzinfo=UTC)
    assert later - timedelta(hours=2) <= newest <= later
    client = TestClient(create_app(factory, now=lambda: later, door=_door_cfg()))
    d = client.get(
        f"/api/console/apps/{DEMO_AGENT_APP}/llm", headers={"Authorization": f"Bearer {DEMO_TOKEN}"}
    ).json()
    assert d["summary"]["today"]["calls"] > 0 and d["diagnosis"]["judged"] is True


def test_console_demo_agent_app_has_a_finished_eval(tmp_path):
    """콘솔 시험 화면 데모: 가상 질문 모음과 끝난 시험(대상 둘, 세 번씩), 켜기를 기다리는 판 2,
    주입 시험 한 번 (1단계 (나) Task 7, (다))."""
    from noticedelta.door.apps import load, pending
    from noticedelta.web.demo import DEMO_AGENT_APP

    factory = fresh_db(tmp_path)
    seed_console_demo(factory, now=T0, root=tmp_path / "snap")
    with factory() as s:
        suite = s.scalars(sa.select(models.EvalSuiteRow).where(models.EvalSuiteRow.app_id == DEMO_AGENT_APP,
                                                                models.EvalSuiteRow.kind == "custom")).one()  # fmt: skip
        run, inj = s.scalars(sa.select(models.EvalRunRow).where(models.EvalRunRow.app_id == DEMO_AGENT_APP)
                             .order_by(models.EvalRunRow.created_at))  # fmt: skip
        cells = s.scalar(sa.select(sa.func.count()).select_from(models.EvalResultRow)
                         .where(models.EvalResultRow.run_id == run.id))  # fmt: skip
        cases = s.scalar(sa.select(sa.func.count()).select_from(models.EvalCaseRow)
                         .where(models.EvalCaseRow.suite_id == suite.id, models.EvalCaseRow.split == "dev"))  # fmt: skip
        versions = (load(s, DEMO_AGENT_APP).version, pending(s, DEMO_AGENT_APP).version)
    assert suite.name.startswith("(가상)") and run.status == "done"
    assert cells == cases * 2 * 3
    a, b = run.summary["targets"]
    assert a["rate"] > b["rate"]  # 유료 모델이 무료 모델보다 잘 통과한다(데모의 줄거리)
    # 판 2는 모델 설정이 바뀌어 켜기 전 시험을 기다리고, 시험은 기준 80%에 못 미쳤다
    assert versions == (1, 2) and run.summary["gate"]["passed"] is False
    follow = inj.summary["injection"]
    assert sum(x["followed"] for x in follow[0].values()) < sum(
        x["followed"] for x in follow[1].values()
    )
