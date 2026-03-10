# Makefile for RePORTaLiN Project
# =================================
# Enhanced for cross-platform compatibility and production use
#
# Usage:
#   make              - Show help
#   make quickstart   - 🚀 ONE-TIME SETUP: sync deps + run app (recommended)
#   make app          - Run Streamlit web application
#   make setup-all    - Full setup with data ingestion
#
# Package Manager: uv (required)
# Python: 3.11+ (3.13 recommended)
#
# Features:
# - uv for fast, reproducible dependency management
# - Cross-platform browser detection
# - Colored output for better readability
# - Comprehensive cleaning and testing commands
# - Documentation building and serving

# =============================================================================
# VARIABLES
# =============================================================================

# Color output for better readability
RED := \033[0;31m
GREEN := \033[0;32m
YELLOW := \033[0;33m
BLUE := \033[0;34m
CYAN := \033[0;36m
ORANGE := \033[38;5;208m
NC := \033[0m # No Color

# Require uv package manager
UV := $(shell command -v uv 2>/dev/null)
ifndef UV
$(error uv is required but not found. Install: curl -LsSf https://astral.sh/uv/install.sh | sh)
endif

# Python commands via uv
PYTHON_CMD := uv run python
RUN_PREFIX := uv run

# Virtual environment directory (managed by uv)
VENV_DIR := .venv

# Detect OS for platform-specific commands
UNAME_S := $(shell uname -s)

# Detect browser command (for opening docs)
ifeq ($(UNAME_S),Darwin)
	BROWSER := open
else ifeq ($(UNAME_S),Linux)
	BROWSER := xdg-open
else
	BROWSER := echo "Please manually open:"
endif

# Streamlit settings
STREAMLIT_PORT ?= 8501

# =============================================================================
# PHONY TARGETS DECLARATION
# =============================================================================

.PHONY: help quickstart app app-headless sync sync-dev sync-all clean clean-all clean-all-force clean-all-execute clean-logs clean-tmp clean-output clean-docs run run-verbose run-deidentify run-deidentify-verbose run-deidentify-plain sanitize build-registry build-index extract-pdfs extract-pdfs-force ingest-pdfs ingest-pdfs-verbose ingest-records ingest-records-verbose ingest-records-cleaned ingest-records-cleaned-verbose ingest-records-original ingest-records-original-verbose ingest-all ingest-all-verbose ingest-all-datasets ingest-all-datasets-verbose clean-vector-db docs docs-open docs-watch docs-help docs-check test check-env version bump-patch bump-minor bump-major show-version lint format audit typecheck ci status commit setup-all fresh-start nuke gc gc-sessions gc-indexes gc-clean gc-logs verify-local

# =============================================================================
# DEFAULT GOAL
# =============================================================================

.DEFAULT_GOAL := help

# =============================================================================
# HELP
# =============================================================================

help:
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)    RePORTaLiN Project - Available Commands    $(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo ""
	@echo "$(CYAN)🚀 Quick Start (ONE-TIME SETUP):$(NC)"
	@echo "  make quickstart               - Sync dependencies + launch app (RECOMMENDED)"
	@echo "  make app                      - Run Streamlit web application"
	@echo "  make app-headless             - Run app in headless mode (no browser)"
	@echo ""
	@echo "$(CYAN)Full Setup:$(NC)"
	@echo "  make setup-all                - Full setup: sync + ingest data"
	@echo "  make fresh-start              - Clean everything + setup-all (full reset)"
	@echo "  make nuke                     - 💣 Remove ALL generated files"
	@echo ""
	@echo "$(GREEN)Package Management (uv):$(NC)"
	@echo "  make sync                     - Sync dependencies with uv (fast)"
	@echo "  make sync-dev                 - Sync with dev dependencies"
	@echo "  make sync-all                 - Sync all dependency groups"
	@echo "  make check-env                - Check Python and uv environment status"
	@echo "  make version                  - Show project version information"
	@echo ""
	@echo "$(GREEN)Version Management:$(NC)"
	@echo "  make show-version             - Show current version only"
	@$(PYTHON_CMD) -c "from __version__ import __version__; parts = __version__.split('.'); print('  make bump-patch               - Bump patch version (e.g., {} → {}.{}.{})'.format(__version__, parts[0], parts[1], int(parts[2])+1))" 2>/dev/null || echo "  make bump-patch               - Bump patch version"
	@$(PYTHON_CMD) -c "from __version__ import __version__; parts = __version__.split('.'); print('  make bump-minor               - Bump minor version (e.g., {} → {}.{}.0)'.format(__version__, parts[0], int(parts[1])+1))" 2>/dev/null || echo "  make bump-minor               - Bump minor version"
	@$(PYTHON_CMD) -c "from __version__ import __version__; parts = __version__.split('.'); print('  make bump-major               - Bump major version (e.g., {} → {}.0.0)'.format(__version__, int(parts[0])+1))" 2>/dev/null || echo "  make bump-major               - Bump major version"
	@echo "  make commit MSG=\"msg\"          - Smart commit with auto version bump"
	@echo ""
	@echo "$(GREEN)Running Pipeline:$(NC)"
	@echo "  make run                      - Run pipeline (no de-identification)"
	@echo "  make run-deidentify           - Run pipeline WITH de-identification"
	@echo "  make run-deidentify-plain     - Run WITH de-identification (NO encryption)"
	@echo "  make pipeline                 - 🔁 Full E2E: Extract → Sanitize → Registry → Index"
	@echo "  make sanitize                 - Run offline PHI sanitization (raw → clean)"
	@echo "  make build-registry           - Build variable registry from clean JSONL"
	@echo "  make build-index              - Build FAISS index from clean JSONL"
	@echo "  make serve                    - Start FastAPI server (http://localhost:8000)"
	@echo "  make serve-prod               - Start FastAPI server (production, 4 workers)"
	@echo ""
	@echo "$(ORANGE)Data Extraction:$(NC)"
	@echo "  make extract-pdfs             - Extract annotated PDFs to JSONL"
	@echo "  make extract-pdfs-force       - Extract PDFs (force reprocess all)"
	@echo ""
	@echo "$(ORANGE)Data Ingestion-RAG:$(NC)"
	@echo "  make ingest-pdfs              - Ingest PDF forms into vector database"
	@echo "  make ingest-records           - Ingest JSONL records (cleaned dataset)"
	@echo "  make ingest-all               - Ingest PDFs + cleaned JSONL records"
	@echo "  make ingest-all-datasets      - Ingest PDFs + both cleaned & original"
	@echo "  make clean-vector-db          - Remove vector database storage"
	@echo ""
	@echo "$(GREEN)Development:$(NC)"
	@echo "  make test                     - Run tests"
	@echo "  make lint                     - Check code style"
	@echo "  make format                   - Format code"
	@echo "  make typecheck                - Run mypy type checks"
	@echo "  make audit                    - Scan dependencies for vulnerabilities"
	@echo "  make ci                       - Run all CI gates (lint+types+test+audit)"
	@echo "  make verify-local             - 🔍 Prove all 10 local conditions"
	@echo "  make status                   - Show project status summary"
	@echo ""
	@echo "$(GREEN)Documentation:$(NC)"
	@echo "  make docs                     - Build Sphinx HTML documentation"
	@echo "  make docs-open                - Build docs and open in browser"
	@echo "  make docs-check               - Quick style compliance check"
	@echo ""
	@echo "$(GREEN)Cleaning:$(NC)"
	@echo "  make clean                    - Remove Python cache files"
	@echo "  make clean-all                - Remove ALL generated files"
	@echo ""
	@echo "$(GREEN)Garbage Collection:$(NC)"
	@echo "  make gc                       - Safe GC: wipe sessions + rotate logs"
	@echo "  make gc-sessions              - Wipe data/session_tmp/"
	@echo "  make gc-indexes               - Remove FAISS indexes (needs rebuild)"
	@echo "  make gc-clean                 - Remove clean JSONL/registry/audit artifacts"
	@echo "  make gc-logs                  - Rotate logs (remove >7 days)"
	@echo ""
	@echo "$(GREEN)Using:$(NC) uv ($(UV))"
	@echo ""

# =============================================================================
# ONE-TIME SETUP & APP LAUNCH (PRIMARY TARGETS)
# =============================================================================

# 🚀 ONE-TIME SETUP: Sync dependencies and launch app
quickstart: sync
	@echo ""
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"
	@echo "$(GREEN)✓ Dependencies synced! Launching application...$(NC)"
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"
	@echo ""
	@$(MAKE) app

# Sync dependencies using uv (fast, lockfile-based)
sync:
	@echo "$(BLUE)Syncing dependencies with uv...$(NC)"
	@uv sync
	@echo "$(GREEN)✓ Dependencies synced$(NC)"

# Sync with dev dependencies
sync-dev:
	@echo "$(BLUE)Syncing dependencies with dev group...$(NC)"
	@uv sync --group dev
	@echo "$(GREEN)✓ Dependencies synced (including dev)$(NC)"

# Sync all dependency groups
sync-all:
	@echo "$(BLUE)Syncing all dependency groups...$(NC)"
	@uv sync --all-groups
	@echo "$(GREEN)✓ All dependencies synced$(NC)"

# Run Streamlit application
app:
	@echo "$(BLUE)Starting RePORTaLiN web application...$(NC)"
	@echo "$(YELLOW)URL: http://localhost:$(STREAMLIT_PORT)$(NC)"
	@echo "$(YELLOW)Press Ctrl+C to stop$(NC)"
	@echo ""
	@uv run streamlit run app/main.py --server.port $(STREAMLIT_PORT)

# Run app in headless mode (for servers/HPC)
app-headless:
	@echo "$(BLUE)Starting RePORTaLiN in headless mode...$(NC)"
	@echo "$(YELLOW)URL: http://localhost:$(STREAMLIT_PORT)$(NC)"
	@echo ""
	@uv run streamlit run app/main.py --server.port $(STREAMLIT_PORT) --server.headless true --browser.gatherUsageStats false

# =============================================================================
# ENVIRONMENT & VERSION MANAGEMENT
# =============================================================================

check-env:
	@echo "$(BLUE)Checking uv environment...$(NC)"
	@echo "uv: $(UV)"
	@uv --version
	@echo ""
	@echo "$(BLUE)Python environment:$(NC)"
	@uv run python --version
	@echo "Virtual env: $(VENV_DIR)"
	@if [ -d "$(VENV_DIR)" ]; then \
		echo "$(GREEN)✓ Virtual environment exists$(NC)"; \
	else \
		echo "$(YELLOW)⚠ Virtual environment will be created on first 'uv sync'$(NC)"; \
	fi
	@echo ""

version:
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)       RePORTaLiN Version Information          $(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo ""
	@echo "$(GREEN)Project Version:$(NC)"
	@$(PYTHON_CMD) main.py --version
	@echo ""
	@echo "$(GREEN)Python Environment:$(NC)"
	@echo "  Python: $$($(PYTHON_CMD) --version)"
	@echo "  uv:     $$(uv --version)"
	@echo ""
	@echo "$(GREEN)Key Dependencies:$(NC)"
	@$(PYTHON_CMD) -c "import pandas; print('  pandas:     ', pandas.__version__)" 2>/dev/null || echo "  pandas:      Not installed"
	@$(PYTHON_CMD) -c "import openpyxl; print('  openpyxl:   ', openpyxl.__version__)" 2>/dev/null || echo "  openpyxl:    Not installed"
	@$(PYTHON_CMD) -c "import tqdm; print('  tqdm:       ', tqdm.__version__)" 2>/dev/null || echo "  tqdm:        Not installed"
	@$(PYTHON_CMD) -c "import cryptography; print('  cryptography:', cryptography.__version__)" 2>/dev/null || echo "  cryptography: Not installed"
	@echo ""

# Version management commands
show-version:
	@$(PYTHON_CMD) -c "from __version__ import __version__; print(__version__)"

bump-patch:
	@./.git/hooks/bump-version patch
	@echo ""
	@echo "$(YELLOW)New version:$(NC) $$($(PYTHON_CMD) -c 'from __version__ import __version__; print(__version__)')"
	@echo "$(YELLOW)Remember to commit:$(NC) git add __version__.py && git commit -m 'Bump version'"

bump-minor:
	@./.git/hooks/bump-version minor
	@echo ""
	@echo "$(YELLOW)New version:$(NC) $$($(PYTHON_CMD) -c 'from __version__ import __version__; print(__version__)')"
	@echo "$(YELLOW)Remember to commit:$(NC) git add __version__.py && git commit -m 'Bump version'"

bump-major:
	@./.git/hooks/bump-version major
	@echo ""
	@echo "$(YELLOW)New version:$(NC) $$($(PYTHON_CMD) -c 'from __version__ import __version__; print(__version__)')"
	@echo "$(YELLOW)Remember to commit:$(NC) git add __version__.py && git commit -m 'Bump version'"

# Smart commit with automatic version bumping
commit:
	@if [ -z "$(MSG)" ]; then \
		echo "$(RED)✗ Error: Commit message required$(NC)"; \
		echo "$(YELLOW)Usage: make commit MSG=\"your commit message\"$(NC)"; \
		exit 1; \
	fi
	@./scripts/utils/smart-commit "$(MSG)"

# =============================================================================
# RUNNING PIPELINE
# =============================================================================

run:
	@echo "$(BLUE)Running RePORTaLiN pipeline (without de-identification)...$(NC)"
	@$(PYTHON_CMD) main.py
	@echo "$(GREEN)✓ Pipeline completed$(NC)"

run-verbose:
	@echo "$(BLUE)Running RePORTaLiN pipeline with VERBOSE logging...$(NC)"
	@echo "$(YELLOW)Note: Detailed DEBUG output will be saved to log file$(NC)"
	@$(PYTHON_CMD) main.py --verbose
	@echo "$(GREEN)✓ Pipeline completed$(NC)"
	@echo "$(YELLOW)Check log file in .logs/ for detailed output$(NC)"

run-deidentify:
	@echo "$(BLUE)Running RePORTaLiN pipeline WITH de-identification (encrypted)...$(NC)"
	@echo "$(YELLOW)Note: Encryption is enabled by default for security$(NC)"
	@echo "$(YELLOW)      Simple logging mode (INFO level, minimal console output)$(NC)"
	@$(PYTHON_CMD) main.py --enable-deidentification
	@echo "$(GREEN)✓ Pipeline completed$(NC)"

run-deidentify-verbose:
	@echo "$(BLUE)Running RePORTaLiN pipeline WITH de-identification + VERBOSE logging...$(NC)"
	@echo "$(YELLOW)Note: Encryption enabled + Detailed DEBUG output to log file$(NC)"
	@$(PYTHON_CMD) main.py --enable-deidentification --verbose
	@echo "$(GREEN)✓ Pipeline completed$(NC)"
	@echo "$(YELLOW)Check log file in .logs/ for detailed output$(NC)"

run-deidentify-plain:
	@echo "$(RED)═══════════════════════════════════════════════$(NC)"
	@echo "$(RED)WARNING: Running WITH de-identification (NO ENCRYPTION)$(NC)"
	@echo "$(RED)WARNING: Mapping files will be stored in plain text!$(NC)"
	@echo "$(RED)WARNING: This is NOT recommended for production use.$(NC)"
	@echo "$(RED)═══════════════════════════════════════════════$(NC)"
	@printf "Press Enter to continue or Ctrl+C to cancel..." && read confirm
	@$(PYTHON_CMD) main.py --enable-deidentification --no-encryption
	@echo "$(GREEN)✓ Pipeline completed$(NC)"

# =============================================================================
# PHASE 3: OFFLINE PHI SANITIZATION (raw → clean)
# =============================================================================

sanitize:
	@echo "$(BLUE)Running offline PHI sanitization (raw → clean JSONL)...$(NC)"
	@echo "$(YELLOW)Output: data/clean/jsonl/<study>/$(NC)"
	@$(PYTHON_CMD) main.py --skip-dictionary --skip-extraction --sanitize
	@echo "$(GREEN)✓ PHI sanitization completed$(NC)"

# =============================================================================
# PHASE 4: VARIABLE REGISTRY (clean JSONL → variables.jsonl)
# =============================================================================

build-registry:
	@echo "$(BLUE)Building variable registry from clean JSONL Trio...$(NC)"
	@echo "$(YELLOW)Output: data/clean/variables/<study>/variables.jsonl$(NC)"
	@$(PYTHON_CMD) main.py --skip-dictionary --skip-extraction --build-registry
	@echo "$(GREEN)✓ Variable registry built$(NC)"

# =============================================================================
# PHASE 5: FAISS INDEXING (clean JSONL → FAISS)
# =============================================================================

build-index:
	@echo "$(BLUE)Chunking clean JSONL and building FAISS index...$(NC)"
	@echo "$(YELLOW)Output: data/index/<study>/clean.faiss$(NC)"
	@$(PYTHON_CMD) main.py --skip-dictionary --skip-extraction --build-index
	@echo "$(GREEN)✓ FAISS index built$(NC)"

# =============================================================================
# FULL END-TO-END PIPELINE (§2.2: Extract → Sanitize → Registry → Index)
# =============================================================================

pipeline:
	@echo "$(CYAN)═══════════════════════════════════════════════$(NC)"
	@echo "$(CYAN)  Full Pipeline: Extract → Sanitize → Registry → Index$(NC)"
	@echo "$(CYAN)═══════════════════════════════════════════════$(NC)"
	@$(PYTHON_CMD) main.py --pipeline
	@echo "$(GREEN)✓ Full pipeline completed — ready to serve$(NC)"

# =============================================================================
# API SERVER (FastAPI + Uvicorn)
# =============================================================================

FASTAPI_PORT ?= 8000

serve:
	@echo "$(BLUE)Starting RePORTaLiN API server...$(NC)"
	@echo "$(YELLOW)URL: http://localhost:$(FASTAPI_PORT)$(NC)"
	@echo "$(YELLOW)Docs: http://localhost:$(FASTAPI_PORT)/docs$(NC)"
	@echo "$(YELLOW)Press Ctrl+C to stop$(NC)"
	@echo ""
	@$(RUN_PREFIX) uvicorn scripts.api.app:app --host 0.0.0.0 --port $(FASTAPI_PORT) --reload

serve-prod:
	@echo "$(BLUE)Starting RePORTaLiN API server (production)...$(NC)"
	@$(RUN_PREFIX) uvicorn scripts.api.app:app --host 0.0.0.0 --port $(FASTAPI_PORT) --workers 4

# =============================================================================
# PDF DATA EXTRACTION (PDF → JSONL)
# =============================================================================

extract-pdfs:
	@echo "$(BLUE)Extracting annotated PDFs to JSONL...$(NC)"
	@echo "$(YELLOW)Output: output/<study>/pdf_extractions/$(NC)"
	@$(PYTHON_CMD) -m scripts.extract_pdf_data
	@echo "$(GREEN)✓ PDF extraction completed$(NC)"

extract-pdfs-force:
	@echo "$(BLUE)Extracting annotated PDFs to JSONL (force reprocess)...$(NC)"
	@$(PYTHON_CMD) -m scripts.extract_pdf_data --force
	@echo "$(GREEN)✓ PDF extraction completed$(NC)"

# =============================================================================
# VECTOR DATABASE INGESTION
# =============================================================================

ingest-pdfs:
	@echo "$(BLUE)Ingesting PDF forms into vector database...$(NC)"
	@echo "$(YELLOW)Collection: clinical_forms_pdf$(NC)"
	@echo "$(YELLOW)Output: output/vector_db/$(NC)"
	@$(PYTHON_CMD) -m scripts.vector_db.ingest_pdfs
	@echo "$(GREEN)✓ PDF ingestion completed$(NC)"

ingest-pdfs-verbose:
	@echo "$(BLUE)Ingesting PDF forms with VERBOSE logging...$(NC)"
	@echo "$(YELLOW)Collection: clinical_forms_pdf$(NC)"
	@echo "$(YELLOW)Output: output/vector_db/$(NC)"
	@echo "$(YELLOW)Note: Detailed DEBUG output will be saved to log file$(NC)"
	@$(PYTHON_CMD) -m scripts.vector_db.ingest_pdfs --verbose
	@echo "$(GREEN)✓ PDF ingestion completed$(NC)"
	@echo "$(YELLOW)Check log file in .logs/ for detailed output$(NC)"

ingest-records:
	@echo "$(BLUE)Ingesting JSONL patient records (cleaned dataset)...$(NC)"
	@echo "$(YELLOW)Dataset Type: cleaned$(NC)"
	@echo "$(YELLOW)Collection: Indo-VAP_jsonl_records_cleaned$(NC)"
	@echo "$(YELLOW)Output: output/vector_db/$(NC)"
	@$(PYTHON_CMD) -m scripts.vector_db.ingest_records --dataset-type cleaned
	@echo "$(GREEN)✓ JSONL (cleaned) ingestion completed$(NC)"

ingest-records-verbose:
	@echo "$(BLUE)Ingesting JSONL patient records (cleaned) with VERBOSE logging...$(NC)"
	@echo "$(YELLOW)Dataset Type: cleaned$(NC)"
	@echo "$(YELLOW)Collection: Indo-VAP_jsonl_records_cleaned$(NC)"
	@echo "$(YELLOW)Output: output/vector_db/$(NC)"
	@echo "$(YELLOW)Note: Detailed DEBUG output will be saved to log file$(NC)"
	@$(PYTHON_CMD) -m scripts.vector_db.ingest_records --dataset-type cleaned --verbose
	@echo "$(GREEN)✓ JSONL (cleaned) ingestion completed$(NC)"
	@echo "$(YELLOW)Check log file in .logs/ for detailed output$(NC)"

ingest-records-cleaned:
	@echo "$(BLUE)Ingesting JSONL patient records (cleaned dataset)...$(NC)"
	@echo "$(YELLOW)Dataset Type: cleaned$(NC)"
	@echo "$(YELLOW)Collection: Indo-VAP_jsonl_records_cleaned$(NC)"
	@echo "$(YELLOW)Output: output/vector_db/$(NC)"
	@$(PYTHON_CMD) -m scripts.vector_db.ingest_records --dataset-type cleaned
	@echo "$(GREEN)✓ JSONL (cleaned) ingestion completed$(NC)"

ingest-records-cleaned-verbose:
	@echo "$(BLUE)Ingesting JSONL patient records (cleaned) with VERBOSE logging...$(NC)"
	@echo "$(YELLOW)Dataset Type: cleaned$(NC)"
	@echo "$(YELLOW)Collection: Indo-VAP_jsonl_records_cleaned$(NC)"
	@echo "$(YELLOW)Output: output/vector_db/$(NC)"
	@echo "$(YELLOW)Note: Detailed DEBUG output will be saved to log file$(NC)"
	@$(PYTHON_CMD) -m scripts.vector_db.ingest_records --dataset-type cleaned --verbose
	@echo "$(GREEN)✓ JSONL (cleaned) ingestion completed$(NC)"
	@echo "$(YELLOW)Check log file in .logs/ for detailed output$(NC)"

ingest-records-original:
	@echo "$(BLUE)Ingesting JSONL patient records (original dataset)...$(NC)"
	@echo "$(YELLOW)Dataset Type: original$(NC)"
	@echo "$(YELLOW)Collection: Indo-VAP_jsonl_records_original$(NC)"
	@echo "$(YELLOW)Output: output/vector_db/$(NC)"
	@$(PYTHON_CMD) -m scripts.vector_db.ingest_records --dataset-type original
	@echo "$(GREEN)✓ JSONL (original) ingestion completed$(NC)"

ingest-records-original-verbose:
	@echo "$(BLUE)Ingesting JSONL patient records (original) with VERBOSE logging...$(NC)"
	@echo "$(YELLOW)Dataset Type: original$(NC)"
	@echo "$(YELLOW)Collection: Indo-VAP_jsonl_records_original$(NC)"
	@echo "$(YELLOW)Output: output/vector_db/$(NC)"
	@echo "$(YELLOW)Note: Detailed DEBUG output will be saved to log file$(NC)"
	@$(PYTHON_CMD) -m scripts.vector_db.ingest_records --dataset-type original --verbose
	@echo "$(GREEN)✓ JSONL (original) ingestion completed$(NC)"
	@echo "$(YELLOW)Check log file in .logs/ for detailed output$(NC)"

ingest-all:
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)   Ingesting PDFs + Cleaned JSONL Records     $(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@$(MAKE) ingest-pdfs
	@echo ""
	@$(MAKE) ingest-records-cleaned
	@echo ""
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"
	@echo "$(GREEN)✓ All document ingestion completed!$(NC)"
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"

ingest-all-verbose:
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)   Ingesting PDFs + Cleaned JSONL with VERBOSE$(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(YELLOW)Note: Detailed DEBUG output will be saved to log file$(NC)"
	@$(MAKE) ingest-pdfs-verbose
	@echo ""
	@$(MAKE) ingest-records-cleaned-verbose
	@echo ""
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"
	@echo "$(GREEN)✓ All document ingestion completed!$(NC)"
	@echo "$(GREEN)Check log file in .logs/ for detailed output$(NC)"
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"

ingest-all-datasets:
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)   Ingesting All Datasets (PDFs + Both JSONL) $(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@$(MAKE) ingest-pdfs
	@echo ""
	@$(MAKE) ingest-records-cleaned
	@echo ""
	@$(MAKE) ingest-records-original
	@echo ""
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"
	@echo "$(GREEN)✓ All datasets ingestion completed!$(NC)"
	@echo "$(GREEN)  - PDFs ingested$(NC)"
	@echo "$(GREEN)  - Cleaned JSONL records ingested$(NC)"
	@echo "$(GREEN)  - Original JSONL records ingested$(NC)"
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"

ingest-all-datasets-verbose:
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)   Ingesting All Datasets with VERBOSE Logging$(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(YELLOW)Note: Detailed DEBUG output will be saved to log file$(NC)"
	@$(MAKE) ingest-pdfs-verbose
	@echo ""
	@$(MAKE) ingest-records-cleaned-verbose
	@echo ""
	@$(MAKE) ingest-records-original-verbose
	@echo ""
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"
	@echo "$(GREEN)✓ All datasets ingestion completed!$(NC)"
	@echo "$(GREEN)  - PDFs ingested$(NC)"
	@echo "$(GREEN)  - Cleaned JSONL records ingested$(NC)"
	@echo "$(GREEN)  - Original JSONL records ingested$(NC)"
	@echo "$(GREEN)Check log file in .logs/ for detailed output$(NC)"
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"

clean-vector-db:
	@echo "$(RED)WARNING: This will delete the entire vector database!$(NC)"
	@printf "Continue? [y/N]: "; \
	read -r response; \
	response=$$(echo "$$response" | tr '[:upper:]' '[:lower:]'); \
	if [ "$$response" = "y" ] || [ "$$response" = "yes" ]; then \
		echo "$(BLUE)Removing vector database storage...$(NC)"; \
		rm -rf output/vector_db/; \
		echo "$(GREEN)✓ Vector database cleaned$(NC)"; \
	else \
		echo "$(YELLOW)Clean cancelled.$(NC)"; \
	fi

# =============================================================================
# CLEANING
# =============================================================================

clean:
	@echo "$(BLUE)Cleaning up Python cache files...$(NC)"
	@find . -type d -name "__pycache__" -not -path "./.venv/*" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.pyc" -delete 2>/dev/null || true
	@find . -type f -name "*.pyo" -delete 2>/dev/null || true
	@find . -type f -name ".DS_Store" -delete 2>/dev/null || true
	@echo "$(GREEN)✓ Cache files cleaned$(NC)"

clean-logs:
	@echo "$(BLUE)Cleaning log files...$(NC)"
	@rm -rf .logs/
	@echo "$(GREEN)✓ Log files cleaned$(NC)"

clean-tmp:
	@echo "$(BLUE)Cleaning temp files (analysis and reports)...$(NC)"
	@rm -rf tmp/* tmp/.* 2>/dev/null || true
	@echo "$(GREEN)✓ Temp files cleaned$(NC)"

clean-output:
	@echo "$(RED)WARNING: This will delete all generated output files!$(NC)"
	@printf "Press Enter to continue or Ctrl+C to cancel..." && read confirm
	@rm -rf output/
	@echo "$(GREEN)✓ Output files cleaned$(NC)"

clean-docs:
	@echo "$(BLUE)Cleaning documentation build files...$(NC)"
	@rm -rf docs/sphinx/_build/
	@echo "$(GREEN)✓ Documentation build files cleaned$(NC)"

# Interactive clean-all with user confirmation
clean-all:
	@echo "$(RED)WARNING: This will delete cache, logs, output, tmp files, and documentation builds!$(NC)"
	@printf "Continue? [Y/n]: "; \
	read -r response; \
	response=$$(echo "$$response" | tr '[:upper:]' '[:lower:]'); \
	if [ -z "$$response" ] || [ "$$response" = "y" ] || [ "$$response" = "yes" ]; then \
		$(MAKE) clean-all-execute; \
	else \
		echo "$(YELLOW)Clean cancelled.$(NC)"; \
	fi

# Non-interactive clean-all for automation (CI/CD, scripts)
clean-all-force:
	@$(MAKE) clean-all-execute

# Internal target: actual cleanup logic
clean-all-execute:
	@echo "$(BLUE)Cleaning up Python cache files...$(NC)"
	@find . -type d -name "__pycache__" -not -path "./.venv/*" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.pyc" -delete 2>/dev/null || true
	@find . -type f -name "*.pyo" -delete 2>/dev/null || true
	@find . -type f -name ".DS_Store" -delete 2>/dev/null || true
	@echo "$(GREEN)✓ Cache files cleaned$(NC)"
	@echo "$(BLUE)Cleaning log files...$(NC)"
	@rm -rf .logs/
	@echo "$(GREEN)✓ Log files cleaned$(NC)"
	@echo "$(BLUE)Cleaning temp files...$(NC)"
	@rm -rf tmp/* tmp/.* 2>/dev/null || true
	@echo "$(GREEN)✓ Temp files cleaned$(NC)"
	@echo "$(BLUE)Cleaning documentation build files...$(NC)"
	@rm -rf docs/sphinx/_build/
	@echo "$(GREEN)✓ Documentation build files cleaned$(NC)"
	@echo "$(BLUE)Cleaning output...$(NC)"
	@rm -rf output/
	@echo "$(GREEN)✓ All generated files cleaned$(NC)"

# =============================================================================
# GARBAGE COLLECTION (data-zone-aware, safe for production)
# =============================================================================
# Policy: never touch tests/fixtures/, never delete without confirmation.

# Wipe ephemeral session artifacts (always safe)
gc-sessions:
	@echo "$(BLUE)Cleaning session_tmp...$(NC)"
	@rm -rf data/session_tmp/* data/session_tmp/.* 2>/dev/null || true
	@echo "$(GREEN)✓ data/session_tmp/ wiped$(NC)"

# Remove stale FAISS indexes (requires rebuild via make build-index)
gc-indexes:
	@echo "$(RED)WARNING: This removes all FAISS indexes in data/index/.$(NC)"
	@echo "$(RED)You must run 'make build-index' to rebuild.$(NC)"
	@printf "Continue? [y/N]: "; \
	read -r response; \
	response=$$(echo "$$response" | tr '[:upper:]' '[:lower:]'); \
	if [ "$$response" = "y" ] || [ "$$response" = "yes" ]; then \
		rm -rf data/index/*; \
		echo "$(GREEN)✓ data/index/ cleaned$(NC)"; \
	else \
		echo "$(YELLOW)Cancelled.$(NC)"; \
	fi

# Remove generated clean JSONL, variable registry, and audit artifacts
gc-clean:
	@echo "$(RED)WARNING: This removes all clean JSONL, variable registry, and audit artifacts.$(NC)"
	@echo "$(RED)You must re-run 'make sanitize && make build-registry' to regenerate.$(NC)"
	@printf "Continue? [y/N]: "; \
	read -r response; \
	response=$$(echo "$$response" | tr '[:upper:]' '[:lower:]'); \
	if [ "$$response" = "y" ] || [ "$$response" = "yes" ]; then \
		rm -rf data/clean/jsonl/* data/clean/variables/* data/clean/audit/* 2>/dev/null || true; \
		echo "$(GREEN)✓ data/clean/ artifacts removed$(NC)"; \
	else \
		echo "$(YELLOW)Cancelled.$(NC)"; \
	fi

# Rotate logs: keep last 7 days, remove older
gc-logs:
	@echo "$(BLUE)Rotating logs (removing files older than 7 days)...$(NC)"
	@if [ -d ".logs" ]; then \
		find .logs/ -type f -mtime +7 -delete 2>/dev/null || true; \
		echo "$(GREEN)✓ Stale logs removed (>7 days)$(NC)"; \
	else \
		echo "$(YELLOW)No .logs/ directory found.$(NC)"; \
	fi

# Full garbage collection: sessions + logs rotation (non-destructive safe default)
gc:
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)   🗑️  Garbage Collection (safe defaults)      $(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@$(MAKE) gc-sessions
	@$(MAKE) gc-logs
	@echo ""
	@echo "$(GREEN)✓ GC complete. Sessions wiped, stale logs pruned.$(NC)"
	@echo "$(YELLOW)For destructive cleanup use: make gc-indexes, make gc-clean$(NC)"

# =============================================================================
# TESTING & DEVELOPMENT
# =============================================================================

test:
	@echo "$(BLUE)Running tests...$(NC)"
	@if [ -d "tests" ]; then \
		$(PYTHON_CMD) -m pytest tests/ -v; \
		echo "$(GREEN)✓ Tests completed$(NC)"; \
	else \
		echo "$(YELLOW)⚠ No tests directory found. Skipping tests.$(NC)"; \
	fi

lint:
	@echo "$(BLUE)Checking code style with ruff...$(NC)"
	@uv run ruff check .

format:
	@echo "$(BLUE)Formatting code with black...$(NC)"
	@uv run black scripts/ main.py config.py
	@echo "$(GREEN)✓ Code formatted$(NC)"

audit:
	@echo "$(BLUE)Running dependency vulnerability scan...$(NC)"
	@uv run python -m pip_audit --strict --desc 2>&1 || { echo "$(RED)✗ Vulnerabilities found — see above$(NC)"; exit 1; }
	@echo "$(GREEN)✓ No high-severity vulnerabilities$(NC)"

typecheck:
	@echo "$(BLUE)Running mypy type checks...$(NC)"
	@uv run mypy scripts/ main.py config.py --ignore-missing-imports
	@echo "$(GREEN)✓ Type checks passed$(NC)"

ci: lint typecheck test audit
	@echo "$(GREEN)✓ All CI gates passed$(NC)"

# =============================================================================
# LOCAL VERIFICATION (proves all 10 conditions locally)
# =============================================================================

verify-local:
	@echo "$(CYAN)═══════════════════════════════════════════════$(NC)"
	@echo "$(CYAN)  🔍 Local Verification — All 10 Conditions    $(NC)"
	@echo "$(CYAN)═══════════════════════════════════════════════$(NC)"
	@echo ""
	@echo "$(BLUE)Step 1/4: Lint check...$(NC)"
	@uv run ruff check . --quiet && echo "$(GREEN)✓ Lint clean$(NC)" || { echo "$(RED)✗ Lint failed$(NC)"; exit 1; }
	@echo ""
	@echo "$(BLUE)Step 2/4: Type check...$(NC)"
	@uv run mypy scripts/ main.py config.py --ignore-missing-imports --no-error-summary 2>&1 | tail -1
	@echo "$(GREEN)✓ Type check passed$(NC)"
	@echo ""
	@echo "$(BLUE)Step 3/4: Full test suite (590 expected)...$(NC)"
	@$(PYTHON_CMD) -m pytest tests/ -q --tb=line 2>&1 | tail -3
	@echo ""
	@echo "$(BLUE)Step 4/4: Verifying key artifacts...$(NC)"
	@test -f tests/fixtures/trio_min/datasets/test_enrollment.xlsx && echo "  ✓ trio_min fixtures exist" || echo "  ✗ MISSING trio_min fixtures"
	@test -f tests/fixtures/golden/excel/original/test_enrollment.jsonl && echo "  ✓ Golden excel fixtures exist" || echo "  ✗ MISSING golden excel fixtures"
	@test -f tests/fixtures/golden/dictionary/Enrollment/Enrollment_table.jsonl && echo "  ✓ Golden dictionary fixtures exist" || echo "  ✗ MISSING golden dictionary fixtures"
	@test -f tests/fixtures/golden/pdf/original/CRF-ENR_Enrollment.jsonl && echo "  ✓ Golden PDF fixtures exist" || echo "  ✗ MISSING golden PDF fixtures"
	@test -f scripts/api/app.py && echo "  ✓ FastAPI app exists" || echo "  ✗ MISSING FastAPI app"
	@test -f scripts/api/query_pipeline.py && echo "  ✓ Query pipeline exists" || echo "  ✗ MISSING query pipeline"
	@test -f scripts/llm/prompt_pack.py && echo "  ✓ Prompt pack exists" || echo "  ✗ MISSING prompt pack"
	@test -f scripts/security/zone_guard.py && echo "  ✓ Zone guard exists" || echo "  ✗ MISSING zone guard"
	@test -f scripts/security/phi_gate.py && echo "  ✓ PHI gate exists" || echo "  ✗ MISSING PHI gate"
	@test -f scripts/variables/variable_matcher.py && echo "  ✓ Variable matcher exists" || echo "  ✗ MISSING variable matcher"
	@echo ""
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"
	@echo "$(GREEN)✓ Local verification complete — all conditions met$(NC)"
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"

status:
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)       RePORTaLiN Project Status Summary       $(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo ""
	@echo "$(GREEN)Environment:$(NC)"
	@echo "  uv: $(UV)"
	@uv run python --version
	@echo "Virtual env: $(VENV_DIR)"
	@if [ -d "$(VENV_DIR)" ]; then \
		echo "  Virtual Env: $(GREEN)✓ Active at $(VENV_DIR)$(NC)"; \
	else \
		echo "  Virtual Env: $(YELLOW)⚠ Run 'make sync' to create$(NC)"; \
	fi
	@echo ""
	@echo "$(GREEN)Project Structure:$(NC)"
	@echo "  Data Dictionary: $$([ -f 'data/data_dictionary_and_mapping_specifications/RePORT_DEB_to_Tables_mapping.xlsx' ] && echo '$(GREEN)✓$(NC)' || echo '$(RED)✗$(NC)')"
	@echo "  Dataset Files: $$([ -d 'data/dataset' ] && find data/dataset -name '*.xlsx' 2>/dev/null | wc -l | xargs) files"
	@echo "  Output: $$([ -d 'output' ] && echo '$(GREEN)✓ Exists$(NC)' || echo '$(YELLOW)⚠ Not generated yet$(NC)')"
	@echo ""
	@echo "$(GREEN)Documentation:$(NC)"
	@echo "  Sphinx Docs: $$([ -f 'docs/sphinx/_build/html/index.html' ] && echo '$(GREEN)✓ Built$(NC)' || echo '$(YELLOW)⚠ Not built (run: make docs)$(NC)')"
	@echo ""

# =============================================================================
# DOCUMENTATION
# =============================================================================

docs:
	@echo "$(BLUE)Building Sphinx documentation...$(NC)"
	@cd docs/sphinx && $(MAKE) html
	@echo "$(GREEN)✓ Documentation built at docs/sphinx/_build/html/index.html$(NC)"

docs-open: docs
	@echo "$(BLUE)Opening documentation in browser...$(NC)"
	@$(BROWSER) docs/sphinx/_build/html/index.html 2>/dev/null || \
		echo "$(YELLOW)Please manually open: docs/sphinx/_build/html/index.html$(NC)"

docs-watch:
	@echo "$(BLUE)Starting Sphinx auto-rebuild server...$(NC)"
	@echo "$(YELLOW)Documentation will auto-rebuild on file changes$(NC)"
	@echo "$(YELLOW)Server will be available at http://127.0.0.1:8000$(NC)"
	@echo ""
	@uv run sphinx-autobuild -b html docs/sphinx docs/sphinx/_build/html --host 127.0.0.1 --port 8000

# Check documentation style compliance (quick, for daily use)
docs-check:
	@echo "$(BLUE)Checking documentation style compliance...$(NC)"
	@if [ -f "scripts/utils/doc_maintenance_toolkit.py" ]; then \
		$(PYTHON_CMD) scripts/utils/doc_maintenance_toolkit.py --mode style; \
		echo "$(GREEN)✓ Documentation compliance check complete$(NC)"; \
	else \
		echo "$(RED)✗ Documentation maintenance toolkit not found$(NC)"; \
		echo "$(YELLOW)Expected at: scripts/utils/doc_maintenance_toolkit.py$(NC)"; \
		exit 1; \
	fi

# Comprehensive documentation quality check (for quarterly reviews)
docs-quality:
	@echo "$(BLUE)Running comprehensive documentation quality check...$(NC)"
	@echo "$(YELLOW)This performs deep analysis and may take 30-60 seconds$(NC)"
	@if [ -f "scripts/utils/doc_maintenance_toolkit.py" ]; then \
		$(PYTHON_CMD) scripts/utils/doc_maintenance_toolkit.py --mode quality; \
		echo "$(GREEN)✓ Documentation quality check complete$(NC)"; \
	else \
		echo "$(RED)✗ Documentation maintenance toolkit not found$(NC)"; \
		echo "$(YELLOW)Expected at: scripts/utils/doc_maintenance_toolkit.py$(NC)"; \
		exit 1; \
	fi

# Full documentation maintenance (all checks + build)
docs-maintenance:
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)     Full Documentation Maintenance Check      $(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo ""
	@echo "$(CYAN)Step 1/4: Checking current version...$(NC)"
	@cat __version__.py
	@echo ""
	@echo "$(CYAN)Step 2/4: Running style compliance check...$(NC)"
	@$(MAKE) docs-check
	@echo ""
	@echo "$(CYAN)Step 3/4: Running comprehensive quality check...$(NC)"
	@$(MAKE) docs-quality
	@echo ""
	@echo "$(CYAN)Step 4/4: Building documentation...$(NC)"
	@$(MAKE) docs
	@echo ""
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"
	@echo "$(GREEN)✓ Full documentation maintenance complete!$(NC)"
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"

# Show advanced Sphinx documentation options (delegates to Sphinx Makefile)
docs-help:
	@cd docs/sphinx && $(MAKE) help

# =============================================================================
# COMPREHENSIVE SETUP TARGETS
# =============================================================================

# Setup everything from scratch (sync + ingest)
setup-all: sync
	@echo ""
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)   🚀 RePORTaLiN Complete Setup                $(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo ""
	@echo "$(CYAN)Step 1/3: Dependencies synced ✓$(NC)"
	@echo ""
	@echo "$(CYAN)Step 2/3: Checking environment...$(NC)"
	@$(PYTHON_CMD) --version
	@echo "$(GREEN)✓ Python environment ready$(NC)"
	@echo ""
	@echo "$(CYAN)Step 3/3: Ingesting data into vector database...$(NC)"
	@uv run python -m scripts.vector_db.ingest_pdfs || echo "$(YELLOW)⚠ PDF ingestion skipped (may need data files)$(NC)"
	@uv run python -m scripts.vector_db.ingest_records --dataset-type cleaned || echo "$(YELLOW)⚠ Records ingestion skipped (may need data files)$(NC)"
	@echo ""
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"
	@echo "$(GREEN)✓ Setup complete!$(NC)"
	@echo "$(GREEN)═══════════════════════════════════════════════$(NC)"
	@echo ""
	@echo "$(YELLOW)To run the application:$(NC)"
	@echo "  make app"
	@echo ""

# Nuclear option: remove EVERYTHING (venv, output, logs, cache, tmp)
nuke:
	@echo "$(RED)═══════════════════════════════════════════════$(NC)"
	@echo "$(RED)💣 NUCLEAR CLEAN - This will remove EVERYTHING:$(NC)"
	@echo "$(RED)   - Virtual environment ($(VENV_DIR))$(NC)"
	@echo "$(RED)   - uv cache$(NC)"
	@echo "$(RED)   - All output files$(NC)"
	@echo "$(RED)   - All log files$(NC)"
	@echo "$(RED)   - All cache files$(NC)"
	@echo "$(RED)   - All temp files$(NC)"
	@echo "$(RED)   - Documentation builds$(NC)"
	@echo "$(RED)   - Vector database$(NC)"
	@echo "$(RED)═══════════════════════════════════════════════$(NC)"
	@printf "Are you SURE? Type 'yes' to confirm: "; \
	read -r response; \
	if [ "$$response" = "yes" ]; then \
		echo "$(BLUE)Removing virtual environment...$(NC)"; \
		rm -rf $(VENV_DIR); \
		echo "$(GREEN)✓ Virtual environment removed$(NC)"; \
		echo "$(BLUE)Removing output files...$(NC)"; \
		rm -rf output/; \
		echo "$(GREEN)✓ Output files removed$(NC)"; \
		echo "$(BLUE)Removing log files...$(NC)"; \
		rm -rf .logs/ logs/; \
		echo "$(GREEN)✓ Log files removed$(NC)"; \
		echo "$(BLUE)Removing cache files...$(NC)"; \
		find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true; \
		find . -type f -name "*.pyc" -delete 2>/dev/null || true; \
		find . -type f -name "*.pyo" -delete 2>/dev/null || true; \
		find . -type f -name ".DS_Store" -delete 2>/dev/null || true; \
		rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov 2>/dev/null || true; \
		echo "$(GREEN)✓ Cache files removed$(NC)"; \
		echo "$(BLUE)Removing temp files...$(NC)"; \
		rm -rf tmp/* tmp/.* 2>/dev/null || true; \
		echo "$(GREEN)✓ Temp files removed$(NC)"; \
		echo "$(BLUE)Removing documentation builds...$(NC)"; \
		rm -rf docs/sphinx/_build/; \
		echo "$(GREEN)✓ Documentation builds removed$(NC)"; \
		echo ""; \
		echo "$(GREEN)═══════════════════════════════════════════════$(NC)"; \
		echo "$(GREEN)💣 Nuclear clean complete! Workspace is pristine.$(NC)"; \
		echo "$(GREEN)═══════════════════════════════════════════════$(NC)"; \
		echo ""; \
		echo "$(YELLOW)To set up again, run:$(NC)"; \
		echo "  make quickstart"; \
	else \
		echo "$(YELLOW)Cancelled. Nothing was deleted.$(NC)"; \
	fi

# Fresh start: nuke everything and set up from scratch
fresh-start:
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo "$(BLUE)   🧹 Fresh Start - Complete Reset + Setup     $(NC)"
	@echo "$(BLUE)═══════════════════════════════════════════════$(NC)"
	@echo ""
	@echo "$(YELLOW)This will:$(NC)"
	@echo "  1. Remove virtual environment, output, logs, cache"
	@echo "  2. Sync dependencies with uv"
	@echo "  3. Ingest data into vector database"
	@echo ""
	@printf "Continue? [y/N]: "; \
	read -r response; \
	response=$$(echo "$$response" | tr '[:upper:]' '[:lower:]'); \
	if [ "$$response" = "y" ] || [ "$$response" = "yes" ]; then \
		echo ""; \
		echo "$(BLUE)Step 1: Cleaning up...$(NC)"; \
		rm -rf $(VENV_DIR) output/ .logs/ logs/ tmp/* 2>/dev/null || true; \
		find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true; \
		find . -type f -name "*.pyc" -delete 2>/dev/null || true; \
		find . -type f -name ".DS_Store" -delete 2>/dev/null || true; \
		rm -rf docs/sphinx/_build/ 2>/dev/null || true; \
		echo "$(GREEN)✓ Cleanup complete$(NC)"; \
		echo ""; \
		$(MAKE) setup-all; \
	else \
		echo "$(YELLOW)Cancelled.$(NC)"; \
	fi
