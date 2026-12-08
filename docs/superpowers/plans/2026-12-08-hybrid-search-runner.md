# 하이브리드 검색과 러너 로컬 화면 Implementation Plan (계획 1: 설계 6장의 1~3)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 러너가 노트북 안에서 키워드+임베딩(RRF)으로 바꿔 말한 질문도 찾고, `runner serve` 로컬 화면에서 검색과 "바뀐 곳 보기"를 보여 준다. 그 전에 가상 사내 문서로 모델을 재서 숫자를 남긴다.

**Architecture:** 공통 층에 `embedding` 패키지(모델 등록부, 직접 돌리는 fastembed 모델, 가짜 API 모델, 민감 규칙)를 둔다. 러너는 조각 벡터를 자기 SQLite에 float32 묶음으로 두고 지금 판 조각을 전부 훑어 견준 뒤, FTS5 결과와 RRF로 섞는다. 로컬 화면은 표준 라이브러리 HTTP 서버로 127.0.0.1에만 붙는다.

**Tech Stack:** Python 3.12, SQLite FTS5, fastembed(ONNX, 선택 의존성 `embed`), `http.server`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-talk-demo-design.md` (3.3, 3.4, 6장의 1~3)

## Global Constraints

- 답과 화면 글은 한국어. 가상 자료만 쓴다: 실제 회사·사람 이름, 다른 회사 글 금지. 가상 회사 이름은 "가람테크(가상)".
- API 모델은 **가짜(mock)**: 같은 글에 늘 같은 벡터, 바깥을 부르지 않는다. 유료 API를 진짜로 켜지 않는다(PICKLE_ALLOW_PAID 금지).
- 민감 등급 앱과 러너는 API 모델을 고를 수 없다(글이 밖으로 나가기 때문). 러너는 늘 민감으로 본다.
- 러너의 문서·벡터·본문은 러너 밖으로 나가지 않는다. `report()`에 벡터나 모델 출력을 싣지 않는다.
- CI는 모델을 내려받지 않는다: 테스트는 가짜 임베더만 쓴다. fastembed는 선택 의존성 `embed`.
- 새 모듈은 `tests/test_layers.py`의 표에 층을 적는다(`embedding`은 공통).
- 테스트 명령: `uv run --extra web --extra mcp python -m pytest -q -p no:cacheprovider -W ignore`, 린트: `uv run ruff check .` 와 `uv run ruff format --check .`
- Windows 하위 프로세스 테스트는 `encoding="utf-8"`.
- 로컬 화면은 127.0.0.1에만 붙고, Host 머리글이 `127.0.0.1:<port>`·`localhost:<port>`가 아니면 거절한다(DNS 다시 묶기 막기).

## Review Focus

1. 벡터를 만든 뒤 문서가 새 판이 되면 옛 판 벡터가 검색에 섞인다 → 지금 판 조각만 견준다(Task 3 `test_hybrid_ignores_old_version_vectors`).
2. 모델을 바꿔 다시 켜면 차원이 다른 벡터가 섞인다 → 벡터는 모델 id로 갈라 두고 그 모델 것만 쓴다(Task 3 `test_vectors_keyed_by_model`).
3. 벡터가 하나도 없는 DB에서 `--model`로 검색 → 키워드만으로 답하고 "임베딩이 아직 없습니다"를 알린다(Task 3 `test_hybrid_without_vectors_falls_back`).
4. 로컬 화면에 문서 본문 속 `<script>`가 그대로 나온다 → 모든 글을 이스케이프한다(Task 4 `test_serve_escapes_text`).
5. 다른 기계나 다른 Host 이름으로 로컬 화면에 붙는다 → 0.0.0.0에 붙지 않고 Host가 다르면 400(Task 4 `test_serve_rejects_foreign_host`).

---

## File Structure

- Create `src/noticedelta/embedding/__init__.py` — `Embedder` 규약, `ModelSpec`, `MODELS` 등록부, `get()`, `NotAllowed`.
- Create `src/noticedelta/embedding/mock.py` — 가짜 API 임베더(해시로 정한 벡터).
- Create `src/noticedelta/embedding/local.py` — fastembed 임베더(늦게 가져오기, 사용자 모델 등록).
- Create `src/noticedelta/runner/vectors.py` — 벡터 저장·빠진 조각 임베딩·코사인 훑기.
- Modify `src/noticedelta/runner/search.py` — `hybrid()`와 RRF.
- Modify `src/noticedelta/runner/store.py` — `seg_vec` 표, `segments_at()`, `versions_of()`.
- Create `src/noticedelta/runner/diff.py` — 두 판의 조각 비교(계보로 짝).
- Create `src/noticedelta/runner/serve.py` — 로컬 화면.
- Modify `src/noticedelta/runner/cli.py` — `embed`, `serve`, `search --model`, `watch --model`.
- Create `demo-data/company-docs/` (가상 문서 24건), `demo-data/company-docs-v2/` (개정 계약서 1건), `demo-data/company-docs-queries.json` (질문 30개).
- Create `scripts/embed_eval.py` — 재기.
- Modify `pyproject.toml`, `tests/test_layers.py`, `docs/research/findings.md`, `docs/runner.md`가 있으면 그곳(없으면 `docs/platform-services.md`의 러너 절).

---

### Task 1: 임베딩 등록부와 가짜 API 모델

**Files:**
- Create: `src/noticedelta/embedding/__init__.py`, `src/noticedelta/embedding/mock.py`, `src/noticedelta/embedding/local.py`
- Modify: `tests/test_layers.py` (공통에 `"embedding",  # 임베딩 모델 등록부: 직접 돌리는 모델과 가짜 API 모델`), `pyproject.toml` (`embed = ["fastembed>=0.9"]`)
- Test: `tests/test_embedding.py`

