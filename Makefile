# ============================================================================
# RePORTaLiN - Local Development Makefile
# ============================================================================
# Package manager: uv (required)
# Python: 3.11+
#
# One-stop command centre for the entire project lifecycle:
#   Environment  — sync, version, clean, nuke
#   Pipeline     — dictionary, extract-pdfs, extract-datasets, bundle,
#                  sanitize, registry (JSONL+JSON), chunk, build-index, pipeline
#   Services     — local (API+UI), serve (API only), app (UI only)
#   Quality      — test, lint, typecheck, ci, verify
#   Docs         — docs
#
# Modifiers (prefix any target):
#   VERBOSE=1    — DEBUG logging / extra output
#   FORCE=1      — Bypass incremental cache
# ============================================================================

SHELL := /bin/bash

UV := $(shell command -v uv 2>/dev/null)
ifndef UV
$(error uv is required. Install: curl -LsSf https://astral.sh/uv/install.sh | sh)
endif

PYTHON := $(UV) run python
RUFF := $(UV) run ruff
MYPY := $(UV) run mypy
PYTEST := $(PYTHON) -m pytest
UVICORN := $(UV) run uvicorn
STREAMLIT := $(UV) run streamlit

FASTAPI_PORT ?= 8000
STREAMLIT_PORT ?= 8501
VERBOSE ?=
FORCE ?=

ifdef VERBOSE
VFLAG := --verbose
UVICORN_LOG_LEVEL := debug
else
VFLAG :=
UVICORN_LOG_LEVEL := info
endif

ifdef FORCE
FFLAG := --force
else
FFLAG :=
endif

# ANSI color helpers — use printf so escape codes render on macOS + Linux
C := \033[0;36m
G := \033[0;32m
Y := \033[0;33m
R := \033[0;31m
B := \033[1m
N := \033[0m

.DEFAULT_GOAL := help
.PHONY: \
	help quickstart debug sync version \
	pipeline dictionary extract-pdfs extract-datasets bundle sanitize registry chunk build-index \
	local serve app \
	test lint typecheck ci verify docs \
	clean nuke

# ═══════════════════════════════════════════════════════════════════════
# HELP
# ═══════════════════════════════════════════════════════════════════════

help:
	@printf "\n"
	@printf "$(B)$(C) ╔══════════════════════════════════════════════════════╗ $(N)\n"
	@printf "$(B)$(C) ║        RePORTaLiN — Command Centre                  ║ $(N)\n"
	@printf "$(B)$(C) ╚══════════════════════════════════════════════════════╝ $(N)\n"
	@printf "\n"
	@printf "$(B)$(G)  Quickstart$(N)\n"
	@printf "  $(C)make quickstart$(N)       Sync → full pipeline → launch services\n"
	@printf "  $(C)make debug$(N)            Same as quickstart with DEBUG logging\n"
	@printf "\n"
	@printf "$(B)$(G)  Environment$(N)\n"
	@printf "  $(C)make sync$(N)             Install / restore all dependencies (uv sync)\n"
	@printf "  $(C)make version$(N)          Show version + environment info\n"
	@printf "\n"
	@printf "$(B)$(G)  Pipeline — full$(N)\n"
	@printf "  $(C)make pipeline$(N)         Dict → PDFs → Datasets → Bundle → Sanitize\n"
	@printf "                          → Registry → Chunk → Index\n"
	@printf "\n"
	@printf "$(B)$(G)  Pipeline — individual steps$(N)\n"
	@printf "  $(C)make dictionary$(N)       Step 0  — Load data dictionary → JSON\n"
	@printf "  $(C)make extract-pdfs$(N)     Step 1b — Extract annotated PDFs → JSONL\n"
	@printf "  $(C)make extract-datasets$(N) Step 1  — Extract raw datasets → secure temp\n"
	@printf "  $(C)make bundle$(N)           Step 2  — Build Trio bundle skeleton\n"
	@printf "  $(C)make sanitize$(N)         Step 3  — PHI de-identification\n"
	@printf "  $(C)make registry$(N)         Step 4  — Variable registry → JSONL + JSON\n"
	@printf "  $(C)make chunk$(N)            Step 5  — Chunk clean JSONL for retrieval\n"
	@printf "  $(C)make build-index$(N)      Step 6  — Build FAISS vector index\n"
	@printf "\n"
	@printf "$(B)$(G)  Services$(N)\n"
	@printf "  $(C)make local$(N)            FastAPI + Streamlit  (ports $(FASTAPI_PORT) / $(STREAMLIT_PORT))\n"
	@printf "  $(C)make serve$(N)            FastAPI only         (port  $(FASTAPI_PORT))\n"
	@printf "  $(C)make app$(N)              Streamlit only       (port  $(STREAMLIT_PORT))\n"
	@printf "\n"
	@printf "$(B)$(G)  Quality$(N)\n"
	@printf "  $(C)make test$(N)             Run pytest suite\n"
	@printf "  $(C)make lint$(N)             Ruff check + format\n"
	@printf "  $(C)make typecheck$(N)        Run mypy\n"
	@printf "  $(C)make ci$(N)               lint → typecheck → test\n"
	@printf "  $(C)make verify$(N)           Local readiness checks\n"
	@printf "\n"
	@printf "$(B)$(G)  Docs$(N)\n"
	@printf "  $(C)make docs$(N)             Build Sphinx HTML docs\n"
	@printf "\n"
	@printf "$(B)$(G)  Maintenance$(N)\n"
	@printf "  $(C)make clean$(N)            Remove caches, sessions, stale logs\n"
	@printf "  $(C)make nuke$(N)             Remove everything (venv, output, indexes)\n"
	@printf "\n"
	@printf "$(Y)  Modifiers:$(N)\n"
	@printf "  $(Y)VERBOSE=1$(N) make <target>   Enable DEBUG logging\n"
	@printf "  $(Y)FORCE=1$(N)   make <target>   Force re-run (ignore cache)\n"
	@printf "\n"

# ═══════════════════════════════════════════════════════════════════════
# ENVIRONMENT
# ═══════════════════════════════════════════════════════════════════════

sync:
	@printf "$(C)Syncing dependencies with uv...$(N)\n"
	@$(UV) sync --all-groups
	@printf "$(G)✓ Dependencies synced$(N)\n"

version:
	@$(PYTHON) main.py --version
	@$(PYTHON) --version
	@$(UV) --version

# ═══════════════════════════════════════════════════════════════════════
# QUICKSTART
# ═══════════════════════════════════════════════════════════════════════

quickstart: sync pipeline local

debug:
	@printf "$(Y)⚙  Debug mode — quickstart with DEBUG logging$(N)\n"
	@$(MAKE) quickstart VERBOSE=1

# ═══════════════════════════════════════════════════════════════════════
# PIPELINE — FULL
# ═══════════════════════════════════════════════════════════════════════

pipeline:
	@printf "$(C)Running full pipeline: Dict → PDFs → Datasets → Bundle → Sanitize → Registry → Chunk → Index$(N)\n"
	@$(PYTHON) main.py --pipeline $(VFLAG) $(FFLAG)
	@printf "$(G)✓ Pipeline complete$(N)\n"

# ═══════════════════════════════════════════════════════════════════════
# PIPELINE — INDIVIDUAL STEPS
# ═══════════════════════════════════════════════════════════════════════

dictionary:
	@printf "$(C)Step 0: Loading data dictionary...$(N)\n"
	@$(PYTHON) main.py --skip-extraction $(VFLAG) $(FFLAG)
	@printf "$(G)✓ Data dictionary loaded$(N)\n"

extract-pdfs:
	@printf "$(C)Step 1b: Extracting annotated PDFs → JSONL...$(N)\n"
	@$(PYTHON) main.py --skip-dictionary --extract-pdfs $(VFLAG) $(FFLAG)
	@printf "$(G)✓ PDF extraction complete$(N)\n"

extract-datasets:
	@printf "$(C)Step 1: Extracting raw datasets → secure temp...$(N)\n"
	@$(PYTHON) main.py --skip-dictionary --extract-datasets $(VFLAG) $(FFLAG)
	@printf "$(G)✓ Dataset extraction complete$(N)\n"

bundle:
	@printf "$(C)Step 2: Building Trio bundle skeleton...$(N)\n"
	@$(PYTHON) main.py --build-bundle $(VFLAG) $(FFLAG)
	@printf "$(G)✓ Trio bundle built$(N)\n"

sanitize:
	@printf "$(C)Step 3: PHI sanitization (raw → clean JSONL)...$(N)\n"
	@$(PYTHON) main.py --skip-dictionary --skip-extraction --sanitize $(VFLAG) $(FFLAG)
	@printf "$(G)✓ PHI sanitization complete$(N)\n"

registry:
	@printf "$(C)Step 4: Building variable registry (JSONL + rich JSON)...$(N)\n"
	@$(PYTHON) main.py --skip-dictionary --skip-extraction --build-registry $(VFLAG) $(FFLAG)
	@printf "$(G)✓ Variable registry built (variables.jsonl + variables.json)$(N)\n"

chunk:
	@printf "$(C)Step 5: Chunking clean JSONL...$(N)\n"
	@$(PYTHON) main.py --skip-dictionary --skip-extraction --build-index $(VFLAG) $(FFLAG)
	@printf "$(G)✓ Chunking + index complete$(N)\n"

build-index:
	@printf "$(C)Step 6: Building FAISS vector index...$(N)\n"
	@$(PYTHON) main.py --skip-dictionary --skip-extraction --build-index $(VFLAG) $(FFLAG)
	@printf "$(G)✓ FAISS index built$(N)\n"

# ═══════════════════════════════════════════════════════════════════════
# SERVICES
# ═══════════════════════════════════════════════════════════════════════

local:
	@printf "\n"
	@printf "$(B)$(C) ╔══════════════════════════════════════════════════════╗ $(N)\n"
	@printf "$(B)$(C) ║  🚀  RePORTaLiN Local Mode                          ║ $(N)\n"
	@printf "$(B)$(C) ║      API       → http://localhost:$(FASTAPI_PORT)              ║ $(N)\n"
	@printf "$(B)$(C) ║      Streamlit → http://localhost:$(STREAMLIT_PORT)              ║ $(N)\n"
	@printf "$(B)$(C) ╚══════════════════════════════════════════════════════╝ $(N)\n"
	@printf "$(Y)  Ctrl+C to stop both services$(N)\n\n"
	@trap 'kill 0' INT TERM EXIT; \
	$(UVICORN) scripts.api.app:app \
		--host 0.0.0.0 \
		--port $(FASTAPI_PORT) \
		--reload \
		--log-level $(UVICORN_LOG_LEVEL) & \
	sleep 1; \
	$(STREAMLIT) run app/main.py \
		--server.port $(STREAMLIT_PORT) \
		--server.headless true & \
	wait

serve:
	@printf "$(C)FastAPI → http://localhost:$(FASTAPI_PORT)$(N)\n"
	@$(UVICORN) scripts.api.app:app \
		--host 0.0.0.0 \
		--port $(FASTAPI_PORT) \
		--reload \
		--log-level $(UVICORN_LOG_LEVEL)

app:
	@printf "$(C)Streamlit → http://localhost:$(STREAMLIT_PORT)$(N)\n"
	@$(STREAMLIT) run app/main.py --server.port $(STREAMLIT_PORT) --server.headless true

# ═══════════════════════════════════════════════════════════════════════
# QUALITY
# ═══════════════════════════════════════════════════════════════════════

test:
	@$(PYTEST) tests/ -v --tb=short

lint:
	@$(RUFF) check . --fix
	@$(RUFF) format .
	@printf "$(G)✓ Lint + format done$(N)\n"

typecheck:
	@$(MYPY) scripts/ app/ main.py config.py --ignore-missing-imports
	@printf "$(G)✓ Typecheck passed$(N)\n"

ci: lint typecheck test
	@printf "$(G)✓ All CI gates passed$(N)\n"

verify:
	@printf "$(C)🔍 Local verification$(N)\n"
	@$(RUFF) check . --quiet && printf "$(G)✓ Lint$(N)\n"
	@$(MYPY) scripts/ app/ main.py config.py --ignore-missing-imports --no-error-summary 2>&1 | tail -1
	@$(PYTEST) tests/ -q --tb=line 2>&1 | tail -3
	@printf "\n"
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
		test -f "$$f" && printf "  $(G)✓$(N) %s\n" "$$f" || printf "  $(R)✗$(N) %s\n" "$$f"; \
	done
	@printf "$(G)✓ Local verification complete$(N)\n"

# ═══════════════════════════════════════════════════════════════════════
# DOCS
# ═══════════════════════════════════════════════════════════════════════

docs:
	@cd docs/sphinx && $(MAKE) html
	@printf "$(G)✓ Docs built → docs/sphinx/_build/html/index.html$(N)\n"

# ═══════════════════════════════════════════════════════════════════════
# MAINTENANCE
# ═══════════════════════════════════════════════════════════════════════

clean:
	@find . -type d -name "__pycache__" -not -path "./.venv/*" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f \( -name "*.pyc" -o -name "*.pyo" -o -name ".DS_Store" \) -delete 2>/dev/null || true
	@rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov 2>/dev/null || true
	@rm -rf output/session_tmp/* output/session_tmp/.* 2>/dev/null || true
	@if [ -d ".logs" ]; then find .logs/ -type f -mtime +7 -delete 2>/dev/null || true; fi
	@printf "$(G)✓ Caches, sessions, stale logs cleaned$(N)\n"

nuke:
	@printf "$(R)This removes: .venv, output/, .logs/, caches, tmp/$(N)\n"
	@printf "Type 'yes' to confirm: " && read r && [ "$$r" = "yes" ] || { printf "$(Y)Cancelled.$(N)\n"; exit 1; }
	@rm -rf .venv output/ .logs/ logs/ tmp/* docs/sphinx/_build/ 2>/dev/null || true
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f \( -name "*.pyc" -o -name ".DS_Store" \) -delete 2>/dev/null || true
	@rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov 2>/dev/null || true
	@printf "$(G)Nuked. Run 'make sync' to restore deps (or 'make quickstart' to fully rebuild + launch).$(N)\n"
