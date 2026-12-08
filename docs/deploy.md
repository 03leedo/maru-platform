# 서버 배포 (작업 목록 19번)

VM 한 대에 올린다. 부산대 피클 VM을 기준으로 쓰지만 Ubuntu VM이면 어디든 같다.

k3s(쿠버네티스)·Terraform으로 올리는 구성은 [deploy-k3s.md](deploy-k3s.md)에 있다. 12월 베타는 이 문서의 VM 구성으로 띄운다.

```
            인터넷
              │ 80/443
        ┌─────▼─────┐
        │   Caddy   │  컨테이너. 도메인이 있으면 HTTPS 인증서 자동
        └─────┬─────┘
              │ 127.0.0.1:8000
   ┌──────────▼──────────┐       ┌──────────────────────┐
   │ 웹 (systemd)        │──────▶│ PostgreSQL 컨테이너  │ 127.0.0.1:5432만
   └─────────────────────┘       └──────────▲───────────┘
   ┌─────────────────────┐                  │
   │ 수집+워커 (6시간마다)│──────────────────┘
   └──────────┬──────────┘
              │ docker run (네트워크 없음·읽기 전용·자원 제한)
        ┌─────▼─────┐
        │ 격리 파서 │
        └───────────┘
```

## 피클 VM 신청 사양

| 항목 | 권장 | 이유 |
|---|---|---|
| OS | Ubuntu 22.04 또는 24.04 | setup.sh가 이것을 기준으로 한다 |
| CPU / 메모리 | 1 vCPU / 2GB (피클 "메모리 최적화") | PG + 웹 + 워커 + 파서 컨테이너. 2GB면 아래 "메모리 2GB VM"을 따른다. 여유가 있으면 2 vCPU / 4GB. k3s 구성(deploy-k3s.md)은 2 vCPU / 4GB 이상이 필요하다 |
| 디스크 | 32GB | 지금 원문 1.8GB, DB 약 1GB. 백업·도커 이미지를 넣어도 발표 데모까지 넉넉하다. 원문이 늘면 S3 호환 저장소로 옮긴다 |
| 권한 | sudo | Docker 설치와 systemd 등록 |
| 네트워크 | 밖으로 나가는 HTTPS(공공데이터포털·기업마당), 들어오는 80/443 | 수집과 웹 화면. 들어오는 80/443이 막히면 아래 "Cloudflare Tunnel"을 쓴다 |

신청 뒤에 확인할 것:
1. **공인 IP나 학교 밖에서 접속이 되는지.** 학내망에서만 열리면 베타 사용자가 못 들어온다. 안 되면 Cloudflare Tunnel 같은 방법을 쓴다.
2. **Docker를 써도 되는지.** 격리 파서가 컨테이너라 꼭 필요하다.
3. 도메인이 있으면 DNS A 레코드를 VM IP로 맞춘다. 없으면 우선 `http://IP`로 연다.

### 메모리 2GB VM

파서 컨테이너는 파일마다 메모리 1GB까지 쓴다. 2GB VM에서는 PG·웹·워커와 겹치면 메모리가 모자라므로 두 가지를 한다.

1. 스왑 2GB를 켠다(root로 한 번):

   ```bash
   fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
   echo '/swapfile none swap sw 0 0' >> /etc/fstab
   ```

2. `.env`에 `NOTICEDELTA_PARSER_MEMORY=512m`을 넣고 워커를 다시 띄운다. 큰 HWP가 512MB를 넘으면 그 파일만 파싱 실패로 남고 나머지는 돈다.

임베딩(앱 정의의 `search.embedding`, 2026-12-08): `uv sync`에 `--extra embed`가 들어간다. 검색에 임베딩을 켠 앱이 있을 때만 모델을 읽는다. 처음 한 번 모델을 받는다(`multilingual-e5-small` 약 0.5 GB, `~/.cache`가 아니라 fastembed 캐시). 웹(질문 임베딩)과 수집 뒤 `scripts/embed_apps.py`(조각 임베딩)가 각자 모델을 읽으므로 둘이 겹치면 1 GB 가까이 쓴다. 2 GB VM에서는 켠 뒤 `free -m`과 `journalctl -u noticedelta-web`으로 메모리를 확인한다. 임베딩을 켠 앱이 없으면 아무것도 읽지 않는다.

