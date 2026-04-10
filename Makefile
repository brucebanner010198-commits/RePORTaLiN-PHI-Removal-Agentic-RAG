# ============================================================================
# RePORTaLiN - Local Development Makefile
# ============================================================================
# Package manager: uv (required)
# Python: 3.11+
#
# One-stop command centre for the entire project lifecycle:
#   Environment  — sync, version, clean, nuke
#   Pipeline     — dictionary, process-datasets, bundle
#   Agentic RAG  — build-index, chat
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
VERBOSE ?=
FORCE ?=
PDF_SOURCE ?=

ifdef VERBOSE
VFLAG := --verbose
else
VFLAG :=
endif

ifdef FORCE
FFLAG := --force
else
FFLAG :=
endif

ifdef PDF_SOURCE
PDFFLAG := --pdf-source $(PDF_SOURCE)
else
PDFFLAG :=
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
	pipeline dictionary extract-datasets bundle pdf-extract sanitize \
	build-index chat \
	test lint typecheck security ci verify docs \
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
	@printf "  $(C)make quickstart$(N)       Sync → full pipeline\n"
	@printf "  $(C)make debug$(N)            Same as quickstart with DEBUG logging\n"
	@printf "\n"
	@printf "$(B)$(G)  Environment$(N)\n"
	@printf "  $(C)make sync$(N)             Install / restore all dependencies (uv sync)\n"
	@printf "  $(C)make version$(N)          Show version + environment info\n"
	@printf "\n"
	@printf "$(B)$(G)  Pipeline — full$(N)\n"
	@printf "  $(C)make pipeline$(N)         Dict → Datasets → PDF → Bundle\n"
	@printf "\n"
	@printf "$(B)$(G)  Pipeline — individual steps$(N)\n"
	@printf "  $(C)make dictionary$(N)       Step 0  — Load data dictionary → JSON\n"
	@printf "  $(C)make extract-datasets$(N) Step 1+3 — Extract → sanitize → promote datasets\n"
	@printf "  $(C)make bundle$(N)           Step 2   — Build Trio bundle (dict + pdf + datasets)\n"
	@printf "  $(C)make pdf-extract$(N)      Standalone — Extract annotated PDFs → JSON\n"
	@printf "  $(C)make sanitize$(N)         Step 3   — (alias for extract-datasets)\n"
	@printf "\n"
	@printf "$(B)$(G)  Agentic RAG$(N)\n"
	@printf "  $(C)make build-index$(N)      Build FAISS + BM25 vector index from trio bundle\n"
	@printf "  $(C)make chat$(N)             Start interactive RAG chat\n"
	@printf "\n"
	@printf "$(B)$(G)  Quality$(N)\n"

	@printf "  $(C)make lint$(N)             Ruff check + format\n"
	@printf "  $(C)make test$(N)             Run pytest suite\n"
	@printf "  $(C)make typecheck$(N)        Run mypy\n"
	@printf "  $(C)make security$(N)         Run dependency vulnerability audit\n"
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
	@printf "  $(Y)PDF_SOURCE=/path$(N)            Use pre-extracted PDF JSON files\n"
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

quickstart: sync pipeline

debug:
	@printf "$(Y)⚙  Debug mode — quickstart with DEBUG logging$(N)\n"
	@$(MAKE) quickstart VERBOSE=1

# ═══════════════════════════════════════════════════════════════════════
# PIPELINE — FULL
# ═══════════════════════════════════════════════════════════════════════

pipeline:
	@printf "$(C)Running full pipeline: Dict → Datasets → PDF → Bundle$(N)\n"
	@$(PYTHON) main.py --pipeline $(VFLAG) $(FFLAG) $(PDFFLAG)
	@printf "$(G)✓ Pipeline complete$(N)\n"

# ═══════════════════════════════════════════════════════════════════════
# PIPELINE — INDIVIDUAL STEPS
# ═══════════════════════════════════════════════════════════════════════

dictionary:
	@printf "$(C)Step 0: Loading data dictionary...$(N)\n"
	@$(PYTHON) main.py $(VFLAG) $(FFLAG)
	@printf "$(G)✓ Data dictionary loaded$(N)\n"

extract-datasets:
	@printf "$(C)Step 1+3: Extract → sanitize → promote datasets...$(N)\n"
	@$(PYTHON) main.py --skip-dictionary --process-datasets $(VFLAG) $(FFLAG)
	@printf "$(G)✓ Dataset processing complete$(N)\n"

bundle:
	@printf "$(C)Step 2: Building Trio bundle...$(N)\n"
	@$(PYTHON) main.py --build-bundle $(VFLAG) $(FFLAG) $(PDFFLAG)
	@printf "$(G)✓ Trio bundle built$(N)\n"

pdf-extract:
	@printf "$(C)PDF Extraction: annotated PDFs → structured JSON$(N)\n"
	@$(PYTHON) -m scripts.extraction.extract_pdf_data
	@printf "$(G)✓ PDF extraction complete$(N)\n"

sanitize:
	@printf "$(C)Step 1+3: Extract → sanitize → promote datasets...$(N)\n"
	@$(PYTHON) main.py --skip-dictionary --process-datasets $(VFLAG) $(FFLAG)
	@printf "$(G)✓ Dataset processing complete$(N)\n"



# ═══════════════════════════════════════════════════════════════════════
# AGENTIC RAG
# ═══════════════════════════════════════════════════════════════════════

build-index:
	@printf "$(C)Building vector index (FAISS + BM25)...$(N)\n"
	@$(PYTHON) main.py --build-index $(VFLAG)
	@printf "$(G)✓ Vector index built$(N)\n"

chat:
	@printf "$(C)Starting interactive RAG chat...$(N)\n"
	@$(PYTHON) main.py --chat $(VFLAG)

# ═══════════════════════════════════════════════════════════════════════
# QUALITY
# ═══════════════════════════════════════════════════════════════════════

test:
	@$(PYTHON) -m pytest tests/ -v --tb=short -q
	@printf "$(G)✓ Tests passed$(N)\n"

lint:
	@$(RUFF) check . --fix
	@$(RUFF) format .
	@printf "$(G)✓ Lint + format done$(N)\n"

typecheck:
	@$(MYPY) scripts/ main.py config.py --ignore-missing-imports
	@printf "$(G)✓ Typecheck passed$(N)\n"

security:
	@$(UV) run pip-audit
	@printf "$(G)✓ Security audit passed$(N)\n"

ci: lint typecheck test
	@printf "$(G)✓ All CI gates passed$(N)\n"

verify:
	@printf "$(C)🔍 Local verification$(N)\n"
	@$(RUFF) check . --quiet && printf "$(G)✓ Lint$(N)\n"
	@$(MYPY) scripts/ main.py config.py --ignore-missing-imports --no-error-summary 2>&1 | tail -1
	@for f in \
		scripts/security/secure_env.py scripts/security/phi_gate.py; do \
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
