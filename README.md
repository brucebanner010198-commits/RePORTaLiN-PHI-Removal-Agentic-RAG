# RePORTaLiN - Report India Clinical Study

[![Python 3.13+](https://img.shields.io/badge/python-3.13+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Status](https://img.shields.io/badge/status-beta-blue.svg)](https://github.com/solomonsjoseph/RePORTaLiN)
[![Documentation](https://img.shields.io/badge/docs-sphinx-blue.svg)](docs/sphinx/)
[![Privacy-Aware](https://img.shields.io/badge/Privacy-Aware-blue.svg)](https://www.hhs.gov/hipaa/index.html)
[![Multi-Regulation Support](https://img.shields.io/badge/Regulations-14%20Countries-green.svg)](https://gdpr.eu/)

A single-study, privacy-first, local-first RAG system for clinical research data with advanced de-identification and retrieval-augmented generation.

> 📚 **For comprehensive documentation, usage guides, and API references, see [Documentation](#documentation)**

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Quick Start](#quick-start)
- [Project Structure](#project-structure)
- [Documentation](#documentation)
- [Troubleshooting](#troubleshooting)
- [Requirements](#requirements)
- [Contributing](#contributing)
- [License](#license)
- [Support](#support)

## Overview

RePORTaLiN is a **single-study, privacy-first, local-first RAG system** for one already-existing clinical study. It processes one fixed study under `data/raw/{STUDY_NAME}/` and provides:

- **Data Dictionary Processing**: Automated loading and validation of the study data dictionary
- **Data Extraction**: Excel to JSONL conversion with validation
- **PDF Extraction**: Annotated PDF forms to structured JSONL
- **De-identification**: Advanced PHI/PII detection and pseudonymization with country-specific privacy regulations
- **Variable Registry**: Provenance-aware variable catalog with rich descriptions, categorical value codes, conditional logic, and source tracking (dictionary / dataset / PDF)
- **Chunking**: Structure-aware chunking for retrieval
- **Pluggable LLM Interface**: User provides the LLM provider; system provides study-specific RAG, grounded retrieval, citations, and deterministic warnings
- **Security**: Encryption by default, secure key management, and audit trails

## Key Features

### 🌍 Multi-Country Privacy Compliance
- **14 countries supported**: US, IN, ID, BR, PH, ZA, EU, GB, CA, AU, KE, NG, GH, UG
- **Regulations**: HIPAA, GDPR, LGPD, DPDPA, POPIA, and more
- **21 PHI/PII identifier types** detected and pseudonymized

### 🔒 Security & Performance
- **Encryption by default** with Fernet symmetric encryption (AES-128)
- **Fast processing**: Optimized for high throughput
- **Date shifting** with temporal relationship preservation
- **Audit trails** for compliance and validation

### 📊 Data Processing
- **Multi-table detection** from complex Excel layouts
- **JSONL output** for efficient streaming
- **Progress tracking** with real-time feedback
- **Duplicate detection** and intelligent column handling
- **Type conversion** with validation and error handling

### 🔍 Document Chunking & Retrieval
- **PDF chunking**: Structure-aware chunking for annotated clinical forms
- **JSONL chunking**: Convert clinical records to natural language for retrieval
- **Dynamic chunking**: Context-aware chunking with automatic document structure detection
- **Batch processing**: Efficient chunking with progress tracking and error recovery
- **FAISS indexing**: ``IndexFlatIP`` similarity search over sentence-transformer embeddings (Phase 10)
- **Evidence retrieval**: FAISS-backed retrieval with PHI gate enforcement (Phase 11)

### 🔧 Robust Configuration
- **Enhanced error handling** - Gracefully handles missing directories and files
- **Auto-detection** - Automatically finds dataset folders
- **Configuration validation** - Built-in validation with clear warning messages
- **Type-safe** - Full type hints for better IDE support and code quality
- **Cross-platform** - Works on macOS, Linux, and Windows
- **Interactive-ready** - Works in Jupyter notebooks and Python REPL

> 📖 **Learn more**: See [Full Documentation](https://solomonsjoseph.github.io/RePORTaLiN/) for detailed feature documentation

## Quick Start

### Installation

**Prerequisites**:
- Python 3.11+ (3.13 recommended)
- [uv](https://docs.astral.sh/uv/) - Fast Python package manager

```bash
# 1. Install uv (if not already installed)
curl -LsSf https://astral.sh/uv/install.sh | sh

# 2. Clone and navigate
git clone https://github.com/solomonsjoseph/RePORTaLiN.git
cd RePORTaLiN

# 3. Set your LLM API key (Anthropic is the default provider)
export ANTHROPIC_API_KEY="sk-ant-..."

# 4. Quick start — sync deps → full pipeline → launch local stack
make quickstart
#    FastAPI  → http://localhost:8000  (API + /docs)
#    Streamlit → http://localhost:8501  (Web UI)
#    Ctrl+C to stop.
```

### All Makefile Commands

```
make quickstart    — Sync deps → full pipeline → launch local stack
make local         — Launch FastAPI + Streamlit (index must exist)

make pipeline      — Extract → Sanitize → Registry → Chunk
make build-index   — Chunk clean JSONL only

make serve         — FastAPI only  (port 8000)
make app           — Streamlit only (port 8501)

make test          — Run pytest suite
make lint          — Ruff check + format
make ci            — lint → typecheck → test
make verify        — Prove all 10 local-readiness conditions
make docs          — Build Sphinx HTML docs

make clean         — Remove caches, sessions, stale logs
make nuke          — Remove everything (venv, output, indexes)
make version       — Show version + environment info

make debug         — quickstart with DEBUG logging
VERBOSE=1 make <target>  — Run any target with --verbose
```

> **LLM provider** is configured via `config/config.yaml` (`llm.provider`) and
> the corresponding `*_API_KEY` environment variable.

#### Document Chunking

Chunk clean-zone JSONL for downstream retrieval:

```bash
# Full pipeline: extract → sanitize → registry → chunk
make pipeline

# Chunk-only step (if clean JSONL already exists)
make build-index
```

**Input:** `output/{study}/trio_bundle/datasets/*.jsonl`
**Output:** Chunks ready for indexing by an external search backend

#### Architecture Overview

```
┌──────────────────┐      ┌──────────────────┐
│  Annotated PDFs  │─────▶│  PDF Chunking    │
└──────────────────┘      └────────┬─────────┘
                                   │
                                   ▼
┌──────────────────┐      ┌──────────────────┐
│  Clean JSONL     │─────▶│  JSONL Chunking  │──▶ Chunks (for external index)
└──────────────────┘      └──────────────────┘
```

#### Requirements

Chunking dependencies are already included in `pyproject.toml`:

```bash
# Dependencies are automatically installed with:
uv sync
```

#### Troubleshooting

**Memory issues with large PDFs:**
- Reduce `CHUNK_SIZE` in `config.py`
- Process PDFs in smaller batches
- Increase available RAM

### Example Output

```
Processing Indo-vap dataset...
✓ Loaded 43 Excel files
✓ Extracted 1,854,110 text fields
✓ Detected 365,620 PHI/PII instances
✓ Created 5,398 unique pseudonyms
✓ Time: ~8 seconds
```

> 📖 **For detailed usage, configuration, and troubleshooting**: See [User Guide](docs/sphinx/user_guide/)

## Project Structure

```
RePORTaLiN/
├── main.py                          # Main pipeline entry point
├── config.py                        # Configuration settings
├── pyproject.toml                   # Python dependencies (managed by uv)
├── scripts/                         # Core processing modules
│   ├── __init__.py
│   ├── extraction/                 # Unified extraction package
│   │   ├── load_dictionary.py     # Data dictionary processor
│   │   ├── extract_dataset.py     # Excel to JSONL extraction
│   │   └── extract_pdf_data.py    # Annotated PDF to JSONL extraction
│   ├── security/                   # PHI sanitizer, PHI gate, zone guard, keyvault
│   ├── variables/                  # Variable registry (JSONL + rich JSON), matcher
│   ├── vector_db/                  # Chunking modules (clean_chunker + PDF)
│   ├── llm/                        # Multi-provider LLM adapters
│   ├── api/                        # FastAPI query pipeline
│   └── utils/                      # Utility modules
│       ├── __init__.py
│       └── logging_system.py       # Centralized logging
├── data/                           # Raw study data ONLY
│   └── raw/                       # Raw Trio files (contains PHI)
│       └── {STUDY}/
│           ├── datasets/          # Excel/CSV source files
│           ├── annotated_pdfs/    # PDF forms
│           └── data_dictionary/   # Field definitions
├── output/                         # ALL processed artifacts (study-scoped)
│   ├── {STUDY}/                   # Study-scoped processed artifacts
│   │   ├── datasets/             # Raw extraction output (original/ + cleaned/)
│   │   ├── pdf_extractions/      # PDF-to-JSONL extraction output
│   │   ├── clean/                # De-identified artifacts
│   │   │   ├── jsonl/            # Sanitized JSONL (datasets, PDFs, dictionary)
│   │   │   ├── audit/            # PHI audit reports
│   │   │   └── variables/        # Variable registry (variables.jsonl + variables.json)
│   │   ├── chunks/               # Chunked JSONL for indexing
│   │   ├── index/                # Search indexes (reserved)
│   │   └── keyvault/             # Encrypted mappings (never in LLM path)
│   ├── session_tmp/              # Ephemeral session data (shared)
│   └── vector_db/                # Shared vector DB backend (reserved)
└── docs/                          # Documentation
    └── sphinx/                    # Sphinx documentation
        ├── conf.py
        ├── index.rst
        ├── user_guide/           # User documentation
        └── developer_guide/      # Developer documentation
```

# Building Documentation Locally

```bash
cd docs/sphinx
make html
open _build/html/index.html  # macOS/Linux: xdg-open, Windows: start
```

## Usage Examples

### Pipeline Execution

```bash
# Full pipeline (extract → sanitize → registry → chunk)
make pipeline

# Or run directly via Python:
uv run python main.py --pipeline

# Skip specific steps
uv run python main.py --skip-dictionary
uv run python main.py --skip-extraction

# Chunk existing clean JSONL only
make build-index

# De-identification (runs as part of the pipeline sanitization step)
uv run python main.py --enable-deidentification --countries US IN ID
uv run python main.py --enable-deidentification --countries ALL

# Verbose mode (DEBUG level with detailed context — shows file:line in logs)
uv run python main.py --verbose
uv run python main.py -v --enable-deidentification --countries IN

# Get enhanced help
uv run python main.py --help  # Shows all available options
```

### Shell Completion (Optional)

Enable tab completion for bash/zsh/fish:

```bash
# For bash (add to ~/.bashrc)
eval "$(register-python-argcomplete main.py)"

# For zsh (add to ~/.zshrc)
autoload -U bashcompinit && bashcompinit
eval "$(register-python-argcomplete main.py)"

# For fish (add to ~/.config/fish/config.fish)
register-python-argcomplete --shell fish main.py | source
```

### Logging & Debugging

**Enhanced Verbose Logging**:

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

**Benefits:**
- **Better debugging**: Trace messages to exact source code location
- **Easier troubleshooting**: Quickly identify where errors occur
- **No performance impact**: Only active when `--verbose` is used

**Log file location**: `.logs/reportalin_TIMESTAMP.log`

### Version Management

RePORTaLiN uses **`__version__.py`** as the single source of truth for version information with intelligent **Conventional Commits** support for automatic semantic versioning.

#### Current Version

```bash
# Show current version
make version
# Or
uv run python main.py --version
```

#### Automatic Version Bumping (Hybrid System)

RePORTaLiN supports **two automatic methods** that work seamlessly together:

| Commit Message | Version Bump | Example |
|----------------|--------------|---------|
| `fix: ...` | **Patch** | 0.3.0 → 0.3.1 |
| `feat: ...` | **Minor** | 0.3.0 → 0.4.0 |
| `feat!: ...` or `BREAKING CHANGE:` | **Major** | 0.3.0 → 1.0.0 |
| Other (docs, chore, etc.) | **No bump** | 0.3.0 (unchanged) |

**Method 1: VS Code Source Control (Fully Automatic)**

Just commit normally from VS Code or command line—version bumps automatically via post-commit hook!

```bash
# In terminal
git commit -m "feat: add user authentication"
# → Automatically bumps to 0.1.0 and includes in commit

# Or use VS Code:
# 1. Stage your changes
# 2. Type: "feat: add user authentication"
# 3. Click Commit
# → Version automatically bumps to 0.1.0 ✓
```

**What happens behind the scenes:**
1. Commit is created with your files
2. Post-commit hook analyzes the message
3. Version is bumped automatically
4. Hook amends the commit to include `__version__.py`
5. Final commit contains both your changes AND the version bump

**Method 2: Smart-Commit (Explicit with Preview)**

Use `smart-commit` when you want to see the version bump before committing:

```bash
./scripts/utils/smart-commit "feat: add user authentication"
```

**Example output:**
```
→ Analyzing commit message...
✓ Version bumped: 0.3.0 → 0.4.0
  Type: minor
✓ Version bumped and staged
[main abc1234] feat: add user authentication
 2 files changed, 10 insertions(+), 2 deletions(-)
```

**Both methods work together perfectly:**
- Post-commit hook detects when smart-commit was used
- No double-bumping or conflicts
- Use whichever method you prefer!

**To disable automatic bumping:**
```bash
git commit --no-verify -m "docs: update README"
# --no-verify skips all git hooks
```

#### Manual Version Bumping

For manual control, edit `__version__.py` directly and commit:

```bash
# Edit the version in __version__.py, then:
git add __version__.py && git commit --no-verify -m "chore: bump version to X.Y.Z"
```

#### Version Consistency

All modules import version from `__version__.py`:
- `config.py` - Configuration module
- `main.py` - Main CLI entry point
- `scripts/__init__.py` - Scripts package
- `scripts/utils/__init__.py` - Utils package
- `docs/sphinx/conf.py` - Documentation

This ensures version consistency across:
- CLI output (`--version` flag)
- Module `__version__` attributes
- Documentation builds
- All import statements

### PHI Sanitization

PHI sanitization runs as part of the full pipeline (`make pipeline`). It uses the
canonical multi-phase approach in `scripts/security/phi_sanitizer.py`:

- **Phase 1**: File exclusion (skip non-dataset files)
- **Phase 2**: Column drops (remove high-risk columns by pattern)
- **Phase 3**: Sequential tokenization (subject IDs → stable `SUBJ-0001` tokens)
- **Phase 4**: Field-name-aware pseudonymization (authoritative for structured data)
- **Phase 5**: Date jittering, age capping, DOB/mortality masking
- **Phase 6**: Regex + optional Presidio sweep for remaining free-text PHI

All rules are defined centrally in `scripts/security/phi_rules.py`.
Mapping artifacts are encrypted via AES-256-GCM and stored under `output/{STUDY}/keyvault/`.

## Troubleshooting

### Common Issues

**Issue**: `ModuleNotFoundError` or package not found errors
**Solution**: Install all required packages: `uv sync` or `make sync`

**Issue**: Date format warnings during processing
**Solution**: The system handles date ambiguity intelligently with country-specific format priority:

**Date Interpretation Strategy:**
1. **Unambiguous formats first**: ISO 8601 (YYYY-MM-DD) always takes priority
2. **Country-specific preference**: For ambiguous dates (e.g., 08/09/2020, 12/12/2012)
   - India (IN): Interprets as DD/MM/YYYY → "08/09/2020" = September 8, 2020
   - USA (US): Interprets as MM/DD/YYYY → "08/09/2020" = August 9, 2020
3. **Smart validation**: Rejects impossible formats
   - "13/05/2020" can only be DD/MM (no 13th month)
   - "05/25/2020" can only be MM/DD (no 25th month)

**Consistency Guarantee**: All dates from the same country use the same interpretation rules.

**Supported formats**: ISO 8601, slash/hyphen/dot-separated (DD/MM or MM/DD based on country)

**Format preservation**: Original date format is preserved after shifting (e.g., if input is "DD/MM/YYYY", output is also "DD/MM/YYYY")

Falls back to [DATE-HASH] placeholders only when all format parsing attempts fail.

**Issue**: Permission denied when accessing files
**Solution**: Check file permissions and ensure you have read/write access to input/output directories.

**Issue**: Out of memory errors with large datasets
**Solution**: The pipeline uses efficient streaming for large files. If issues persist, process files in smaller batches or increase available RAM.

## Requirements

### System Requirements
- **Python**: 3.11+ (3.13 recommended)
- **Package Manager**: [uv](https://docs.astral.sh/uv/) (required)
- **OS**: macOS, Linux, or Windows
- **Memory**: 4GB RAM minimum (8GB+ recommended)
- **Disk**: 1GB+ free space

### Key Python Dependencies
- `pandas` (>=2.0.0) - Data manipulation
- `openpyxl` (>=3.1.0) - Excel handling
- `numpy` (>=2.0.0) - Numerical operations
- `tqdm` (>=4.66.0) - Progress bars
- `cryptography` (>=41.0.0) - Encryption
- `streamlit` (>=1.32.0) - Web interface

See `pyproject.toml` for complete list with version constraints.

> 📖 **Installation and setup details**: See [Installation Guide](docs/sphinx/user_guide/installation.rst)

## Contributing

We welcome contributions! To contribute:

1. **Fork** the repository
2. **Create** a feature branch
3. **Make** your changes
4. **Test** thoroughly
5. **Update** documentation
6. **Submit** a pull request

> 📖 **Detailed contributing guidelines**: See [Contributing Guide](docs/sphinx/developer_guide/contributing.rst)

### Quick: Adding PHI Patterns

Add new PHI detection patterns and field rules to `scripts/security/phi_rules.py`.
The sanitizer (`scripts/security/phi_sanitizer.py`) consumes these rules automatically.
See the [Contributing Guide](docs/sphinx/developer_guide/contributing.rst) for details.

## License

This project is licensed under the MIT License - see the LICENSE file for details.

## Support

- **Issues**: [GitHub Issues](https://github.com/solomonsjoseph/RePORTaLiN/issues)
- **Documentation**: `docs/sphinx/` directory
- **Email**: [solomon.joseph@rutgers.edu]

---

**Version**: See `__version__.py` | **Status**: Beta (Active Development — Single-Study Mode)

**Latest Updates**:

- **Single-Study Mode**: Architecture aligned to one fixed study under `data/raw/{STUDY_NAME}/`
- **Pluggable LLM**: User provides the LLM; system provides study-specific RAG and grounded retrieval
- **Upload flow removed**: Multi-study support, upload, merge/skip deferred to Phase 14 (future)
- **De-identification**: Country-specific privacy compliance (14 countries)
- **Pipeline**: Complete end-to-end workflow with error recovery

This project is part of the RePORTaLiN (Report India Clinical Study) consortium.

# RePORTaLiN

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Status](https://img.shields.io/badge/status-beta-blue.svg)](https://github.com/solomonsjoseph/RePORTaLiN)

A single-study, privacy-first, local-first RAG system for clinical research data.

RePORTaLiN is built for one already-existing study under `data/raw/{STUDY_NAME}/`. It extracts study artifacts, sanitizes PHI, builds a deterministic variable registry, chunks clean evidence, builds a FAISS index, and serves grounded question answering through FastAPI and Streamlit.

## What it does

- Loads one study from `data/raw/{STUDY_NAME}/`
- Extracts tabular datasets, study PDFs, and dictionary mappings
- Sanitizes sensitive dataset output before any retrieval/indexing step
- Writes processed artifacts under `output/{STUDY_NAME}/...`
- Builds a provenance-aware variable registry (JSONL + rich JSON)
- Chunks clean evidence and builds a study-scoped FAISS index
- Serves retrieval-backed answers through API and UI

## Current runtime scope

- **Mode:** single-study only
- **Deployment style:** local-first
- **LLM providers:** OpenAI, Anthropic, Google, Ollama, LlamaCpp
- **PHI jurisdiction support in the active runtime:** India (`IN`) and United States (`US`)
- **Security model:** privacy-first with encrypted keyvault mappings and audit output

## Quick start

### Prerequisites

- Python 3.11+
- `uv`

### Install and run

```bash
# Install uv if needed
curl -LsSf https://astral.sh/uv/install.sh | sh

# Clone the repository
git clone https://github.com/solomonsjoseph/RePORTaLiN.git
cd RePORTaLiN

# Sync dependencies
uv sync

# Configure your provider in config/config.yaml or environment variables
# Example:
# export OPENAI_API_KEY="..."

# Run the full local stack
make quickstart
```

Expected local endpoints:

- FastAPI: `http://localhost:8000`
- FastAPI docs: `http://localhost:8000/docs`
- Streamlit: `http://localhost:8501`

## Core commands

```bash
make quickstart    # Sync deps -> pipeline -> index -> API + UI
make local         # Launch FastAPI + Streamlit

make pipeline      # Extract -> sanitize -> registry -> chunk
make build-index   # Build FAISS index from clean chunks

make serve         # FastAPI only
make app           # Streamlit only

make test          # Pytest suite
make lint          # Ruff check + format
make ci            # lint -> typecheck -> test
make verify        # Local readiness checks
make docs          # Build Sphinx docs

make clean         # Remove caches, sessions, stale logs
make nuke          # Remove venv, outputs, indexes
make version       # Show version + environment info
```

## Data flow

```text
raw study files
  data/raw/{STUDY_NAME}/
      ├── datasets/
      ├── annotated_pdfs/
      └── data_dictionary/

        ↓ extract

sensitive extraction workspace
  output/{STUDY_NAME}/datasets/

        ↓ sanitize

clean study artifacts
  output/{STUDY_NAME}/clean/
      ├── jsonl/
      │   ├── datasets/cleaned/
      │   ├── data_dictionary_mappings/
      │   ├── pdf_extractions/
      │   └── trio_bundle/
      ├── audit/
      └── variables/

        ↓ chunk + index

retrieval artifacts
  output/{STUDY_NAME}/chunks/
  output/{STUDY_NAME}/index/
```

## Project structure

```text
RePORTaLiN/
├── main.py
├── config.py
├── config/
│   └── config.yaml
├── __version__.py
├── scripts/
│   ├── __init__.py
│   ├── artifact_versions.py
│   ├── extraction/
│   │   ├── extract_dataset.py
│   │   ├── extract_pdf_data.py
│   │   └── load_dictionary.py
│   ├── security/
│   ├── variables/
│   ├── vector_db/
│   ├── rag/
│   ├── llm/
│   ├── api/
│   └── utils/
├── app/
│   ├── main.py
│   ├── components/
│   └── pages/
├── data/
│   └── raw/
├── output/
├── tests/
└── docs/
    └── sphinx/
```

## Configuration

Primary configuration lives in:

- `config.py` for canonical runtime paths and defaults
- `config/config.yaml` for project-level runtime settings
- environment variables for secrets and deployment-specific overrides

Important environment variables include:

```bash
LLM_PROVIDER=
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
GOOGLE_API_KEY=
OLLAMA_BASE_URL=
GGUF_MODEL_PATH=
STUDY_NAME=
PHI_JURISDICTION=
LOG_LEVEL=
```

See `.env.example` for the supported override surface.

## Security boundaries

- Raw study files remain under `data/raw/`
- Processed artifacts belong under `output/`
- Clean retrieval/indexing input comes only from the clean zone
- Encrypted mappings are stored under `output/{STUDY_NAME}/keyvault/`
- Query-time PHI gate blocks unsafe prompts and unsafe retrieved evidence

## Testing

```bash
make test
```

Tests cover:

- extraction
- sanitization
- keyvault and zone guards
- variable registry and matching
- evidence retrieval and query pipeline
- FastAPI endpoints
- Streamlit session/UI structure

## Documentation

Build docs locally:

```bash
cd docs/sphinx
make html
```

Open:

- macOS: `open _build/html/index.html`
- Linux: `xdg-open _build/html/index.html`
- Windows: `start _build/html/index.html`

## Troubleshooting

### Missing dependencies

```bash
uv sync
```

### No study detected

Ensure this exists:

```text
data/raw/{STUDY_NAME}/
    datasets/
    annotated_pdfs/
    data_dictionary/
```

### Index missing

Run:

```bash
make pipeline
make build-index
```

### Provider errors

Confirm that:

- `llm.provider` in `config/config.yaml` matches your intended provider
- the required API key or local model path is set

## Versioning

The canonical repository version lives in `__version__.py`.

```bash
make version
```

## License

MIT. See `LICENSE`.

## Support

- Issues: `https://github.com/solomonsjoseph/RePORTaLiN/issues`
- Docs: `docs/sphinx/`
