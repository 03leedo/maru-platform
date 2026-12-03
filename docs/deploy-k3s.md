# k3s·Terraform 배포 (ARCHITECTURE 10장 6단계 준비)

지금 배포(docs/deploy.md)는 VM 한 대에 Docker Compose(PostgreSQL, Caddy)와 systemd(웹, 6시간마다 수집+워커)를 올린다. 이 문서는 같은 서비스를 **k3s**(가벼운 쿠버네티스) 위로 옮기는 구성과, VM과 그 위 부품을 **Terraform**으로 만드는 방법이다.

**권하는 순서**: 12월 비공개 베타는 지금 VM 구성으로 띄운다(검증이 끝났고 부품이 적다). k3s 구성은 이 저장소에 준비해 두고, 실운영(2027년 2~3월) 전에 옮기거나 KEDA 0→N→0을 잴 때 쓴다. 두 구성은 같은 이미지·같은 DB 스키마·같은 원문 폴더 구조를 쓰므로 데이터를 그대로 옮길 수 있다.

## 용어 세 개

| 이름 | 무엇 | 여기서 맡는 일 |
|---|---|---|
| Terraform | 인프라를 코드로 적는 도구. "VM 하나, 방화벽 규칙 넷"처럼 원하는 상태를 적으면 만들고, 고치고, 지운다 | VM·방화벽·공인 IP 만들기(`cluster`), 클러스터 위 공통 부품 KEDA 설치(`platform`) |
| k3s | 바이너리 하나로 도는 쿠버네티스. Ingress(Traefik), 로컬 디스크 볼륨(local-path), NetworkPolicy가 들어 있다 | 웹·워커·파서·DB를 컨테이너로 띄우고, 죽으면 다시 띄우고, 새 판을 차례로 바꿔 끼운다 |
| KEDA | 이벤트를 보고 파드 수를 정하는 자동 조절기 | PostgreSQL 작업 큐 길이를 보고 워커를 0개에서 N개로 띄웠다가 일이 없으면 0개로 |

## 구조

```
               인터넷 80/443
                    │
          ┌─────────▼─────────┐  k3s 노드(VM 한 대)
          │ Traefik (Ingress) │  도메인이 있으면 Let's Encrypt
          └─────────┬─────────┘
                    │
        ┌───────────▼──────────┐        ┌──────────────────────────┐
        │ web (Deployment)     │───────▶│ postgres (StatefulSet)   │◀── KEDA: 큐 길이 조회
        └──────────────────────┘        └───▲──────────────▲───────┘
   ┌──────────────────────────┐             │              │
   │ collector (CronJob 6시간)│─────────────┤              │
   │  수집 → 적재 작업 큐에    │             │              │
   └──────────────────────────┘    ┌────────┴─────────┐    │
                                   │ worker (KEDA      │────┘
     data.go.kr 등 ◀── 수집        │ ScaledJob, 0→N→0) │
                                   └────────┬─────────┘
                                            │ HTTP (클러스터 안에서만)
                                   ┌────────▼─────────┐
                                   │ parser (격리)     │  밖으로 나가는 연결 없음
                                   │ 요청마다 새 프로세스│  읽기 전용·비루트·권한 없음
                                   └──────────────────┘
   앱 data 폴더(/app/data = 원문 snapshots/, 녹화본 cassettes/, outbox/): 노드 디스크(local-path PVC)를
   collector·worker·web·migrate가 함께 쓴다. 금고 열쇠는 Secret을 그 위에 겹쳐 붙인다
   backup (CronJob 매일 04:30): pg_dump 14일 보관
```

## VM 구성과 무엇이 같고 다른가

| 부품 | VM(docs/deploy.md) | k3s(이 문서) |
|---|---|---|
| 웹 | systemd `noticedelta-web` | Deployment `web` + Ingress |
| 수집 | systemd 타이머가 수집 뒤 워커까지 | CronJob `collector`가 수집하고 **적재 작업만 큐에 넣는다**(`worker.py --max-jobs 0`) |
| 워커 | 수집 직후 한 번, 큐가 빌 때까지 | KEDA `ScaledJob`: 큐에 꺼낼 작업이 있으면 워커 Job을 띄우고, 워커는 큐가 비면 끝난다 |
| 격리 파서 | 첨부마다 `docker run`(네트워크 없음) | 파서 **서비스**: 요청마다 새 프로세스, 파드는 NetworkPolicy로 밖과 끊음 |
| DB | Compose의 PostgreSQL(127.0.0.1만) | StatefulSet, NetworkPolicy로 앱 파드와 KEDA만 |
| HTTPS | Caddy | k3s의 Traefik(+ `traefik-acme.yaml`) |
| 백업 | systemd 타이머 | CronJob `backup` |
| 비밀값 | `.env` 파일 | Secret `noticedelta-env`, `noticedelta-vault`(k3s가 디스크에 암호화해 둔다) |
| 스키마 올리기 | 스크립트가 시작할 때 | 같다. 여러 파드가 한꺼번에 올려도 PostgreSQL 잠금으로 하나씩(`db/migrate.py`). Job `migrate`가 새 판마다 먼저 돈다 |

