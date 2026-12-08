"""서버 자동 배포(deploy/autodeploy.sh). 진짜 git 저장소 둘(원격, 서버 사본)과 가짜 systemctl·uv·docker·curl로 돌린다."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "autodeploy.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash가 없다")

STUB = """#!/usr/bin/env bash
echo "{name} $*" >> "$CALLS"
{body}
"""


def git(cwd: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True, encoding="utf-8"
    )
    return out.stdout.strip()


def commit(repo: Path, path: str, text: str) -> str:
    f = repo / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", text)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def env(tmp_path: Path):
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    first = commit(origin, "app.py", "v1")
    app = tmp_path / "app"
    subprocess.run(["git", "clone", "-q", str(origin), str(app)], check=True)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    stubs = {
        # 수집이 도는 중인지 묻는 is-active만 상태로 답한다
        "systemctl": 'if [ "$1" = is-active ]; then [ "${FAKE_COLLECT:-}" = running ]; exit; fi',
        "uv": "",
        "docker": "",
        "curl": '[ "$(git -C "$APP" log -1 --format=%s)" != broken ]',
    }
    for name, body in stubs.items():
        p = bin_ / name
        p.write_text(STUB.format(name=name, body=body), encoding="utf-8", newline="\n")
        p.chmod(0o755)
    calls = tmp_path / "calls.log"
    calls.write_text("", encoding="utf-8")
    e = dict(os.environ)
    e.update(
        APP=str(app),
        RUNAS="",
        UV_BIN="uv",
        CALLS=str(calls),
        HEALTH_TRIES="2",
        HEALTH_WAIT="0",
        LOCK_FILE=str(tmp_path / "deploy.lock"),
        PATH=f"{bin_}{os.pathsep}{e['PATH']}",
    )
    return {"origin": origin, "app": app, "env": e, "calls": calls, "first": first}


def run(env: dict) -> subprocess.CompletedProcess:
    script = SCRIPT.as_posix()
    return subprocess.run(
        [BASH, script], env=env["env"], capture_output=True, text=True, encoding="utf-8"
    )


def calls(env: dict) -> list[str]:
    return env["calls"].read_text(encoding="utf-8").splitlines()


def head(env: dict) -> str:
    return git(env["app"], "rev-parse", "HEAD")


def test_nothing_new_does_nothing(env):
    r = run(env)
    assert r.returncode == 0, r.stderr
    assert not any(c.startswith("systemctl restart") for c in calls(env))
    assert head(env) == env["first"]


def test_new_commit_is_installed_and_web_restarted(env):
    new = commit(env["origin"], "app.py", "v2")
    r = run(env)
    assert r.returncode == 0, r.stdout + r.stderr + "|".join(calls(env))
    assert head(env) == new
    cs = calls(env)
    assert any(c.startswith("uv sync") and "--extra mcp" in c for c in cs)
    assert "systemctl restart noticedelta-web" in cs
    assert not any(c.startswith("docker build") for c in cs)  # 파서는 안 바뀌었다


def test_unhealthy_deploy_rolls_back(env):
    commit(env["origin"], "app.py", "broken")
    r = run(env)
    assert r.returncode != 0
    assert head(env) == env["first"]
    assert calls(env).count("systemctl restart noticedelta-web") == 2  # 새 판, 되돌린 판


def test_waits_for_collect_then_gives_up_without_deploying(env):
    # 수집 중에는 기다린다. 기다릴 시간이 다 가면 배포하지 않고 실패로 끝낸다(신호는 다음에 다시)
    commit(env["origin"], "app.py", "v2")
    env["env"].update(FAKE_COLLECT="running", COLLECT_WAIT_MAX="0")
    r = run(env)
    assert r.returncode != 0
    assert head(env) == env["first"]
    assert "수집" in r.stdout


def test_parser_change_rebuilds_parser_image(env):
    commit(env["origin"], "infra/parser/Dockerfile", "FROM x")
    r = run(env)
    assert r.returncode == 0, r.stdout + r.stderr + "|".join(calls(env))
    assert any(c.startswith("docker build") and "noticedelta-parser" in c for c in calls(env))


def test_systemd_change_reinstalls_units(env):
    commit(env["origin"], "deploy/systemd/noticedelta-web.service", "[Unit]")
    r = run(env)
    assert r.returncode == 0, r.stdout + r.stderr + "|".join(calls(env))
    assert "systemctl daemon-reload" in calls(env)


def test_refuses_history_rewrite(env):
    # 서버 사본에만 있는 커밋: 원격과 갈라졌으면 덮어쓰지 않고 멈춘다
    commit(env["app"], "local.txt", "local")
    commit(env["origin"], "app.py", "v2")
    local = head(env)
    r = run(env)
    assert r.returncode != 0
    assert head(env) == local