**Interfaces:**
- Produces:
  - `class Embedder(Protocol)`: `model: str`, `dim: int`, `embed(texts: Sequence[str], *, kind: Literal["query", "passage"]) -> list[list[float]]` — 돌려주는 벡터는 길이 1로 맞춰져 있다.
  - `@dataclass(frozen=True) class ModelSpec`: `id: str`, `provider: str` (`"local" | "gemini" | "openai" | "voyage" | "pickle"`), `dim: int`, `label: str`, `query_prefix: str = ""`, `passage_prefix: str = ""`, `hf_source: str | None = None`, `pooling: str = "mean"`, `model_file: str = "onnx/model.onnx"`; 속성 `external: bool` (provider != "local").
  - `MODELS: dict[str, ModelSpec]` — 아래 값 그대로.
  - `class NotAllowed(ValueError)`
  - `get(model_id: str, *, sensitive: bool) -> Embedder` — 모르는 id는 `KeyError`, `sensitive`이고 `external`이면 `NotAllowed("민감 자료에는 바깥 API 모델을 쓸 수 없습니다: …")`. local은 `local.FastEmbedder(spec)`, 나머지는 `mock.MockEmbedder(spec)`.
  - `mock.MockEmbedder(spec)`, `local.FastEmbedder(spec)`.

`MODELS` 값:

| id | provider | dim | label | prefix / 기타 |
|---|---|---|---|---|
| `intfloat/multilingual-e5-small` | local | 384 | e5-small(직접) | `query: ` / `passage: `, hf `intfloat/multilingual-e5-small`, mean |
| `intfloat/multilingual-e5-base` | local | 768 | e5-base(직접) | 같은 prefix, hf `intfloat/multilingual-e5-base`, mean |
| `BAAI/bge-m3` | local | 1024 | bge-m3(직접) | prefix 없음, hf `BAAI/bge-m3`, cls |
| `gemini/gemini-embedding-001` | gemini | 3072 | Gemini(가짜) | |
| `openai/text-embedding-3-small` | openai | 1536 | GPT small(가짜) | |
| `openai/text-embedding-3-large` | openai | 3072 | GPT large(가짜) | |
| `voyage/voyage-3.5` | voyage | 1024 | Voyage, Claude 권장(가짜) | |
| `pickle/openai/text-embedding-3-small` | pickle | 1536 | 피클 경유 GPT small(가짜) | |
| `pickle/google/gemini-embedding-001` | pickle | 3072 | 피클 경유 Gemini(가짜) | |