## 정한 것과 이유

**1. 파서를 서비스로 뺐다.** VM에서는 워커가 첨부마다 `docker run`으로 파서 컨테이너를 띄운다. 쿠버네티스에서 워커가 그렇게 하려면 docker(containerd) 소켓을 넘겨야 하는데, 그건 노드 root를 넘기는 것과 같다. 그래서 파서를 따로 띄우고 워커는 HTTP로 파일을 보낸다(`HttpParser`, `infra/parser/server.mjs`).
- 격리는 이렇게 지킨다:
  - 파서 파드는 밖으로 나가는 연결이 하나도 없다(`networkpolicy.yaml`의 `egress: []`). 워커만 들어올 수 있다.
  - 읽기 전용 루트, 비루트, 권한 모두 제거, 서비스 계정 토큰 없음, 메모리 2GB 상한.
  - 파일마다 새 프로세스로 파싱하고 시간 제한(170초)이 지나면 죽인다.
- 잃는 것: 파일마다 새 **컨테이너**이던 것이 파일마다 새 **프로세스**가 된다. 같은 파드 안의 다음 파일과 커널·/tmp를 나눈다. 더 강하게 가두려면 파서 파드에 gVisor(RuntimeClass)를 붙인다(노드에 설치 필요, 아직 하지 않음).
- 확인(2026-11-30, 이 PC): 지금 파서 이미지에 서버를 붙여 띄우고 실제 첨부를 보냈다. HWPX·PDF·HWP 모두 `docker run` 결과와 블록까지 같았고, 컨테이너를 띄우지 않으니 2~3배 빨랐다(0.4~1.1초 대 1.1~2.5초).
- VM 구성은 그대로다. `NOTICEDELTA_PARSER_URL`이 없으면 예전처럼 `docker run`을 쓴다(`parser_from_env`).

**2. 워커는 KEDA ScaledJob으로.** 워커는 원래 "꺼낼 작업이 없으면 끝나는" 프로그램이라, 오래 떠 있는 Deployment보다 Job이 맞다. KEDA가 30초마다 `SELECT count(*) FROM job WHERE status IN ('queued','retry') AND run_after <= now()`를 보고, 50개당 워커 하나(최대 3개)를 띄운다. 워커끼리는 PostgreSQL의 `SKIP LOCKED`로 작업을 나눠 꺼내므로 겹치지 않는다(설계 8장). 할 일이 없으면 워커 파드는 0개다.
- 큐 길이에는 죽은 워커가 남긴 작업(임대가 끝난 running)도 센다. 다시 가져갈 워커가 떠야 해서다. 영향 계산(impact)은 `--extract`일 때만 꺼내므로 세지 않는다(세면 아무 일도 안 하는 워커가 계속 뜬다).
- 최대 워커 수는 파서 서비스가 한꺼번에 받을 수 있는 수(파서 파드 수 × `MAX_RUNNING`)보다 크게 두지 않는다. 넘치면 파서는 10초까지 줄을 세웠다가 503을 주고, 워커는 그 파싱을 **시도 횟수를 쓰지 않고** 2분 뒤로 미룬다(`ParserBusy` → `Deferred`). 바쁜 것은 고장이 아니라서 dead가 되면 안 된다.
- LLM 추출(영향 계산)까지 돌리려면 `worker.yaml`의 명령에 `--extract`를 더하고, 큐 쿼리의 `kind <> 'impact' AND`를 지운다. 하루 한도는 앱 코드가 지킨다(worker가 여럿이어도 한도는 DB에 남긴 사용량으로 센다).

**3. 노드는 하나부터, data 폴더는 VM과 같은 자리에.** 코드가 원문·녹화본·outbox를 `data/` 아래에서 찾으므로(VM과 같다), 볼륨 하나(`appdata`)를 `/app/data`에 붙인다. 노드 디스크(local-path, ReadWriteOnce)라 같은 노드의 파드끼리 함께 쓴다. 노드를 늘리면 원문을 S3 호환 저장소로 옮긴다(아래).