### Cloudflare Tunnel (들어오는 80/443이 막힐 때)

Caddy의 자동 HTTPS는 밖에서 80/443으로 들어와야 인증서를 받는다. 막혀 있으면 Caddy를 쓰지 않고, Tunnel(`cloudflared`)이 `http://127.0.0.1:8000`(웹)을 바로 가리키게 한다. HTTPS는 Cloudflare가 맡는다. 이때는 `.env`의 `SITE_ADDRESS`를 비우고, 도메인을 Cloudflare DNS에 둬야 한다.

## 처음 띄우기

```bash
sudo git clone https://github.com/03leedo/maru-platform /opt/noticedelta
cd /opt/noticedelta
sudo bash deploy/setup.sh
sudo -u noticedelta cp .env.example .env    # 그리고 아래 값을 채운다
```

`.env`에 넣을 값 (값은 채팅이나 저장소에 올리지 않는다):
- `KSTARTUP_SERVICE_KEY`, `BIZINFO_SERVICE_KEY`
- `POSTGRES_PASSWORD`: 새로 만든 긴 무작위 값
- `DATABASE_URL=postgresql+psycopg://noticedelta:<POSTGRES_PASSWORD>@127.0.0.1:5432/noticedelta`
- `SITE_ADDRESS`: 도메인(예: `notice.example.com`). 없으면 비워 둔다
- `NOTICEDELTA_METRICS_TOKEN`: `/metrics`를 볼 때 쓰는 무작위 값
- `NOTICEDELTA_CONTACT`: 개인정보 처리 안내(`/privacy`)에 보일 문의처. 비우면 "베타 안내를 받은 연락처로" 문구가 나온다

```bash
sudo docker compose -f deploy/compose.yml --env-file .env up -d
sudo systemctl enable --now noticedelta-web noticedelta-collect.timer noticedelta-backup.timer
```

## 원격 MCP 켜기 (선택)

에이전트가 배포한 마루에 붙게 하려면 아래 값을 넣고 웹을 다시 띄운다. `/mcp`도 웹이 받으므로 Caddy와 Ingress 설정은 그대로다.
- VM(systemd): `.env`에 넣고 `sudo systemctl restart noticedelta-web`.
- k3s: `.env`를 읽지 않는다. `NOTICEDELTA_MCP_HTTP`는 `deploy/k3s/kustomization.yaml`의 configMapGenerator(noticedelta-config)에, `NOTICEDELTA_MCP_ALLOW`는 Secret에 넣고 웹 Deployment를 다시 띄운다([deploy-k3s.md](deploy-k3s.md)).

- `NOTICEDELTA_MCP_HTTP=1`
- `NOTICEDELTA_MCP_ALLOW=<사람 id>,...`: 앱이 아직 없는데 붙어야 하는 사람(처음 앱을 만드는 사람). 앱 소유자·관리자는 적지 않아도 붙는다.

사람 id는 그 사람의 링크 토큰으로 찾는다(서버에서, 토큰은 채팅에 올리지 않는다).

```bash
sudo -u noticedelta .venv/bin/python -c "from noticedelta.config import load_env, open_db; from noticedelta import people; load_env(); _, f = open_db(); print(people.resolve(f(), input('토큰: ')))"
```

붙는 방법과 자격은 [mcp.md](mcp.md)의 "원격으로 붙기"에 있다.

## 프론트(Vercel) 떼어 두기 (선택)

소개 홈과 대시보드는 `web/`(Next.js 정적 내보내기)에 있다. 백엔드는 VM에 그대로 두고 화면만 Vercel에 올린다.

1. Vercel 계정을 만들고 이 저장소를 연결한다(계정과 연결은 사람이 한다). Root Directory는 `web`.
2. Vercel 환경 변수 `NEXT_PUBLIC_API_URL=https://<백엔드 도메인>`을 넣고 배포한다.
3. 백엔드 `.env`에 아래를 넣고 웹을 다시 띄운다.
   - `NOTICEDELTA_FRONT_URL=https://<프론트 주소>`: `/`가 프론트로 가고, 콘솔 앱 상세와 `save_app`이 대시보드 주소를 준다.
   - `NOTICEDELTA_FRONT_ORIGINS=https://<프론트 주소>`: 대시보드 API(`/api/`)의 CORS를 이 출처에만 연다(쉼표로 여러 개).