- [ ] **Step 1: Write the failing tests** in `tests/test_embedding.py`

```python
from noticedelta import embedding


def test_registry_has_local_and_mock_api_models():
    providers = {m.provider for m in embedding.MODELS.values()}
    assert providers == {"local", "gemini", "openai", "voyage", "pickle"}
    assert embedding.MODELS["BAAI/bge-m3"].dim == 1024


def test_sensitive_refuses_external_models():
    with pytest.raises(embedding.NotAllowed):
        embedding.get("openai/text-embedding-3-small", sensitive=True)


def test_sensitive_allows_local_without_loading_model():
    e = embedding.get("intfloat/multilingual-e5-small", sensitive=True)
    assert e.dim == 384  # 만들기만 해서는 모델을 내려받지 않는다(첫 embed 때 읽는다)


def test_mock_is_deterministic_unit_and_sized():
    e = embedding.get("gemini/gemini-embedding-001", sensitive=False)
    a, b = e.embed(["계약 해지"], kind="query"), e.embed(["계약 해지"], kind="query")
    assert a == b and len(a[0]) == 3072
    assert abs(sum(x * x for x in a[0]) - 1) < 1e-6
    assert e.embed(["다른 글"], kind="query") != a


def test_unknown_model():
    with pytest.raises(KeyError):
        embedding.get("nope", sensitive=False)
```

- [ ] **Step 2: Run** `uv run python -m pytest tests/test_embedding.py -q` — Expected: FAIL (`ModuleNotFoundError: noticedelta.embedding`).

- [ ] **Step 3: Implement** the three files. `MockEmbedder`: sha256(model id + kind + text)를 카운터 모드로 늘려 [-1,1] 실수 dim개를 만들고 길이 1로 나눈다. `FastEmbedder`: 첫 `embed` 때 `fastembed`를 가져오고(없으면 `RuntimeError("fastembed가 없습니다: uv sync --extra embed")`), 내장 목록에 id가 없으면 `TextEmbedding.add_custom_model(model=spec.id, pooling=…, normalization=True, sources=ModelSource(hf=spec.hf_source), dim=spec.dim, model_file=spec.model_file)`로 등록한 뒤 쓴다. prefix를 붙여 넣고 결과를 `list[float]`로 바꾼다.

- [ ] **Step 4: Run** the tests and `tests/test_layers.py` — Expected: PASS.

- [ ] **Step 5: Commit** `feat: 임베딩 모델 등록부 — 직접 돌리는 모델과 가짜 API 모델(Gemini·GPT·Voyage·피클), 민감 자료엔 API 금지`

---

### Task 2: 가상 사내 문서와 재기

**Files:**
- Create: `demo-data/company-docs/` — 가람테크(가상)의 md 24건: 계약서 8(`contracts/`), 회의록 8(`meetings/`), 인사 규정 8(`hr/`). 문서마다 `## 제n조 …` 또는 `## 안건 …` 머리 4~8개. 사람 이름은 흔하지 않은 가상 이름, 회사는 "A사·B사(가상)" 꼴.
- Create: `demo-data/company-docs-v2/contracts/a-supply-contract.md` — `contracts/a-supply-contract.md`의 개정판: "계약 종료 사유" 조항 1곳, 대금 지급 조항 1곳, 새 조항 1곳이 바뀐다(데모에서 "3조각 바뀜").
- Create: `demo-data/company-docs-queries.json` — `[{"q": "...", "doc": "contracts/a-supply-contract.md", "heading": "제12조 계약 종료 사유"}, ...]` 30개. 모두 문서 낱말을 그대로 쓰지 않은 바꿔 말한 질문(예: "A사 계약 해지 조건"→"계약 종료 사유"). 그중 5개는 정확한 낱말(조항 번호, 규정 이름)을 쓴다.
- Create: `scripts/embed_eval.py`
- Modify: `docs/research/findings.md` (F20), `.gitignore`(재기 임시 DB가 `data/` 밖이면)
- Test: `tests/test_embed_eval.py`

