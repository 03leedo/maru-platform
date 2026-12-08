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

# 서버 사본의 마지막 커밋 메시지로 가짜 명령의 성패를 정한다
MSG = 'msg=$(git -C "$APP" log -1 --format=%s)'
STUBS = {
    # is-active: 수집 서비스(FAKE_COLLECT)와 수집 타이머(FAKE_TIMER)의 상태만 답한다
    "systemctl": """if [ "$1" = is-active ]; then
  case "$*" in
    *collect.service*) [ "${FAKE_COLLECT:-}" = running ]; exit ;;
    *collect.timer*) [ "${FAKE_TIMER:-}" = active ]; exit ;;
  esac
  exit 1
fi""",
    # nodeps 커밋에서는 설치가 실패한다. NEXT_SIGNAL이 있으면 배포 도중에 새 신호가 온 것처럼 적는다
    "uv": MSG
    + """
if [ -n "${NEXT_SIGNAL:-}" ] && [ "$msg" = v2 ]; then echo "$NEXT_SIGNAL 0" > "$SIGNAL_FILE"; fi
[ "$msg" != nodeps ]""",
    "docker": "",
    "curl": MSG + '\n[ "$msg" != broken ]',
}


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
    commit(origin, "deploy/autodeploy.sh", "#!/usr/bin/env bash")
    first = commit(origin, "app.py", "v1")
    app = tmp_path / "app"
    subprocess.run(["git", "clone", "-q", str(origin), str(app)], check=True)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name, body in STUBS.items():
        p = bin_ / name
        p.write_text(STUB.format(name=name, body=body), encoding="utf-8", newline="\n")
        p.chmod(0o755)
    calls = tmp_path / "calls.log"
    calls.write_text("", encoding="utf-8")
    units = tmp_path / "units"
    units.mkdir()
    e = dict(os.environ)
    e.update(
        APP=str(app),
        RUNAS="",
        UV_BIN="uv",
        CALLS=str(calls),
        HEALTH_TRIES="2",
        HEALTH_WAIT="0",
        LOCK_FILE=str(tmp_path / "deploy.lock"),
        SIGNAL_FILE=str(tmp_path / "deploy-request"),
        STATE_FILE=str(tmp_path / "state" / "deployed"),
        SYSTEMD_DIR=str(units),
        SELF_INSTALL=str(tmp_path / "sbin" / "noticedelta-autodeploy"),
        PATH=f"{bin_}{os.pathsep}{e['PATH']}",
    )
    return {"origin": origin, "app": app, "env": e, "calls": calls, "first": first,
            "units": units, "tmp": tmp_path}  # fmt: skip


def signal(env: dict, sha: str) -> None:
    Path(env["env"]["SIGNAL_FILE"]).write_text(f"{sha} 0\n", encoding="utf-8")


