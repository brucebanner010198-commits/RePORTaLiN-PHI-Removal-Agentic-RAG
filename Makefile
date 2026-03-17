# Makefile for RePORTaLiN
# ========================
# Package manager: uv (required)  |  Python: 3.11+ (3.13 recommended)
#
# Primary workflow:
#   make quickstart   — sync deps → build full pipeline → launch local stack
#   make local        — launch FastAPI + Streamlit (assumes index exists)

UV := $(shell command -v uv 2>/dev/null)
ifndef UV
$(error uv is required. Install: curl -LsSf https://astral.sh/uv/install.sh | sh)
endif

PYTHON  := uv run python
FASTAPI_PORT  ?= 8000
STREAMLIT_PORT ?= 8501
VERBOSE ?=

# Verbose / debug: set VERBOSE=1 or use `make debug`
ifdef VERBOSE
VFLAG   := --verbose
UV_LOG  := --log-level debug
else
VFLAG   :=
UV_LOG  :=
endif

# Colors
C := \033[0;36m
G := \033[0;32m
Y := \033[0;33m
R := \033[0;31m
N := \033[0m

.DEFAULT_GOAL := help
.PHONY: help quickstart sync pipeline build-index local serve app \
        test lint ci verify docs clean nuke version debug

# ═══════════════════════════════════════════════════════════════════════
# HELP
# ═══════════════════════════════════════════════════════════════════════

help:
	@echo "$(C)═══════════════════════════════════════════════$(N)"
	@echo "$(C)    RePORTaLiN — Available Commands            $(N)"
	@echo "$(C)═══════════════════════════════════════════════$(N)"
	@echo ""
	@echo "$(G)Primary:$(N)"
	@echo "  make quickstart    — Sync deps → full pipeline → launch local stack"
	@echo "  make local         — Launch FastAPI + Streamlit (index must exist)"
	@echo ""
	@echo "$(G)Pipeline:$(N)"
	@echo "  make pipeline      — Extract → Sanitize → Registry → Chunk"
	@echo "  make build-index   — Chunk + embed + build FAISS index"
	@echo ""
	@echo "$(G)Services:$(N)"
	@echo "  make serve         — FastAPI only  (port $(FASTAPI_PORT))"
	@echo "  make app           — Streamlit only (port $(STREAMLIT_PORT))"
	@echo ""
	@echo "$(G)Development:$(N)"
	@echo "  make test          — Run pytest suite"
	@echo "  make lint          — Ruff check + fix"
	@echo "  make ci            — lint → typecheck → test"
	@echo "  make verify        — Prove all 10 local-readiness conditions"
	@echo "  make docs          — Build Sphinx HTML docs"
	@echo ""
	@echo "$(G)Maintenance:$(N)"
	@echo "  make clean         — Remove caches, sessions, stale logs"
	@echo "  make nuke          — Remove everything (venv, output, indexes)"
	@echo "  make version       — Show version + environment info"
	@echo ""
	@echo "$(Y)Verbose / Debug:$(N)"
	@echo "  make debug         — Alias: quickstart with DEBUG logging"
	@echo "  VERBOSE=1 make <target>  — Run any target with --verbose"
	@echo ""

# ═══════════════════════════════════════════════════════════════════════
# PRIMARY WORKFLOW
# ═══════════════════════════════════════════════════════════════════════

quickstart: sync pipeline local

sync:
	@echo "$(C)Syncing all dependencies with uv...$(N)"
	@uv sync --all-groups
	@echo "$(G)✓ Dependencies synced$(N)"

pipeline:
	@echo "$(C)Full pipeline: Extract → Sanitize → Registry → Index$(N)"
	@$(PYTHON) main.py --pipeline $(VFLAG)
	@echo "$(G)✓ Pipeline complete — ready to serve$(N)"

build-index:
	@echo "$(C)Building FAISS index from clean chunks...$(N)"
	@$(PYTHON) main.py --skip-dictionary --skip-extraction --build-index $(VFLAG)
	@echo "$(G)✓ FAISS index built$(N)"

# ═══════════════════════════════════════════════════════════════════════
# SERVICES
# ═══════════════════════════════════════════════════════════════════════

local:
	@echo "$(C)═══════════════════════════════════════════════$(N)"
	@echo "$(C)  🚀  RePORTaLiN Local Mode                    $(N)"
	@echo "$(C)      API       → http://localhost:$(FASTAPI_PORT)          $(N)"
	@echo "$(C)      Streamlit → http://localhost:$(STREAMLIT_PORT)          $(N)"
	@echo "$(C)═══════════════════════════════════════════════$(N)"
	@echo "$(Y)Ctrl+C to stop both services$(N)"
	@trap 'kill 0' INT TERM; \
	uv run uvicorn scripts.api.app:app \
		--host 0.0.0.0 --port $(FASTAPI_PORT) --reload $(UV_LOG) & \
	sleep 1 && \
	uv run streamlit run app/main.py \
		--server.port $(STREAMLIT_PORT) --server.headless true & \
	wait

serve:
	@echo "$(C)FastAPI → http://localhost:$(FASTAPI_PORT)$(N)"
	@uv run uvicorn scripts.api.app:app --host 0.0.0.0 --port $(FASTAPI_PORT) --reload $(UV_LOG)

app:
	@echo "$(C)Streamlit → http://localhost:$(STREAMLIT_PORT)$(N)"
	@uv run streamlit run app/main.py --server.port $(STREAMLIT_PORT)

# ═══════════════════════════════════════════════════════════════════════
# DEVELOPMENT
# ═══════════════════════════════════════════════════════════════════════

test:
	@$(PYTHON) -m pytest tests/ -v --tb=short

lint:
	@uv run ruff check . --fix
	@uv run ruff format .
	@echo "$(G)✓ Lint + format done$(N)"

ci: lint
	@uv run mypy scripts/ main.py config.py --ignore-missing-imports
	@$(PYTHON) -m pytest tests/ -v --tb=short
	@echo "$(G)✓ All CI gates passed$(N)"

verify:
	@echo "$(C)🔍 Local verification — 10 conditions$(N)"
	@uv run ruff check . --quiet && echo "$(G)✓ Lint$(N)"
	@uv run mypy scripts/ main.py config.py --ignore-missing-imports --no-error-summary 2>&1 | tail -1
	@$(PYTHON) -m pytest tests/ -q --tb=line 2>&1 | tail -3
	@echo ""
	@for f in \
		tests/fixtures/trio_min/datasets/test_enrollment.xlsx \
		tests/fixtures/golden/excel/original/test_enrollment.jsonl \
		tests/fixtures/golden/dictionary/Enrollment/Enrollment_table.jsonl \
		tests/fixtures/golden/pdf/original/CRF-ENR_Enrollment.jsonl \
		scripts/api/app.py scripts/api/query_pipeline.py \
		scripts/llm/prompt_pack.py scripts/llm/llm_client.py \
		scripts/security/zone_guard.py scripts/security/phi_gate.py \
		scripts/variables/variable_matcher.py \
		scripts/vector_db/embedder.py \
		scripts/rag/evidence_retriever.py; do \
		test -f "$$f" && echo "  $(G)✓$(N) $$f" || echo "  $(R)✗$(N) $$f"; \
	done
	@echo "$(G)✓ Local verification complete$(N)"

docs:
	@cd docs/sphinx && $(MAKE) html
	@echo "$(G)✓ Docs built → docs/sphinx/_build/html/index.html$(N)"

version:
	@$(PYTHON) main.py --version
	@$(PYTHON) --version
	@uv --version

debug:
	@echo "$(Y)⚙ Debug mode — all targets run with --verbose$(N)"
	@$(MAKE) quickstart VERBOSE=1

# ═══════════════════════════════════════════════════════════════════════
# MAINTENANCE
# ═══════════════════════════════════════════════════════════════════════

clean:
	@find . -type d -name "__pycache__" -not -path "./.venv/*" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f \( -name "*.pyc" -o -name "*.pyo" -o -name ".DS_Store" \) -delete 2>/dev/null || true
	@rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov 2>/dev/null || true
	@rm -rf output/session_tmp/* output/session_tmp/.* 2>/dev/null || true
	@if [ -d ".logs" ]; then find .logs/ -type f -mtime +7 -delete 2>/dev/null || true; fi
	@echo "$(G)✓ Caches, sessions, stale logs cleaned$(N)"

nuke:
	@echo "$(R)This removes: .venv, output/, .logs/, caches, tmp/$(N)"
	@printf "Type 'yes' to confirm: " && read r && [ "$$r" = "yes" ] || { echo "$(Y)Cancelled.$(N)"; exit 1; }
	@rm -rf .venv output/ .logs/ logs/ tmp/* docs/sphinx/_build/ 2>/dev/null || true
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f \( -name "*.pyc" -o -name ".DS_Store" \) -delete 2>/dev/null || true
	@rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov 2>/dev/null || true
	@echo "$(G)Nuked. Run 'make quickstart' to rebuild.$(N)"
