.DEFAULT_GOAL := help
.PHONY: help install format lint typecheck test check up down eval status

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-10s %s\n", $$1, $$2}'

install: ## Create .venv exactly from uv.lock and install git hooks
	uv sync --locked
	uv run pre-commit install

format: ## Auto-fix formatting and lint
	uv run ruff format .
	uv run ruff check --fix .

lint: ## Check formatting and lint without changing files
	uv run ruff format --check .
	uv run ruff check .

typecheck: ## Static type check
	uv run mypy

test: ## Unit tests
	uv run pytest

check: lint typecheck test ## Everything CI will run

up: ## Free RAM, start OrbStack and the OTel Demo, wait until healthy
	scripts/demo.sh up

down: ## Stop the demo and quit OrbStack to free memory
	scripts/demo.sh down

status: ## What's running, top memory users, free RAM
	scripts/demo.sh status

eval: ## Run the eval harness (arrives in Phase 5)
	@echo "Eval harness arrives in Phase 5"
