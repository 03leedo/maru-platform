#!/usr/bin/env bash
# 서버 자동 배포. root로 돈다(noticedelta-deploy.service). GitHub Actions가 main의 테스트를 통과한 뒤
# 서명한 배포 신호(POST /api/deploy-hook)를 보내면 웹이 신호 파일에 그 커밋 id를 적고, systemd path 유닛이
# 그것을 보고 이 스크립트를 부른다(docs/deploy.md "자동 배포"). 손으로 부르면(신호 없음) origin/main을 깐다.
#
# 하는 일:
# - 신호의 커밋(시험을 통과한 그 커밋)을 깐다. origin/main에 없는 커밋이면 거절하고, 이미 깐 것보다 옛 커밋이면 그냥 둔다.
# - 수집 타이머를 멈추고 도는 수집이 끝나기를 기다린 뒤 깐다. 끝나면 타이머를 다시 켠다.
# - 서버 사본에 커밋하지 않은 수정이 있거나 원격과 갈라졌으면 덮어쓰지 않고 멈춘다.
# - 의존성 설치, 바뀐 것에 따라 파서 이미지·systemd 유닛 다시 깔기, 웹 재시작, /api/site 확인.
#   어디서든 실패하면 마지막으로 잘 깐 커밋(STATE_FILE)으로 되돌린다. DB 마이그레이션은 되돌리지 않는다.
# - 배포하는 동안 새 신호가 오면 끝난 뒤 한 번 더 돈다.
# - 잘 깔고 나면 이 스크립트를 root 자리(SELF_INSTALL)에 깔고, systemd는 그것을 부른다
#   (noticedelta 계정이 고칠 수 있는 트리의 파일을 root가 바로 실행하지 않게).
#
# 본문을 함수에 넣어 bash가 끝까지 읽은 뒤 돈다. 배포 중에 이 파일이 새 판으로 바뀌어도 섞이지 않는다.
# 함수 안의 명령은 `|| return 1`로 실패를 직접 본다(if·|| 안에서 부른 함수에는 set -e가 듣지 않는다).
set -euo pipefail