**3.5 마이그레이션은 잠금을 잡고.** web·worker·collector도 시작할 때 스키마를 올린다(VM과 같은 코드). k3s에서는 이들이 한꺼번에 뜨므로 PostgreSQL 세션 잠금(`pg_advisory_lock`)을 잡고 하나씩 올린다. 확인(2026-11-30, 로컬 PostgreSQL 컨테이너, 빈 DB에 프로세스 4개가 동시에): 잠금이 없으면 4개 중 3개가 `UniqueViolation`으로 죽었고, 잠금이 있으면 4개 모두 성공했다.

**4. 비밀값은 Terraform 밖에.** Terraform은 만든 자원을 상태 파일(`terraform.tfstate`)에 기록하는데, Secret을 Terraform으로 만들면 API 키와 DB 비밀번호가 그 파일에 평문으로 남는다. 그래서 Terraform은 VM·방화벽·KEDA만 다루고, 비밀값은 `kubectl create secret`으로 만든다. k3s는 Secret을 디스크에 암호화해 둔다(`secrets-encryption: true`).

**5. Terraform은 두 층.** `cluster`(VM·방화벽·공인 IP, 처음 켤 때 k3s 설치)와 `platform`(네임스페이스, KEDA). 층을 나누면 VM을 다시 만들지 않고 KEDA 판만 올릴 수 있고, 피클처럼 VM을 손으로 받는 곳에서는 `platform`만 쓸 수 있다.
- `cluster`는 OpenStack을 기준으로 적었다. 대학 클라우드가 흔히 OpenStack이라서다. **피클 VM이 API로 만들 수 없는 곳이면** `cluster`는 쓰지 않고 `cloud-init.yaml.tftpl`의 내용(k3s 설치 한 줄)만 VM에서 돌린다.

## 처음 띄우기

```bash
# 1) VM과 k3s (OpenStack이면)
cd deploy/terraform/cluster
cp terraform.tfvars.example terraform.tfvars   # 값 채우기
terraform init && terraform apply
# kubeconfig 받기: VM의 /etc/rancher/k3s/k3s.yaml을 가져와 server 주소를 VM IP로 바꾼다
scp ubuntu@<IP>:/etc/rancher/k3s/k3s.yaml ~/.kube/noticedelta.yaml   # (root 소유라 sudo cat으로)

# 2) KEDA와 네임스페이스
cd ../platform && terraform init && terraform apply

# 3) 이미지: 집 PC에서 만들어 노드에 넣는다(레지스트리 없이)
docker build -f deploy/app.Dockerfile -t noticedelta-app .
docker build -t noticedelta-parser infra/parser
docker save noticedelta-app noticedelta-parser | ssh ubuntu@<IP> sudo k3s ctr images import -

# 4) 비밀값 (아래), 5) 앱
kubectl apply -k deploy/k3s
kubectl -n noticedelta get pods,cronjobs,scaledjobs
```

도메인이 있으면 `traefik-acme.yaml`의 이메일을 바꿔 한 번 적용하고, `kustomization.yaml`의 `patches`(tls-patch.yaml) 줄의 주석을 푼다. 도메인 없이 IP로 열 때는 둘 다 하지 않는다(인증서 주석이 있으면 Traefik이 HTTPS로만 받아 HTTP가 404가 된다).

## 새 판 배포

이미지 태그를 커밋마다 다르게 붙인다. `latest`로만 두면 매니페스트가 바뀌지 않아 새 이미지를 넣어도 파드가 다시 뜨지 않는다.

```bash
TAG=$(git rev-parse --short HEAD)
docker build -f deploy/app.Dockerfile -t noticedelta-app:$TAG . && docker build -t noticedelta-parser:$TAG infra/parser
docker save noticedelta-app:$TAG noticedelta-parser:$TAG | ssh ubuntu@<IP> sudo k3s ctr images import -
# kustomization.yaml의 images.newTag 두 줄을 $TAG로 바꾼다
kubectl -n noticedelta delete job migrate --ignore-not-found
kubectl apply -k deploy/k3s
kubectl -n noticedelta rollout status deploy/web deploy/parser
```

## 비밀값

`.env`에서 그대로 만든다. 저장소에도, Terraform 상태에도 남지 않는다.