4. 이어졌는지 본다. 하나라도 실패하면 무엇이 틀렸는지 줄마다 나온다.

```bash
uv run python scripts/smoke.py --api https://<백엔드 도메인> --front https://<프론트 주소>
```

   - `api_needs_token`: 토큰 없이 대시보드 API를 부르면 401
   - `backend_up`: 백엔드가 뜸(`/privacy` 200). 닿지 않으면 까닭(DNS, 연결 거부, 인증서)이 함께 나온다
   - `home_redirects`: 백엔드 `/`가 프론트로 감
   - `api_cors`: 프론트 출처에 CORS 허용
   - `api_cors_only_front`: 다른 출처에는 허용하지 않음
   - `front_home`, `front_dashboard`, `front_demo`: 프론트 화면과 데모 자료
   - k3s(Traefik) 뒤라면 [deploy-k3s.md](deploy-k3s.md)의 "사용자 주소"를 따른다. VM(Caddy·Tunnel이 같은 기계)은 uvicorn 기본값(`127.0.0.1,::1`)으로 된다.

백엔드 주소가 아직 없으면 프론트의 대시보드는 데모 자료(`web/public/demo/dashboard.json`)를 보인다. 데모 자료는 배포 전에 `uv run python scripts/export_dashboard_demo.py`로 새로 만든다(날짜가 지나면 마감이 비어 보인다).

## 집 PC의 데이터 옮기기

원문 기록(`data/snapshots`)만 옮기고, DB는 서버에서 새로 만든다. 같은 원문을 다시 처리하면 같은 결과가 나온다.

```bash
# 집 PC에서 (Git Bash). 수집이 돌고 있지 않을 때. 약 2GB
tar czf - -C data snapshots | ssh <user>@<VM> "tar xzf - -C /tmp"
# VM에서
sudo mkdir -p /opt/noticedelta/data && sudo mv /tmp/snapshots /opt/noticedelta/data/
sudo chown -R noticedelta: /opt/noticedelta/data
sudo -u noticedelta .venv/bin/python scripts/worker.py --backfill
```

서버 수집이 돌기 시작하면 집 PC의 예약 작업 "NoticeDelta Snapshot"은 끈다. 같은 키로 두 곳에서 받으면 호출 한도를 나눠 쓰게 된다.

## 운영

| 할 일 | 명령 |
|---|---|
| 상태 | `systemctl status noticedelta-web`, `systemctl list-timers 'noticedelta*'` |
| 로그 | `journalctl -u noticedelta-collect -n 100` |
| 작업 큐 | `sudo -u noticedelta .venv/bin/python scripts/worker.py --status` |
| 지표 | `curl -H "Authorization: Bearer $TOKEN" https://<도메인>/metrics` |
| 업데이트 | 자동(아래 "자동 배포"). 손으로는 `sudo /usr/local/sbin/noticedelta-autodeploy` |
| 규칙을 바꾼 뒤 다시 계산 | 정규화·묶기 규칙이 바뀌면 원문에서 DB를 다시 만든다. SQLite는 `scripts/rebuild.py`, PostgreSQL은 DB를 새로 만들고 `scripts/worker.py`. 라벨이 있으면 끊기므로 먼저 확인한다 |
| 복원 | `docker exec -i noticedelta-postgres-1 pg_restore -U noticedelta -d noticedelta --clean < db-YYYYMMDD.dump` |

DB 마이그레이션은 스크립트가 시작할 때 저절로 올라간다(`noticedelta.config.open_db`). systemd는 `uv run` 대신 `.venv/bin/python`을 바로 부른다. `uv run`은 실행할 때마다 잠금 파일과 환경을 다시 확인해서, 서비스가 uv와 네트워크 상태에 기대게 되기 때문이다.

## 자동 배포

main에 머지하고 CI가 통과하면 서버가 스스로 새 판을 깐다. 서버를 주기적으로 묻지 않고, SSH 키나 sudo 비밀번호를 GitHub에 두지 않는다.

