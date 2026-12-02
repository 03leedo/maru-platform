.PHONY: test lint demo web eval up down

test:
	uv run pytest

lint:
	uv run ruff check .

demo:
	uv run python -m noticedelta.demo

# 데모 웹(가상 자료, data/demo.db): 소개 홈, 콘솔(/p/demo-console/console), 앱의 앞문(/a/watch-board)
web:
	uv run --extra web --extra mcp python scripts/web.py --demo

up:
	docker compose up -d

down:
	docker compose down

eval:
	uv run python scripts/eval.py
