.DEFAULT_GOAL := help

.PHONY: help install format lint typecheck test check migrate

help:
	@echo "install    Install all dependency groups"
	@echo "format     Format source and tests"
	@echo "lint       Run Ruff checks"
	@echo "typecheck  Run strict MyPy"
	@echo "test       Run unit tests with coverage"
	@echo "check      Run all local quality gates"
	@echo "migrate    Apply database migrations"

install:
	uv sync --all-groups

format:
	uv run ruff format .
	uv run ruff check --fix .

lint:
	uv run ruff format --check .
	uv run ruff check .

typecheck:
	uv run mypy src

test:
	uv run pytest --cov --cov-report=term-missing

check: lint typecheck test

migrate:
	uv run alembic upgrade head
