PYTHON_BIN := $(shell command -v python3 >/dev/null 2>&1 && echo python3 || echo python)

.PHONY: readiness fixtures backend-install backend-test backend-dev frontend-install frontend-typecheck frontend-build

readiness:
	bash scripts/run_readiness_check.sh

backend-install:
	cd backend && \
	$(PYTHON_BIN) -m pip install -e .[dev]

backend-test:
	cd backend && \
	$(PYTHON_BIN) -m pytest

backend-dev:
	cd backend && \
	$(PYTHON_BIN) -m uvicorn app.main:app --reload

frontend-install:
	cd frontend && \
	npm install

frontend-typecheck:
	cd frontend && \
	npm run typecheck

frontend-build:
	cd frontend && \
	npm run build

fixtures:
	$(PYTHON_BIN) scripts/validate_fixtures.py
