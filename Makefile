.PHONY: dev build up down logs test lint format

## ── Local development (no Docker) ──────────────────────────────────────────
dev:
	uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

## ── Docker ──────────────────────────────────────────────────────────────────
build:
	docker compose build --no-cache

up:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f api

restart:
	docker compose restart api

## ── Testing ─────────────────────────────────────────────────────────────────
test:
	pytest tests/ -v --asyncio-mode=auto

test-cov:
	pytest tests/ -v --asyncio-mode=auto --cov=app --cov-report=term-missing

## ── Code quality ────────────────────────────────────────────────────────────
lint:
	ruff check app/ tests/

format:
	ruff format app/ tests/

## ── Env ─────────────────────────────────────────────────────────────────────
env:
	cp .env.example .env
	@echo "✅ .env created. Fill in your API keys."