**Interfaces:**
- Consumes: Task 1 `embedding.get`, 지금 `runner.watch.scan`, `runner.search.search`; Task 3의 `hybrid`가 아직 없으므로 이 스크립트는 Task 3 뒤에 결과를 낸다. 이 Task는 **스크립트 틀과 자료**까지, 실제 재기는 Task 3 Step 6에서 한다.
- Produces: `scripts/embed_eval.py`의 `evaluate(folder: Path, queries: list[dict], *, mode: str, model: str | None, db: Path) -> dict` (`{"mode","model","recall_at_5","ms_per_query","index_seconds","n"}`), `main(argv)`는 결과를 마크다운 표로 찍는다. 맞음 판정: 상위 5개 안에 `doc`가 같고 locator의 머리 경로에 `heading`이 든 조각이 있으면 1.

- [ ] **Step 1: Write the failing test** `test_evaluate_keyword_on_tiny_corpus`: tmp에 md 2건과 질문 2개(하나는 낱말 그대로, 하나는 바꿔 말함)를 만들고 `evaluate(..., mode="keyword", model=None)`가 `n == 2`, `recall_at_5 == 0.5`를 낸다. 그리고 `test_queries_file_is_well_formed`: 질문 30개, 모든 `doc` 파일이 있고 `heading`이 그 파일에 든다.
- [ ] **Step 2: Run** — Expected: FAIL (스크립트·자료 없음).
- [ ] **Step 3: Write** 자료 24건, 개정판 1건, 질문 30개, `evaluate`(mode `keyword`만; `hybrid`는 Task 3에서 붙인다).
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: 가상 사내 문서(가람테크)와 임베딩 재기 스크립트`

---

### Task 3: 러너 벡터와 하이브리드 검색

**Files:**
- Modify: `src/noticedelta/runner/store.py` — SCHEMA에 `create table if not exists seg_vec (id integer not null, model text not null, v blob not null, primary key (id, model));` (id = segments.id)
- Create: `src/noticedelta/runner/vectors.py`
- Modify: `src/noticedelta/runner/search.py`, `src/noticedelta/runner/cli.py`, `scripts/embed_eval.py`
- Test: `tests/test_runner_hybrid.py`

**Interfaces:**
- Consumes: Task 1 `Embedder`, `embedding.get(id, sensitive=True)`.
- Produces:
  - `vectors.embed_pending(store: RunnerStore, embedder: Embedder, *, batch: int = 32) -> int` — 지금 판 조각 중 그 모델 벡터가 없는 것을 `kind="passage"`로 임베딩해 넣고 넣은 수를 돌려준다. 벡터는 `array("f").tobytes()`.
  - `vectors.nearest(store, embedder, query: str, *, limit: int) -> list[tuple[int, float]]` — (segments.id, 코사인) 큰 순. 지금 판(`docs.gone_at is null`, `d.version = s.version`)만.
  - `vectors.count(store, model: str) -> int`
  - `search.keyword_ids(store, query, *, limit) -> list[int]` — 낱말(3글자 이상)마다 FTS 구로 OR, bm25 순. 3글자 미만 낱말만 있으면 LIKE.
  - `search.hybrid(store, query, *, embedder: Embedder, limit: int = 10, k: int = 60, pool: int = 50) -> HybridResult` — `HybridResult(hits: list[Hit], used_vectors: bool)`. 점수 = Σ 1/(k + 순위), 키워드 `pool`개와 벡터 `pool`개. 벡터가 0개면 `used_vectors=False`로 키워드만.
  - 기존 `search.search()`는 그대로 둔다.
  - CLI: `runner embed --db D --model M`(넣은 수를 찍는다), `runner search Q --model M`, `runner watch F --model M`(훑기마다 `embed_pending`). API 모델이면 `NotAllowed` 글을 찍고 2를 돌려준다.

- [ ] **Step 1: Write the failing tests** with a `FakeEmbedder` in the test file (dim 3, 낱말→축 사전: "해지"·"종료"→x축, "급여"·"임금"→y축, 나머지→z축):
  - `test_hybrid_finds_paraphrase`: "제12조 계약 종료 사유" 조각과 "급여 지급일" 조각을 넣고 `embed_pending` 뒤 `hybrid(store, "해지 조건", embedder=fake)`의 첫 조각이 종료 사유 조각, `used_vectors is True`. 같은 질문의 `search()`는 빈 목록(바꿔 말해서 키워드가 못 찾는다).
  - `test_hybrid_keeps_exact_keyword`: "제7조" 질문에 제7조 조각이 1위.
  - `test_hybrid_ignores_old_version_vectors`: 판 1 임베딩 → 같은 문서 판 2를 넣고 `embed_pending` 전 `nearest` 결과에 판 1 조각 id가 없다.
  - `test_vectors_keyed_by_model`: 두 모델(dim 3, dim 5)로 각각 `embed_pending`하면 `count`가 모델마다 따로이고 `nearest`가 섞지 않는다.
  - `test_hybrid_without_vectors_falls_back`: `embed_pending` 없이 `hybrid` → `used_vectors is False`, 키워드 결과는 나온다.
  - `test_embed_pending_is_incremental`: 두 번째 호출은 0.
  - `test_cli_refuses_api_model`: `main(["embed", "--db", db, "--model", "openai/text-embedding-3-small"], out=lines.append) == 2`, 글에 "바깥 API" 포함.
  - `test_report_has_no_vectors`: 임베딩 뒤 `json.dumps(store.report(runner_version="t"))`에 "seg_vec"·모델 id가 없다.
- [ ] **Step 2: Run** `uv run python -m pytest tests/test_runner_hybrid.py -q` — Expected: FAIL (`vectors` 없음).
- [ ] **Step 3: Implement** store 표, `vectors.py`, `keyword_ids`·`hybrid`, CLI. 코사인은 길이 1 벡터의 내적(순수 파이썬; 러너 자료는 수천 조각 이하). `_unindex`는 벡터를 지우지 않는다(지금 판 조인으로 거른다).
- [ ] **Step 4: Run** the new tests and `tests/test_runner.py tests/test_runner_api.py` — Expected: PASS.
- [ ] **Step 5: Add** `mode="hybrid"` to `scripts/embed_eval.py` (`model` 필수) and test `test_evaluate_hybrid_with_fake`(Task 2 테스트 자료 + 가짜 임베더 주입 인자 `embedder: Embedder | None = None`) → PASS.
- [ ] **Step 6: 재기 (내려받기, 로컬만)**: `uv sync --extra embed` 뒤 `uv run python scripts/embed_eval.py demo-data/company-docs demo-data/company-docs-queries.json --modes keyword,hybrid --models intfloat/multilingual-e5-small,BAAI/bge-m3`. Expected: 세 줄(키워드 / e5-small / bge-m3)의 recall@5·ms/질문·색인 초. 사용자 모델 등록이 실패하면 그 모델 대신 fastembed 내장 `intfloat/multilingual-e5-large`와 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`로 재고 Ruling으로 남긴다. 결과를 `docs/research/findings.md`에 F20으로 적는다(질문 수, 자료 수, 기계, 표, 한 줄 결론). 결과가 설계의 배치(서버 e5-small, 러너 bge-m3)와 어긋나면 그 사실을 F20에 적고 사용자에게 알린다.
- [ ] **Step 7: Commit** `feat: 러너 하이브리드 검색 — 조각 벡터(모델별), RRF로 키워드와 섞기, embed 명령` 그리고 `docs: F20 소형 임베딩 재기`

