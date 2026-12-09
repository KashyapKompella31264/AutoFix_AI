# AutoFix AI - Development Makefile

.PHONY: help backend frontend docker test preflight mlflow gemini benchmark

help:
	@echo "AutoFix AI - Development Commands"
	@echo ""
	@echo "Setup:"
	@echo "  make setup           - Install all dependencies"
	@echo "  make docker-build    - Build sandbox Docker image"
	@echo ""
	@echo "Development:"
	@echo "  make backend         - Run backend (uvicorn)"
	@echo "  make frontend        - Run frontend (next dev)"
	@echo "  make dev             - Run both (requires two terminals)"
	@echo ""
	@echo "Testing:"
	@echo "  make test            - Run all tests"
	@echo "  make test-unit       - Run unit tests only"
	@echo "  make test-integration - Run integration tests only"
	@echo "  make preflight       - Run system preflight checks"
	@echo "  make mlflow          - Test MLflow connectivity"
	@echo "  make gemini          - Test Gemini API"
	@echo ""
	@echo "Benchmarking:"
	@echo "  make benchmark-dev   - Run dev benchmark campaign"
	@echo "  make benchmark-eval  - Run eval benchmark campaign"
	@echo ""
	@echo "Utilities:"
	@echo "  make lint            - Lint backend and frontend"
	@echo "  make typecheck       - TypeScript type check"
	@echo "  make clean           - Clean build artifacts"

# =====================================================================
# Setup
# =====================================================================

setup:
	cd backend && pip install -e .[dev]
	cd frontend && npm install

docker-build:
	docker build -t autofix-tools:latest -f sandbox/Dockerfile.tools sandbox/

# =====================================================================
# Development
# =====================================================================

backend:
	cd backend && uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

# Run in background for single-terminal dev
dev-backend:
	cd backend && uvicorn app.main:app --reload --port 8000 &

dev-frontend:
	cd frontend && npm run dev &

# =====================================================================
# Testing
# =====================================================================

test:
	cd backend && pytest

test-unit:
	cd backend && pytest tests/unit/ -v

test-integration:
	cd backend && pytest tests/integration/ -v

preflight:
	cd backend && python scripts/preflight.py

mlflow:
	cd backend && python scripts/test_mlflow.py

gemini:
	cd backend && python scripts/smoke_test_gemini.py

# =====================================================================
# Benchmarking
# =====================================================================

benchmark-dev:
	cd backend && python scripts/run_benchmark.py --manifest ../benchmarks/manifests/dev.json --variants D

benchmark-eval:
	cd backend && python scripts/run_benchmark.py --manifest ../benchmarks/manifests/eval.json --variants A B C D

# =====================================================================
# Code Quality
# =====================================================================

lint:
	cd backend && ruff check .
	cd frontend && npm run lint

typecheck:
	cd frontend && npm run typecheck

# =====================================================================
# Cleanup
# =====================================================================

clean:
	cd backend && rm -rf __pycache__ .pytest_cache .mypy_cache .ruff_cache *.egg-info dist build
	cd frontend && rm -rf .next node_modules
	rm -rf data/