```bash
# .env에 다음을 더한다(docs/deploy.md의 값 + 아래 둘)
#   DATABASE_URL=postgresql+psycopg://noticedelta:<POSTGRES_PASSWORD>@postgres:5432/noticedelta
#   KEDA_PG_CONNECTION=postgresql://noticedelta:<POSTGRES_PASSWORD>@postgres.noticedelta:5432/noticedelta?sslmode=disable
kubectl -n noticedelta create secret generic noticedelta-env --from-env-file=.env
kubectl -n noticedelta create secret generic noticedelta-vault --from-file=vault.key=data/vault.key
```

## 원문 옮기기

VM 때와 같다. 원문(`data/snapshots`)만 옮기고 DB는 새로 만든다(같은 원문이면 같은 결과). 원문 PVC에 넣은 뒤 워커를 한 번 돌리면(`kubectl create job --from=cronjob/collector backfill`) 적재부터 다시 한다.

## 노드를 늘릴 때

- 원문: `S3BlobStore`(이미 있음: SeaweedFS·Cloudflare R2)로 옮기고 PVC 대신 S3 주소를 준다. 여러 노드에서 같은 원문을 본다.
- DB: 노드 하나에 두고(StatefulSet), 백업 덤프를 노드 밖(S3)으로도 보낸다.
- 워커·파서: 노드를 늘리면 KEDA 최대 수와 파서 수를 같이 올린다.
- `cluster`에 에이전트 VM을 더하고 `K3S_URL`·`K3S_TOKEN`으로 붙인다.

## 확인한 것, 못 한 것

| 확인 | 결과 |
|---|---|
| 매니페스트 렌더(`kubectl kustomize deploy/k3s`) | 자원 19개(Deployment 2, StatefulSet 1, CronJob 2, ScaledJob 1, Job 1, NetworkPolicy 3 등) 오류 없음 |
| 파서 서비스(실제 첨부 HWPX·PDF·HWP) | `docker run`과 결과 같음, 2~3배 빠름. 연결 실패·바쁨·시간 초과는 시험으로 고정(`tests/test_parsing.py`), 바쁨은 시도 횟수를 쓰지 않고 미룸(`tests/test_pipeline.py`) |
| 마이그레이션 잠금(로컬 PostgreSQL, 프로세스 4개 동시) | 잠금 없음: 3개 실패 → 잠금: 4개 모두 성공 |
| 실제 k3s에 올리기 | **아직.** 이 PC에 k3s(또는 k3d)가 없다 |
| `terraform validate` | **아직.** 이 PC에 Terraform이 없다 |
| 앱 이미지 빌드 | **아직.** 의존성을 내려받아야 한다 |

못 한 셋은 도구를 받아야 한다(Terraform 약 30MB, k3d 약 20MB + k3s 이미지 약 70MB, 앱 이미지의 파이썬 의존성). 받으면 이 PC의 Docker 안에 k3s를 띄워(k3d) 처음 띄우기 순서를 그대로 돌려 본다.

## 다음에 잴 것 (ARCHITECTURE 6단계)

- KEDA 0→N→0: 수집 직후 큐가 차고 워커가 뜨기까지, 큐가 비고 0개로 돌아가기까지의 시간.
- 파서 서비스의 동시 처리 수와 워커 수에 따른 처리량(정정 하나가 알림까지 걸리는 시간).

## 사용자 주소

대시보드 API는 인증에 실패한 요청을 보낸 주소마다 센다(맞는 토큰은 주소 한도에 걸리지 않는다). 그래서 웹이 사용자의 원래 주소를 봐야 한다.
- Traefik 서비스가 `externalTrafficPolicy: Cluster`(k3s 기본)면 원래 주소가 노드 주소로 바뀐다. `traefik-acme.yaml`에 `Local`을 넣어 두었다. 도메인 없이 IP로 열어 그 파일을 쓰지 않을 때도 그 `service` 부분만 담은 HelmChartConfig를 한 번 적용한다.
- 웹은 `FORWARDED_ALLOW_IPS`(configMap, 파드 대역 `10.42.0.0/16`)에서 온 `X-Forwarded-For`만 믿는다. `*`로 두지 않는다. 사용자가 보낸 값을 그대로 믿게 되어 한도를 피할 수 있다.
- Cloudflare Tunnel을 앞에 두면 Traefik이 보는 주소는 cloudflared 하나다. 이때는 Traefik의 `forwardedHeaders.trustedIPs`에 cloudflared 파드 대역을 넣는다.
- 확인: 배포한 뒤 서로 다른 곳에서 틀린 토큰으로 대시보드 API를 불러 보고, 웹 로그(`kubectl logs deploy/web`)의 주소가 다르게 찍히는지 본다.