```
main에 머지 → CI(test, web) 통과 → deploy 잡이 서명한 POST /api/deploy-hook
  → 웹(noticedelta 계정)이 서명·시각을 보고 data/deploy-request에 커밋 id를 적는다
  → noticedelta-deploy.path(root)가 파일이 바뀐 것을 보고 deploy/autodeploy.sh를 부른다
```

`autodeploy.sh`가 하는 일:
- 신호의 커밋, 곧 CI를 통과한 그 커밋을 깐다. origin/main에 없는 커밋이면 거절하고, 이미 깐 것보다 옛 커밋이면 그냥 둔다. 손으로 부르면(신호 없음) origin/main을 깐다.
- 수집 타이머를 멈추고, 도는 수집이 끝나기를 기다린다(최대 3시간). 끝나면 타이머를 다시 켠다.
- 서버 사본에 커밋하지 않은 수정이 있거나 원격과 갈라졌으면 멈춘다.
- 의존성을 깔고, `infra/parser/`가 바뀌었으면 파서 이미지를, `deploy/systemd/`가 바뀌었으면 유닛을 다시 깐다.
- 웹을 다시 띄우고 `/api/site`를 본다. 설치나 확인이 실패하면 마지막으로 잘 깐 커밋(`/var/lib/noticedelta-deploy/deployed`)으로 되돌린다. DB 마이그레이션은 되돌리지 않는다.
- 배포하는 동안 새 신호가 오면 끝난 뒤 한 번 더 돈다.
- systemd는 root 소유 자리의 `/usr/local/sbin/noticedelta-autodeploy`를 부른다. 잘 깐 뒤 그 판의 스크립트를 그 자리에 다시 깐다.

비밀값은 서명 열쇠 하나뿐이다. 새어도 할 수 있는 일은 origin/main에 이미 있는 커밋을 다시 배포하는 것이다. 신호는 5분이 지나면 받지 않는다.

켜기(한 번):
1. 긴 무작위 값을 만든다. 서버 `.env`의 `NOTICEDELTA_DEPLOY_SECRET`과 GitHub 비밀값 `DEPLOY_HOOK_SECRET`에 같은 값을 넣는다.
2. GitHub 변수 `DEPLOY_HOOK_URL`에 `https://<백엔드 주소>/api/deploy-hook`을 넣는다.
3. 서버에서:

```bash
sudo cp deploy/systemd/noticedelta-deploy.* /etc/systemd/system/ && sudo systemctl daemon-reload
sudo install -m 755 deploy/autodeploy.sh /usr/local/sbin/noticedelta-autodeploy
sudo systemctl enable --now noticedelta-deploy.path
sudo systemctl restart noticedelta-web
```

기록은 `journalctl -u noticedelta-deploy -n 50`으로 본다.

## 보안에서 정한 것

- **웹·워커를 컨테이너가 아니라 호스트에서 돌린다.** 워커는 첨부마다 격리 파서 컨테이너를 띄워야 한다. 워커를 컨테이너에 넣으면 docker 소켓을 넘겨야 하는데, 그건 호스트 root를 넘기는 것과 같다. 그래서 전용 계정 `noticedelta`를 docker 그룹에 넣고 호스트에서 돌린다. 이것도 root에 가까운 권한이라, 이 VM에는 다른 서비스를 같이 올리지 않는다.
- 파서는 지금처럼 네트워크 없음·읽기 전용·메모리 제한·비루트로 돈다. 첨부에 악성 파일이 있어도 파서 컨테이너 밖으로 못 나온다.
- 밖에 여는 포트는 Caddy의 80/443과 SSH뿐이다. PG는 127.0.0.1에만 붙고, 라벨 화면(8001)은 서버에 띄우지 않는다.
- 원문은 서버 디스크에만 있고 웹에는 원문을 길게 싣지 않는다(이용 조건).
- 백업은 매일 04:30 DB 덤프, 14일 보관(`/var/backups/noticedelta`). 원문은 크고 다시 받을 수 없는 과거 판이 있으니 가끔 같은 tar 방법으로 집 PC에 받아 둔다.
