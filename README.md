# RePORTaLiN

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Status](https://img.shields.io/badge/status-beta-blue.svg)](https://github.com/solomonsjoseph/RePORTaLiN-RAG)
[![Documentation](https://img.shields.io/badge/docs-sphinx-blue.svg)](https://solomonsjoseph.github.io/RePORTaLiN/)
[![Privacy-Aware](https://img.shields.io/badge/Privacy-Aware-blue.svg)](https://www.hhs.gov/hipaa/index.html)
[![Multi-Regulation Support](https://img.shields.io/badge/Regulations-14%20Countries-green.svg)](https://gdpr.eu/)

A single-study, privacy-first, local-first RAG system for clinical research data with advanced de-identification and retrieval-augmented generation.

> 📚 **Full documentation**: <https://solomonsjoseph.github.io/RePORTaLiN/>

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Quick Start](#quick-start)
- [Makefile Commands](#makefile-commands)
- [Usage Examples](#usage-examples)
- [Project Structure](#project-structure)
- [Configuration](#configuration)
- [PHI Sanitization](#phi-sanitization)
- [Version Management](#version-management)
- [Troubleshooting](#troubleshooting)
- [Requirements](#requirements)
- [Contributing](#contributing)
- [License](#license)
- [Support](#support)

## Overview

RePORTaLiN (v0.15.0) is a **single-study, privacy-first, local-first** system for one already-existing clinical study. It processes a fixed study under `data/raw/{STUDY_NAME}/` and provides:

- **Data Dictionary Processing** — automated loading and validation of the study data dictionary
- **Data Extraction** — Excel to JSONL conversion with validation
- **PDF Extraction** — annotated PDF forms to structured JSONL
- **De-identification** — advanced PHI/PII detection and pseudonymization with jurisdiction-specific privacy regulations (IN, US)
- **Trio Bundle** — consolidated, clean output packaging for downstream consumption
- **Security** — encryption by default, secure key management, and audit trails

## Key Features

### 🔐 Privacy Compliance
- **2 jurisdictions supported**: IN (DPDPA), US (HIPAA)
- **21 PHI/PII identifier types** detected and de-identified

### 🔒 Security & Performance
- **Encryption by default** with AES-256-GCM symmetric encryption
- **Date drop** -- all clinical dates removed for maximum privacy
- **Audit trails** for compliance and validation
- **PHI gate** enforcement at query boundaries

### 🤖 Agentic RAG
- **ReAct agent** -- autonomous `create_react_agent` with 9 structured-data tools
- **Direct data access** -- no chunking/embedding; tools query structured data directly
- **Privacy-aware prompts** -- disclosure rules baked into the system prompt
- **Sandboxed code execution** -- pandas/scipy/statsmodels/matplotlib in restricted exec
- **Telemetry** -- PHI-masked event logging for observability
- **Multi-provider LLM** -- OpenAI, Anthropic, Google, Ollama via `init_chat_model()`
- **Dual interface** -- CLI (`--chat`) and Streamlit web UI (`--web`)

### 📊 Data Processing
- **Multi-table detection** from complex Excel layouts
- **JSONL output** for efficient streaming
- **Progress tracking** with real-time feedback
- **Duplicate detection** and intelligent column handling
- **Type conversion** with validation and error handling

### 🔧 Robust Configuration
- **Enhanced error handling** — gracefully handles missing directories and files
- **Auto-detection** — automatically finds dataset folders
- **Configuration validation** — built-in validation with clear warning messages
- **Type-safe** — full type hints for better IDE support and code quality
- **Cross-platform** — works on macOS, Linux, and Windows

> 📖 **Learn more**: See the [Full Documentation](https://solomonsjoseph.github.io/RePORTaLiN/) for detailed feature documentation

## Quick Start

### Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) — fast Python package manager

### Installation

```bash
# 1. Install uv (if not already installed)
curl -LsSf https://astral.sh/uv/install.sh | sh

# 2. Clone and navigate
git clone https://github.com/solomonsjoseph/RePORTaLiN-RAG.git
cd RePORTaLiN-RAG

# 3. Set your LLM API key (Anthropic is the default provider)
export ANTHROPIC_API_KEY="sk-ant-..."

# 4. Quick start — sync deps → run full pipeline
make quickstart
```

### Example Output

```
Processing Indo-vap dataset...
✓ Loaded 43 Excel files
✓ Extracted 1,854,110 text fields
✓ Detected 365,620 PHI/PII instances
✓ Created 5,398 unique pseudonyms
✓ Time: ~8 seconds
```

## Makefile Commands

```
Quickstart
  make quickstart          Sync deps → full pipeline
  make debug               Same as quickstart with DEBUG logging

Environment
  make sync                Install / restore all dependencies (uv sync)
  make version             Show version + environment info

Pipeline — full
  make pipeline            Dict → Datasets → Cleanup → PDF → Bundle

Pipeline — individual steps
  make dictionary          Step 0   — Load data dictionary
  make extract-datasets    Step 1+3 — Extract, sanitize, promote datasets
                           Step 1.7 — Dataset cleanup (junk removal, duplicate merge)
  make bundle              Step 2   — Build Trio bundle
  make pdf-extract         Standalone PDF extraction
  make sanitize            Alias for extract-datasets

Quality
  make test                Run pytest suite
  make lint                Ruff check + format
  make typecheck           Run mypy
  make security            Run pip-audit
  make ci                  lint → typecheck → test
  make verify              Local readiness checks

Docs
  make docs                Build Sphinx HTML docs

Maintenance
  make clean               Remove caches, sessions, stale logs
  make nuke                Remove everything (venv, output, indexes)

Modifiers
  VERBOSE=1 make <target>  Enable DEBUG logging
  FORCE=1   make <target>  Force re-run (ignore cache)
```

> **LLM provider** is configured via `config/config.yaml` (`llm.provider`) and
> the corresponding `*_API_KEY` environment variable.

## Usage Examples

### Pipeline Execution

```bash
# Full pipeline (dictionary → datasets → cleanup → PDF → bundle)
make pipeline

# Or run directly via Python:
uv run python main.py --pipeline

# Skip specific steps
uv run python main.py --skip-dictionary
uv run python main.py --skip-datasets

# Process datasets only (extract → sanitize → promote → cleanup)
uv run python main.py --process-datasets

# Verbose mode (DEBUG level with detailed context — shows file:line in logs)
uv run python main.py --verbose
uv run python main.py -v --pipeline

# Get enhanced help
uv run python main.py --help
```

### RAG / Chat

```bash
# Start the interactive RAG chat (CLI)
uv run python main.py --chat

# Launch the Streamlit web UI
uv run python main.py --web

# Chat with verbose logging
uv run python main.py --chat --verbose
```

### Data Flow

```text
raw study files
  data/raw/{STUDY_NAME}/
      ├── datasets/
      ├── annotated_pdfs/
      └── data_dictionary/

        ↓ extract + sanitize + cleanup

processed artifacts
  output/{STUDY_NAME}/
      ├── trio_bundle/         # Consolidated clean outputs
      │   ├── datasets/        # De-identified, deduplicated JSONL
      │   ├── pdf_extractions/ # Structured PDF forms
      │   └── data_dictionary_mappings/
      ├── telemetry/           # Agent event logs
      ├── audit/               # PHI audit reports
      └── keyvault/            # Encrypted mappings

        ↓ agent tools (direct structured-data access)

  Agentic RAG (--chat / --web)
      ReAct agent → 9 tools → structured answers + code execution
```

### Logging & Debugging

The `--verbose` flag provides detailed debugging context with file and line numbers:

```bash
# Standard logging (INFO level)
uv run python main.py
# Log format: 2025-10-22 19:17:11 - reportalin - INFO - Processing data

# Verbose logging (DEBUG level with context)
uv run python main.py --verbose
# Log format: 2025-10-22 19:17:11 - reportalin - DEBUG - [main.py:123] - Processing data
#                                                          ↑ Shows source location
```

**Log file location**: `.logs/reportalin_TIMESTAMP.log`

## Project Structure

```
RePORTaLiN/
├── main.py                          # Main pipeline entry point
├── config.py                        # Centralized configuration
├── config/
│   └── config.yaml                  # Runtime LLM and app settings
├── __version__.py                   # Single source of truth for version (0.15.0)
├── pyproject.toml                   # Python dependencies (managed by uv)
├── Makefile                         # Command centre
├── scripts/                         # Core processing modules
│   ├── __init__.py
│   ├── artifact_versions.py         # Artifact version tracking
│   ├── extraction/                  # Unified extraction package
│   │   ├── __init__.py
│   │   ├── build_variables_reference.py  # Unified variables.json builder
│   │   ├── dataset_cleanup.py       # Post-promotion junk removal + duplicate merge
│   │   ├── dataset_pipeline.py      # Dataset pipeline: extract, sanitize, promote
│   │   ├── dedup.py                 # Deduplication logic
│   │   ├── extract_pdf_data.py      # Annotated PDF to JSONL extraction
│   │   ├── load_dictionary.py       # Data dictionary processor
│   │   └── io/                      # I/O utilities
│   │       ├── clinical_dates.py    # Clinical date parsing
│   │       ├── file_discovery.py    # File discovery
│   │       ├── file_io.py           # File I/O
│   │       └── jsonl_reader.py      # JSONL reader
│   ├── intake/                      # Trio bundle intake
│   │   ├── __init__.py
│   │   └── trio_bundle.py           # Trio bundle builder
│   ├── rag/                         # Agentic RAG system
│   │   ├── __init__.py
│   │   ├── agent_graph.py           # ReAct agent (create_react_agent)
│   │   ├── agent_prompts.py         # System + node prompt templates
│   │   ├── agent_state.py           # TypedDict state definitions
│   │   ├── agent_tools.py           # Zone-guarded tool registry
│   │   ├── cli.py                   # Interactive REPL
│   │   ├── tool_cache.py            # In-memory LRU tool cache
│   │   └── web_ui.py                # Streamlit web interface
│   ├── security/                    # PHI sanitizer, PHI gate, vault
│   │   ├── __init__.py
│   │   ├── phi_gate.py              # PHI gate enforcement
│   │   ├── phi_rules.py             # PHI rules by jurisdiction
│   │   ├── phi_sanitizer.py         # PHI sanitization engine
│   │   ├── phi_vault_cli.py         # Vault CLI
│   │   ├── secure_env.py            # Zone guards
│   │   └── vault.py                 # Encrypted vault
│   └── utils/                       # Utility modules
│       ├── __init__.py
│       ├── logging_system.py        # Centralized logging
│       ├── smart-commit.sh          # Smart commit with version bump
│       ├── step_cache.py            # Step caching for incremental runs
│       └── telemetry.py             # Agent event telemetry
│   ├── vector_db/                   # (reserved — no active modules)
│   │   └── __init__.py
├── tests/                           # Test suite (183 tests)
│   ├── __init__.py
│   ├── conftest.py                  # Shared fixtures + zone-guard patches
│   ├── test_smoke.py                # Smoke tests
│   └── test_*.py                    # Module-level unit tests
├── typings/                         # Custom type stubs for Pyright
├── docs/                            # Documentation
│   ├── plan/                        # Pipeline hardening plans
│   └── sphinx/                      # Sphinx documentation
│       ├── conf.py
│       ├── index.rst
│       ├── user_guide/              # User documentation
│       └── developer_guide/         # Developer documentation
├── data/                            # Raw study data (gitignored)
│   └── raw/{STUDY}/
│       ├── datasets/
│       ├── annotated_pdfs/
│       └── data_dictionary/
└── output/                          # Processed artifacts (gitignored)
    └── {STUDY}/
        ├── trio_bundle/             # Consolidated clean outputs
        ├── audit/                   # PHI audit reports
        └── keyvault/                # Encrypted mappings
```

## Configuration

Primary configuration lives in:

- `config.py` — canonical runtime paths and defaults
- `config/config.yaml` — project-level runtime settings (LLM provider, model, etc.)
- Environment variables — secrets and deployment-specific overrides

Key environment variables:

```bash
ANTHROPIC_API_KEY=       # Anthropic (default provider)
GOOGLE_API_KEY=          # Google Gemini
STUDY_NAME=              # Override auto-detected study name
PHI_JURISDICTION=        # Country code (e.g., IN, US)
LOG_LEVEL=               # Logging level override
LLM_PROVIDER=            # LLM provider (openai, anthropic, google-genai, ollama)
LLM_MODEL=               # LLM model name (e.g., gpt-4o-mini)
```

## PHI Sanitization

PHI sanitization runs as part of the full pipeline (`make pipeline`). It uses the
canonical multi-phase approach in `scripts/security/phi_sanitizer.py`:

- **Phase 1**: File exclusion (skip non-dataset files)
- **Phase 2**: Column drops (remove high-risk columns by pattern)
- **Phase 3**: Sequential tokenization (subject IDs → stable `SUBJ-0001` tokens)
- **Phase 4**: Field-name-aware pseudonymization (authoritative for structured data)
- **Phase 5**: Date drop, age capping (90+), DOB/mortality masking
- **Phase 6**: Regex + optional Presidio sweep for remaining free-text PHI

All rules are defined centrally in `scripts/security/phi_rules.py`.
Mapping artifacts are encrypted via AES-256-GCM and stored under `output/{STUDY}/keyvault/`.

### Security Boundaries

- Raw study files remain under `data/raw/` (never exposed to downstream steps)
- Processed artifacts belong under `output/`
- Encrypted mappings are stored under `output/{STUDY}/keyvault/`
- PHI gate blocks unsafe prompts and unsafe retrieved evidence at query time

## Version Management

RePORTaLiN uses **`__version__.py`** as the single source of truth for version information with intelligent **Conventional Commits** support for automatic semantic versioning.

### Current Version

```bash
make version
# Or
uv run python main.py --version
```

### Automatic Version Bumping

| Commit Message | Version Bump | Example |
|----------------|--------------|---------|
| `fix: ...` | **Patch** | 0.15.0 → 0.15.1 |
| `feat: ...` | **Minor** | 0.15.0 → 0.16.0 |
| `feat!: ...` or `BREAKING CHANGE:` | **Major** | 0.15.0 → 1.0.0 |
| Other (docs, chore, etc.) | **No bump** | 0.15.0 (unchanged) |

**Via Git hooks (automatic):** Commit normally — the post-commit hook analyses the message and bumps the version automatically:

```bash
git commit -m "feat: add user authentication"
# → Automatically bumps version and amends the commit to include __version__.py
```

**Via smart-commit (explicit with preview):**

```bash
./scripts/utils/smart-commit "feat: add user authentication"
```

Both methods detect each other to prevent double-bumping. Use `--no-verify` to skip automatic bumping:

```bash
git commit --no-verify -m "docs: update README"
```

### Manual Version Bumping

```bash
# Edit __version__.py, then:
git add __version__.py && git commit --no-verify -m "chore: bump version to X.Y.Z"
```

### Version Consistency

All modules import version from `__version__.py`:
- `config.py` — Configuration module
- `main.py` — Main CLI entry point
- `scripts/__init__.py` — Scripts package
- `scripts/utils/__init__.py` — Utils package
- `docs/sphinx/conf.py` — Documentation

## Troubleshooting

### Missing Dependencies / `ModuleNotFoundError`

```bash
uv sync
# or
make sync
```

### No Study Detected

Ensure your study data directory exists with the expected structure:

```text
data/raw/{STUDY_NAME}/
    ├── datasets/
    ├── annotated_pdfs/
    └── data_dictionary/
```

### Date Format Warnings

The system handles date ambiguity intelligently with country-specific format priority:

1. **Unambiguous formats first**: ISO 8601 (`YYYY-MM-DD`) always takes priority
2. **Country-specific preference**: For ambiguous dates (e.g., `08/09/2020`)
   - India (`IN`): DD/MM/YYYY → September 8, 2020
   - USA (`US`): MM/DD/YYYY → August 9, 2020
3. **Smart validation**: Rejects impossible formats (e.g., `13/05/2020` can only be DD/MM)

Falls back to `[DATE-HASH]` placeholders only when all parsing attempts fail.

### Permission Denied

Check file permissions and ensure you have read/write access to `data/` and `output/` directories.

### Out of Memory

The pipeline uses efficient streaming for large files. If issues persist:
- Process files in smaller batches
- Increase available RAM

### LLM Provider Errors

Confirm that:
- `llm.provider` in `config/config.yaml` matches your intended provider
- The required API key environment variable is set

## Requirements

### System Requirements
- **Python**: 3.11+
- **Package Manager**: [uv](https://docs.astral.sh/uv/) (required)
- **OS**: macOS, Linux, or Windows
- **Memory**: 4 GB RAM minimum (8 GB+ recommended)
- **Disk**: 1 GB+ free space

### Key Python Dependencies
- `pandas` — data manipulation
- `openpyxl` — Excel handling
- `numpy` — numerical operations
- `cryptography` — encryption
- `presidio-analyzer` / `presidio-anonymizer` — NER-based PHI detection
- `pypdf` / `pdfplumber` — PDF processing
- `tqdm` — progress bars
- `pyyaml` — configuration
- `langchain-core` / `langgraph` — agentic RAG framework

See `pyproject.toml` for the complete list with version constraints.

> 📖 **Installation and setup details**: See [Installation Guide](docs/sphinx/user_guide/installation.rst)

## Documentation

Build docs locally:

```bash
make docs
# Or manually:
cd docs/sphinx && make html
open _build/html/index.html   # macOS
xdg-open _build/html/index.html  # Linux
```

Online: <https://solomonsjoseph.github.io/RePORTaLiN/>

## Contributing

We welcome contributions! To contribute:

1. **Fork** the repository
2. **Create** a feature branch
3. **Make** your changes
4. **Test** thoroughly (`make ci`)
5. **Update** documentation
6. **Submit** a pull request

### Adding PHI Patterns

Add new PHI detection patterns and field rules to `scripts/security/phi_rules.py`.
The sanitizer (`scripts/security/phi_sanitizer.py`) consumes these rules automatically.
See the [Contributing Guide](docs/sphinx/developer_guide/contributing.rst) for details.

## License

This project is licensed under the MIT License — see the LICENSE file for details.

## Support

- **Issues**: [GitHub Issues](https://github.com/solomonsjoseph/RePORTaLiN-RAG/issues)
- **Documentation**: <https://solomonsjoseph.github.io/RePORTaLiN/>
- **Email**: solomon.joseph@rutgers.edu

---

**Version**: 0.15.0 | **Status**: Beta (Active Development — Single-Study Mode)