def run(env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([BASH, SCRIPT.as_posix()], env=env["env"], capture_output=True,
                          text=True, encoding="utf-8")  # fmt: skip


def calls(env: dict) -> list[str]:
    return env["calls"].read_text(encoding="utf-8").splitlines()


def head(env: dict) -> str:
    return git(env["app"], "rev-parse", "HEAD")


def out(r: subprocess.CompletedProcess, env: dict) -> str:
    return r.stdout + r.stderr + "|".join(calls(env))


def test_nothing_new_does_nothing(env):
    r = run(env)
    assert r.returncode == 0, out(r, env)
    assert not any(c.startswith("systemctl restart") for c in calls(env))
    assert head(env) == env["first"]


def test_new_commit_is_installed_and_web_restarted(env):
    new = commit(env["origin"], "app.py", "v2")
    signal(env, new)
    r = run(env)
    assert r.returncode == 0, out(r, env)
    assert head(env) == new
    cs = calls(env)
    assert any(c.startswith("uv sync") and "--extra mcp" in c for c in cs)
    assert "systemctl restart noticedelta-web" in cs
    assert not any(c.startswith("docker build") for c in cs)  # 파서는 안 바뀌었다
    assert Path(env["env"]["STATE_FILE"]).read_text(encoding="utf-8").strip() == new
    assert Path(env["env"]["SELF_INSTALL"]).exists()  # root 자리에 스크립트를 깐다


def test_deploys_the_signed_commit_not_whatever_main_is_now(env):
    # A의 CI가 통과해 A를 알렸는데 그사이 B가 머지됐다. B는 아직 시험 중이다
    a = commit(env["origin"], "app.py", "v2")
    commit(env["origin"], "app.py", "v3")
    signal(env, a)
    r = run(env)
    assert r.returncode == 0, out(r, env)
    assert head(env) == a


def test_signal_for_a_commit_not_on_main_is_refused(env):
    git(env["origin"], "checkout", "-q", "-b", "side")
    side = commit(env["origin"], "app.py", "side")
    git(env["origin"], "checkout", "-q", "main")
    signal(env, side)
    r = run(env)
    assert r.returncode != 0
    assert head(env) == env["first"]


def test_older_signal_does_not_roll_back(env):
    a = commit(env["origin"], "app.py", "v2")
    b = commit(env["origin"], "app.py", "v3")
    signal(env, b)
    assert run(env).returncode == 0
    signal(env, a)  # 늦게 도착한 옛 신호
    r = run(env)
    assert r.returncode == 0, out(r, env)
    assert head(env) == b


def test_unhealthy_deploy_rolls_back(env):
    signal(env, commit(env["origin"], "app.py", "broken"))
    r = run(env)
    assert r.returncode != 0
    assert head(env) == env["first"]
    assert calls(env).count("systemctl restart noticedelta-web") == 2  # 새 판, 되돌린 판
    assert "손으로" not in r.stdout  # 되돌린 판은 건강하다


def test_failed_install_rolls_back_and_is_retried_next_time(env):
    bad = commit(env["origin"], "app.py", "nodeps")
    signal(env, bad)
    r = run(env)
    assert r.returncode != 0
    assert head(env) == env["first"]  # 새 코드와 옛 의존성이 섞인 채 남지 않는다
    r2 = run(env)  # 같은 신호로 다시 부르면 다시 시도한다(새 커밋 없음으로 끝나지 않는다)
    assert "새 커밋 없음" not in r2.stdout


def test_signal_that_arrives_during_a_deploy_is_not_lost(env):
    a = commit(env["origin"], "app.py", "v2")
    b = commit(env["origin"], "app.py", "v3")
    env["env"]["NEXT_SIGNAL"] = b  # a를 까는 도중에 b의 신호가 온다
    signal(env, a)
    r = run(env)
    assert r.returncode == 0, out(r, env)
    assert head(env) == b


def test_waits_for_collect_then_gives_up_without_deploying(env):
    # 수집 중에는 기다린다. 기다릴 시간이 다 가면 배포하지 않고 실패로 끝낸다(신호는 다음에 다시)
    signal(env, commit(env["origin"], "app.py", "v2"))
    env["env"].update(FAKE_COLLECT="running", COLLECT_WAIT_MAX="0")
    r = run(env)
    assert r.returncode != 0
    assert head(env) == env["first"]
    assert "수집" in r.stdout


def test_collect_timer_is_paused_during_deploy(env):
    # 기다린 뒤 배포하는 사이에 타이머가 수집을 새로 띄우지 않게 멈췄다가 다시 켠다
    signal(env, commit(env["origin"], "app.py", "v2"))
    env["env"]["FAKE_TIMER"] = "active"
    r = run(env)
    assert r.returncode == 0, out(r, env)
    cs = calls(env)
    stop, start = (cs.index("systemctl stop noticedelta-collect.timer"),
                   cs.index("systemctl start noticedelta-collect.timer"))  # fmt: skip
    assert stop < cs.index("systemctl restart noticedelta-web") < start


def test_refuses_to_overwrite_uncommitted_server_edits(env):
    signal(env, commit(env["origin"], "app.py", "v2"))
    (env["app"] / "app.py").write_text("손으로 고친 급한 수정", encoding="utf-8")
    r = run(env)
    assert r.returncode != 0
    assert head(env) == env["first"]
    assert (env["app"] / "app.py").read_text(encoding="utf-8") == "손으로 고친 급한 수정"


def test_parser_change_rebuilds_parser_image(env):
    signal(env, commit(env["origin"], "infra/parser/Dockerfile", "FROM x"))
    r = run(env)
    assert r.returncode == 0, out(r, env)
    assert any(c.startswith("docker build") and "noticedelta-parser" in c for c in calls(env))


def test_systemd_change_reinstalls_units(env):
    signal(env, commit(env["origin"], "deploy/systemd/noticedelta-web.service", "[Unit]"))
    r = run(env)
    assert r.returncode == 0, out(r, env)
    assert "systemctl daemon-reload" in calls(env)
    assert (env["units"] / "noticedelta-web.service").exists()


def test_rollback_removes_units_the_bad_revision_added(env):
    commit(env["origin"], "deploy/systemd/noticedelta-new.service", "[Unit]")
    signal(env, commit(env["origin"], "app.py", "broken"))
    r = run(env)
    assert r.returncode != 0
    assert not (env["units"] / "noticedelta-new.service").exists()


def test_refuses_history_rewrite(env):
    # 서버 사본에만 있는 커밋: 원격과 갈라졌으면 덮어쓰지 않고 멈춘다
    commit(env["app"], "local.txt", "local")
    signal(env, commit(env["origin"], "app.py", "v2"))
    local = head(env)
    r = run(env)
    assert r.returncode != 0
    assert head(env) == local


def test_manual_run_without_a_signal_deploys_main(env):
    new = commit(env["origin"], "app.py", "v2")
    r = run(env)
    assert r.returncode == 0, out(r, env)
    assert head(env) == new
