#!/usr/bin/env bash
# 서버 자동 배포. root로 돈다(noticedelta-deploy.service). GitHub Actions가 main에 머지되면
# 배포 신호 파일을 건드리고, systemd path 유닛이 그것을 보고 이 스크립트를 부른다.
#
# 하는 일: origin/main을 앞으로 감기만(fast-forward) 한다 → 의존성 설치 → 바뀐 것에 따라
# 파서 이미지·systemd 유닛을 다시 깐다 → 웹을 다시 띄운다 → /api/site가 답하지 않으면 이전 커밋으로 되돌린다.
# 되돌릴 때 DB 마이그레이션은 되돌리지 않는다(새 판이 올린 스키마를 옛 코드가 못 읽으면 손으로 고친다).
set -euo pipefail

APP=${APP:-/opt/noticedelta}
BRANCH=${DEPLOY_BRANCH:-main}
RUNAS=${RUNAS-noticedelta}  # 테스트는 빈 값으로 지금 계정 그대로 돈다
HEALTH_URL=${HEALTH_URL:-http://127.0.0.1:8000/api/site}
HEALTH_TRIES=${HEALTH_TRIES:-15}
HEALTH_WAIT=${HEALTH_WAIT:-2}
LOCK_FILE=${LOCK_FILE:-/run/noticedelta-deploy.lock}
UV_BIN=${UV_BIN:-/usr/local/bin/uv}

as_app() {
  if [ -n "$RUNAS" ]; then runuser -u "$RUNAS" -- "$@"; else "$@"; fi
}

log() { echo "[deploy] $*"; }

exec 9>"$LOCK_FILE"
if command -v flock >/dev/null && ! flock -n 9; then
  log "다른 배포가 도는 중이라 건너뛴다"; exit 0
fi

# 수집이 도는 중에 파일을 바꾸면 워커가 섞인 코드를 읽는다. 다음 신호(또는 수집 뒤 다시 신호)에 한다.
if systemctl is-active --quiet noticedelta-collect.service; then
  log "수집이 도는 중이라 다음에 한다"; exit 0
fi

cd "$APP"
as_app git fetch -q origin "$BRANCH"
old=$(as_app git rev-parse HEAD)
new=$(as_app git rev-parse "origin/$BRANCH")
if [ "$old" = "$new" ]; then
  log "새 커밋 없음 (${old:0:7})"; exit 0
fi
if ! as_app git merge-base --is-ancestor "$old" "$new"; then
  log "서버 사본이 origin/$BRANCH와 갈라졌다. 덮어쓰지 않고 멈춘다 (${old:0:7} / ${new:0:7})"; exit 1
fi

changed=$(as_app git diff --name-only "$old" "$new")

install() {
  local rev=$1 files=$2
  as_app git reset -q --hard "$rev"  # 앞으로 감기와 되돌리기 둘 다(갈라짐은 위에서 막았다)
  as_app "$UV_BIN" sync -q --no-dev --extra postgres --extra web --extra mcp
  if grep -q '^infra/parser/' <<<"$files"; then
    log "파서 이미지를 다시 만든다"
    docker build -q -t noticedelta-parser infra/parser
  fi
  if grep -q '^deploy/systemd/' <<<"$files"; then
    log "systemd 유닛을 다시 깐다"
    cp deploy/systemd/*.service deploy/systemd/*.timer deploy/systemd/*.path /etc/systemd/system/ 2>/dev/null || true
    systemctl daemon-reload
  fi
  systemctl restart noticedelta-web
}

healthy() {
  local i
  for ((i = 0; i < HEALTH_TRIES; i++)); do
    if curl -fsS -o /dev/null --max-time 5 "$HEALTH_URL"; then return 0; fi
    sleep "$HEALTH_WAIT"
  done
  return 1
}

log "${old:0:7} → ${new:0:7} 배포"
install "$new" "$changed"
if healthy; then
  log "배포 끝 (${new:0:7})"; exit 0
fi

log "웹이 답하지 않아 ${old:0:7}로 되돌린다"
install "$old" "$changed"
if healthy; then
  log "되돌림 끝 (${old:0:7}). 새 판을 고쳐서 다시 머지한다"
else
  log "되돌린 판도 답하지 않는다. 손으로 봐야 한다 (journalctl -u noticedelta-web)"
fi
exit 1
