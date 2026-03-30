
# ─────────────────────────────────────────────────────────────────────────────
#  Makefile  –  common developer commands
#
#  Prerequisites: Python 3.11+, pip, Docker
#  Copy .env.example → .env and fill in your values before running anything.
# ─────────────────────────────────────────────────────────────────────────────

PY = C:/Users/Administrator/AppData/Local/Python/pythoncore-3.14-64/python.exe
PIP = $(PY) -m pip
PYTEST = $(PY) -m pytest

.PHONY: install install-dev spacy test test-cov lint format run docker-build docker-up docker-down deploy help

# ── Setup ────────────────────────────────────────────────────────────────────

install:            ## Install production dependencies
	$(PIP) install -r requirements.txt

install-dev:        ## Install dev extras (black, pylint)
	$(PIP) install -r requirements.txt black pylint

spacy:              ## Download the spaCy English model
	$(PY) -m spacy download en_core_web_sm

# ── Testing ──────────────────────────────────────────────────────────────────

test:               ## Run the full test suite
	$(PYTEST)

test-cov:           ## Run tests with coverage report
	$(PIP) install pytest-cov -q
	$(PYTEST) --cov=src --cov-report=term-missing --cov-report=html:htmlcov

# ── Code quality ─────────────────────────────────────────────────────────────

lint:               ## Lint source with pylint
	$(PIP) install pylint -q
	$(PY) -m pylint src --disable=C0114,C0115,C0116

format:             ## Auto-format with Black
	$(PY) -m black src tests

# ── Local server ─────────────────────────────────────────────────────────────

run:                ## Start the Flask dev server locally (not for production)
	$(PY) -m flask --app src.main run --host 0.0.0.0 --port 8080 --debug

# ── Docker ───────────────────────────────────────────────────────────────────

docker-build:       ## Build the Docker image
	docker build -t recruitment-automation:latest .

docker-up:          ## Start the stack with docker-compose
	docker compose up --build

docker-down:        ## Stop and remove the stack
	docker compose down

docker-shell:       ## Open a shell inside the running container
	docker compose exec app /bin/bash

# ── Deployment ───────────────────────────────────────────────────────────────

deploy:             ## Deploy to Google Cloud Run (requires gcloud CLI)
	bash scripts/deploy_cloud_run.sh

# ── Help ─────────────────────────────────────────────────────────────────────

help:               ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'
