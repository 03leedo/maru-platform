# NoticeDelta 앱 이미지 (k3s의 web·collector·worker·migrate가 같이 쓴다, docs/deploy-k3s.md).
# 저장소 폴더에서:  docker build -f deploy/app.Dockerfile -t noticedelta-app .
# 파서는 따로(infra/parser). 이 이미지에는 docker도 파서도 없다.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv
RUN pip install --no-cache-dir uv==0.5.11
WORKDIR /app
# 의존성 층을 먼저(코드만 바뀌면 다시 받지 않는다)
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project --extra postgres --extra web --extra mcp
COPY src ./src
COPY scripts ./scripts
RUN uv sync --frozen --no-dev --extra postgres --extra web --extra mcp \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
 && mkdir -p /app/data && chown app /app/data
ENV PATH=/app/.venv/bin:$PATH
USER 10001