APP=${APP:-/opt/noticedelta}
BRANCH=${DEPLOY_BRANCH:-main}
RUNAS=${RUNAS-noticedelta}  # 테스트는 빈 값으로 지금 계정 그대로 돈다
HEALTH_URL=${HEALTH_URL:-http://127.0.0.1:8000/api/site}
HEALTH_TRIES=${HEALTH_TRIES:-15}
HEALTH_WAIT=${HEALTH_WAIT:-2}
COLLECT_WAIT_MAX=${COLLECT_WAIT_MAX:-10800}  # 초. 수집이 끝나기를 이만큼 기다린다
LOCK_FILE=${LOCK_FILE:-/run/noticedelta-deploy.lock}
UV_BIN=${UV_BIN:-/usr/local/bin/uv}
SIGNAL_FILE=${SIGNAL_FILE:-$APP/data/deploy-request}
STATE_FILE=${STATE_FILE:-/var/lib/noticedelta-deploy/deployed}
SYSTEMD_DIR=${SYSTEMD_DIR:-/etc/systemd/system}
SELF_INSTALL=${SELF_INSTALL:-/usr/local/sbin/noticedelta-autodeploy}
MAX_ROUNDS=5

as_app() {
  if [ -n "$RUNAS" ]; then runuser -u "$RUNAS" -- "$@"; else "$@"; fi
}

log() { echo "[deploy] $*"; }

signal_sha() {
  local s=""
  [ -f "$SIGNAL_FILE" ] && read -r s _ <"$SIGNAL_FILE" || true
  [[ $s =~ ^[0-9a-f]{40}$ ]] && echo "$s" || true
}

deployed_sha() {
  local s=""
  [ -f "$STATE_FILE" ] && read -r s <"$STATE_FILE" || true
  [[ $s =~ ^[0-9a-f]{40}$ ]] && echo "$s" || as_app git rev-parse HEAD
}

install_units() {
  local f
  shopt -s nullglob
  for f in deploy/systemd/*.service deploy/systemd/*.timer deploy/systemd/*.path; do
    cp "$f" "$SYSTEMD_DIR/" || return 1
  done
  shopt -u nullglob
  systemctl daemon-reload || return 1
}

install_rev() {
  local rev=$1 files=$2
  as_app git reset -q --hard "$rev" || return 1  # 앞으로 감기와 되돌리기 둘 다(수정·갈라짐은 앞에서 막았다)
  as_app "$UV_BIN" sync -q --no-dev --extra postgres --extra web --extra mcp --extra embed || return 1
  if grep -q '^infra/parser/' <<<"$files"; then
    log "파서 이미지를 다시 만든다"
    docker build -q -t noticedelta-parser infra/parser || return 1
  fi
  if grep -q '^deploy/systemd/' <<<"$files"; then
    log "systemd 유닛을 다시 깐다"
    install_units || return 1
  fi
  systemctl restart noticedelta-web || return 1
}

healthy() {
  local i
  for ((i = 0; i < HEALTH_TRIES; i++)); do
    if curl -fsS -o /dev/null --max-time 5 "$HEALTH_URL"; then return 0; fi
    sleep "$HEALTH_WAIT"
  done
  return 1
}

rollback() {
  local good=$1 bad=$2 files=$3 f
  log "${good:0:7}로 되돌린다"
  # 실패한 판이 새로 더한 유닛은 지운다(되돌린 판에는 없는 유닛)
  for f in $(as_app git diff --name-only --diff-filter=A "$good" "$bad" -- deploy/systemd); do
    rm -f "$SYSTEMD_DIR/$(basename "$f")"
  done
  if install_rev "$good" "$files" && healthy; then
    log "되돌림 끝 (${good:0:7}). 새 판을 고쳐서 다시 머지한다"
  else
    log "되돌린 판도 깔리지 않거나 답하지 않는다. 손으로 봐야 한다 (journalctl -u noticedelta-web)"
  fi
}

deploy_once() {
  as_app git fetch -q origin "$BRANCH" || return 1
  local main head good want changed
  main=$(as_app git rev-parse "origin/$BRANCH") || return 1
  head=$(as_app git rev-parse HEAD) || return 1
  good=$(deployed_sha) || return 1
  want=$(signal_sha)
  want=${want:-$main}

  if ! as_app git merge-base --is-ancestor "$want" "$main" 2>/dev/null; then
    log "신호의 커밋 ${want:0:7}가 origin/$BRANCH에 없다. 깔지 않는다"; return 1
  fi
  if [ "$head" = "$good" ] && as_app git merge-base --is-ancestor "$want" "$good"; then
    log "새 커밋 없음 (${good:0:7})"; return 0
  fi
  if [ -n "$(as_app git status --porcelain --untracked-files=no)" ]; then
    log "서버 사본에 커밋하지 않은 수정이 있다. 덮어쓰지 않고 멈춘다 (git status)"; return 1
  fi
  if ! as_app git merge-base --is-ancestor "$head" "$want"; then
    log "서버 사본이 origin/$BRANCH와 갈라졌다. 덮어쓰지 않고 멈춘다 (${head:0:7} / ${want:0:7})"; return 1
  fi

  changed=$(as_app git diff --name-only "$good" "$want") || return 1
  log "${good:0:7} → ${want:0:7} 배포"
  if ! install_rev "$want" "$changed"; then
    log "설치가 실패했다"; rollback "$good" "$want" "$changed"; return 1
  fi
  if ! healthy; then
    log "웹이 답하지 않는다"; rollback "$good" "$want" "$changed"; return 1
  fi
  mkdir -p "$(dirname "$STATE_FILE")" && echo "$want" >"$STATE_FILE"
  mkdir -p "$(dirname "$SELF_INSTALL")" && install -m 755 deploy/autodeploy.sh "$SELF_INSTALL" ||
    log "스크립트를 $SELF_INSTALL에 깔지 못했다. 다음 배포는 지난 판 스크립트로 돈다"
  log "배포 끝 (${want:0:7})"
}

main() {
  exec 9>"$LOCK_FILE"
  if command -v flock >/dev/null && ! flock -n 9; then
    # 도는 배포가 끝날 때 신호 파일을 다시 보므로 이 신호는 잃지 않는다
    log "다른 배포가 도는 중이다. 그 배포가 끝나고 이 신호를 이어서 깐다"; return 0
  fi

  # 기다린 뒤 까는 사이에 타이머가 수집을 새로 띄우지 않게 타이머를 멈춘다
  if systemctl is-active --quiet noticedelta-collect.timer; then
    systemctl stop noticedelta-collect.timer
    trap 'systemctl start noticedelta-collect.timer' EXIT
  fi
  local waited=0
  while systemctl is-active --quiet noticedelta-collect.service; do
    if ((waited >= COLLECT_WAIT_MAX)); then
      log "수집이 ${waited}초 넘게 돌아 이번 배포를 그만둔다. 다음 신호에 한다"; return 1
    fi
    sleep 30; waited=$((waited + 30))
  done

  cd "$APP"
  local round before
  for ((round = 0; round < MAX_ROUNDS; round++)); do
    before=$(cat "$SIGNAL_FILE" 2>/dev/null || true)
    deploy_once || return 1
    [ "$(cat "$SIGNAL_FILE" 2>/dev/null || true)" = "$before" ] && return 0
    log "배포하는 동안 새 신호가 왔다. 한 번 더 돈다"
  done
}

main "$@"