---

### Task 4: 러너 로컬 화면 (`runner serve`)

**Files:**
- Modify: `src/noticedelta/runner/store.py` — `segments_at(key: str, version: int) -> list[Segment]`, `versions_of(key: str) -> list[int]`
- Create: `src/noticedelta/runner/diff.py`, `src/noticedelta/runner/serve.py`
- Modify: `src/noticedelta/runner/cli.py` (`serve` 하위 명령), 러너 문서
- Test: `tests/test_runner_serve.py`

**Interfaces:**
- Consumes: Task 3 `hybrid`, `embedding.get(..., sensitive=True)`, 기존 `store.changes()`.
- Produces:
  - `diff.compare(old: list[Segment], new: list[Segment]) -> list[SegDiff]` — `SegDiff(status: Literal["added","removed","modified"], before: str | None, after: str | None, locator: dict)`. 계보 id로 짝을 짓고, 계보가 없으면 `text_hash`로. 같은 것은 빼고 새 판 순서로.
  - `serve.handle(store, method: str, path: str, query: dict[str, str], host: str, *, port: int, embedder: Embedder | None) -> tuple[int, str]` — (상태, HTML). 길: `GET /`(검색 상자, `q`가 있으면 결과: 문서·판·위치·조각, 벡터를 썼는지 한 줄), `GET /changes`(최근 판 목록: 문서·판·더함/뺌/고침 수·때), `GET /changes/<문서 키를 url 인코딩>/<판>`(그 판과 앞 판의 `compare` 결과, 고침은 전·후 나란히). 그 밖은 404, GET 아닌 것은 405, Host가 다르면 400.
  - `serve.run(store, *, port: int = 8765, embedder: Embedder | None) -> None` — `ThreadingHTTPServer(("127.0.0.1", port), …)`.
  - CLI: `runner serve --db D [--port 8765] [--model M]` — 시작할 때 `http://127.0.0.1:<port>` 한 줄을 찍는다.
- 화면: 한 장 HTML, 인라인 CSS. [[design-taste-calm-console]]를 따른다(휑하지 않게: 위쪽 띠에 "이 화면과 문서는 이 노트북 밖으로 나가지 않습니다"와 문서·조각·벡터 수, 결과는 폭을 채운 표). 마루 콘솔과 같은 색 토큰을 쓰면 좋지만 새 의존성은 없다.

- [ ] **Step 1: Write the failing tests**:
  - `test_compare_pairs_by_lineage`: 판 1 [A, B, C], 판 2 [A, B′(같은 계보, 글 바뀜), D] → `[modified B→B′, removed C, added D]`(순서는 새 판 기준, 빠진 것은 끝).
  - `test_serve_search_shows_hits`: 조각을 넣은 store, 가짜 임베더로 `handle(..., "GET", "/", {"q": "해지 조건"}, "127.0.0.1:8765", port=8765, embedder=fake)` → 200, 종료 사유 조각 글이 HTML에 있다.
  - `test_serve_changes_detail`: 판 2를 넣고 `/changes/<key>/2` → 200, 전·후 글 둘 다 있다.
  - `test_serve_escapes_text`: 조각 글 `<script>alert(1)</script>` → HTML에 `&lt;script&gt;`, `<script>alert` 없음.
  - `test_serve_rejects_foreign_host`: host `"evil.test:8765"` → 400. `localhost:8765` → 200.
  - `test_serve_unknown_and_method`: `/nope` 404, `POST /` 405, 없는 문서 판 404.
  - `test_run_binds_loopback_only`: `run`을 스레드로 띄우고(포트 0을 허용하도록 `run`이 실제 포트를 돌려주는 `server` 객체를 만드는 `make_server(store, port, embedder) -> ThreadingHTTPServer`를 함께 낸다) `server.server_address[0] == "127.0.0.1"`, `urllib`로 `/` GET 200.
- [ ] **Step 2: Run** `uv run python -m pytest tests/test_runner_serve.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement** `segments_at`, `versions_of`, `diff.py`, `serve.py`(`make_server` 포함), CLI `serve`. 모든 글은 `html.escape`.
- [ ] **Step 4: Run** the new tests, then the full suite and ruff — Expected: PASS, lint clean.
- [ ] **Step 5: 손으로 확인**: `runner scan demo-data/company-docs --db <scratch>/r.db`, `runner embed --model BAAI/bge-m3`(Task 3에서 정한 모델), `runner serve`를 띄워 내장 브라우저로 "A사 계약 해지 조건"을 찾고, `company-docs-v2`의 개정판을 복사해 다시 scan한 뒤 `/changes`에서 3조각 바뀜을 본다. 캡처를 사용자에게 보낸다.
- [ ] **Step 6: Commit** `feat: 러너 로컬 화면 — 127.0.0.1에서 검색과 바뀐 곳 보기`, 러너 문서에 `embed`·`serve` 사용법.
