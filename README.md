# RePORTaLiN - Report India Clinical Study

[![Python 3.13+](https://img.shields.io/badge/python-3.13+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Status](https://img.shields.io/badge/status-beta-blue.svg)](https://github.com/yourusername/RePORTaLiN)
[![Documentation](https://img.shields.io/badge/docs-sphinx-blue.svg)](docs/sphinx/)
[![Privacy-Aware](https://img.shields.io/badge/Privacy-Aware-blue.svg)](https://www.hhs.gov/hipaa/index.html)
[![Multi-Regulation Support](https://img.shields.io/badge/Regulations-14%20Countries-green.svg)](https://gdpr.eu/)

A robust data processing pipeline for clinical research data with advanced de-identification and privacy compliance features.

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

RePORTaLiN is a comprehensive data processing system designed for handling sensitive clinical research data. It provides:

- **Data Dictionary Processing**: Automated loading and validation of study data dictionaries
- **Data Extraction**: Excel to JSONL conversion with validation
- **De-identification**: Advanced PHI/PII detection and pseudonymization with country-specific privacy regulations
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

### 🔍 Vector Database & Semantic Search
- **FAISS indexing**: Build local vector index from clean-zone JSONL
- **PDF chunking**: Structure-aware chunking for annotated clinical forms
- **JSONL chunking**: Convert clinical records to natural language for semantic search
- **Dynamic chunking**: Context-aware chunking with automatic document structure detection
- **BAAI/bge-m3 embeddings**: 1024-dim multilingual embeddings for clinical text
- **Batch processing**: Efficient indexing with progress tracking and error recovery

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

make pipeline      — Extract → Sanitize → Registry → FAISS index
make build-index   — Rebuild FAISS index only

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
>
> **Embedding model**: The FAISS index uses `BAAI/bge-m3` (1024-dim) by default.
> Rebuild after changing: `make nuke && make quickstart`

> ⚠️ **Embedding Model Note**: The pre-built index shipped with the repo was
> created with `all-MiniLM-L6-v2` (384-dim, 256-token limit). The system
> auto-detects this at query time so searches still work, but retrieval quality
> is **significantly better** with `BAAI/bge-m3` (1024-dim, 8192-token context,
> multilingual). Rebuild for production use:
>
> ```bash
> make nuke && make quickstart
> ```

#### FAISS Indexing

Build a FAISS index from clean-zone JSONL (the only supported indexing path):

```bash
# Full pipeline: extract → sanitize → registry → index
make pipeline

# Index-only step (if clean JSONL already exists)
make build-index
```

**Input:** `output/clean/jsonl/{study}/datasets/cleaned/*.jsonl`
**Output:** `output/index/{study}/`

#### Architecture Overview

```
┌──────────────────┐      ┌──────────────────┐
│  Annotated PDFs  │─────▶│  PDF Chunking    │
└──────────────────┘      └────────┬─────────┘
                                   │
                                   ▼
                          ┌──────────────────┐
                          │   Embeddings     │
                          │  (BAAI/bge-m3)   │
                          └────────┬─────────┘
                                   │
                                   ▼
┌──────────────────┐      ┌──────────────────┐
│  Clean JSONL     │─────▶│  JSONL Chunking  │──▶ FAISS Index
└──────────────────┘      └──────────────────┘
```

#### Requirements

The vector database requires these additional dependencies (already included in `pyproject.toml`):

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
│   ├── load_dictionary.py          # Data dictionary processor
│   ├── extract_data.py             # Excel to JSONL extraction
│   └── utils/                      # Utility modules
│       ├── __init__.py
│       ├── country_regulations.py  # Country-specific privacy rules
│       ├── deidentify.py          # De-identification engine
│       └── logging.py              # Logging utilities
├── data/                           # Raw study data ONLY
│   └── raw/                       # Raw Trio files (contains PHI)
│       └── {STUDY}/
│           ├── datasets/          # Excel/CSV source files
│           ├── annotated_pdfs/    # PDF forms
│           └── data_dictionary/   # Field definitions
├── output/                         # ALL processed artifacts
│   ├── clean/                     # De-identified JSONL + audit + variables
│   ├── index/                     # FAISS indexes
│   ├── keyvault/                  # Encrypted mappings
│   ├── data_dictionary_mappings/  # Processed dictionaries
│   ├── {STUDY}/                   # Extracted JSONL records
│   └── vector_db/                 # FAISS + BM25 storage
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
# Full pipeline (extract → sanitize → registry → FAISS index)
make pipeline

# Or run directly via Python:
uv run python main.py --pipeline

# Skip specific steps
uv run python main.py --skip-dictionary
uv run python main.py --skip-extraction

# Rebuild FAISS index only (from existing clean JSONL)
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

### De-identification Module

De-identification runs as part of the full pipeline (`make pipeline`). For standalone use:

```bash
# List supported countries
uv run python -m scripts.deidentify --list-countries

# Direct de-identification
uv run python -m scripts.deidentify \
  --countries IN US \
  --input-dir output/dataset/Indo-vap/cleaned \
  --output-dir output/deidentified/Indo-vap
```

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
- `faiss-cpu` (>=1.8.0) - Vector search
- `sentence-transformers` (>=3.0.0) - Embeddings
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

### Quick: Adding a New Country

Edit `scripts/utils/country_regulations.py` to add country-specific regulations. See the [Extending Guide](docs/sphinx/developer_guide/extending.rst) for details.

## License

This project is licensed under the MIT License - see the LICENSE file for details.

## Support

- **Issues**: [GitHub Issues](https://github.com/solomonsjoseph/RePORTaLiN/issues)
- **Documentation**: `docs/sphinx/` directory
- **Email**: [solomon.joseph@rutgers.edu]

---

**Version**: See `__version__.py` | **Status**: Beta (Active Development)

**Latest Updates**:

- **Documentation Enhancement**: Complete Sphinx documentation audit and version alignment
- **Version Management**: Hybrid version management system with conventional commits
- **Public API**: Explicit ``__all__`` exports across all modules
- **Type Safety**: Complete type annotations and validation
- **Configuration**: Enhanced validation and error handling utilities
- **De-identification**: Country-specific privacy compliance (14 countries)
- **Logging**: Thread-safe, optimized logging with verbose mode
- **Pipeline**: Complete end-to-end workflow with error recovery
- See [Changelog](docs/sphinx/changelog.rst) for complete version history

**Previous Updates**:
- v0.2.0: Hybrid version management system implementation
- Enhanced modules with explicit public APIs and comprehensive documentation
- Security enhancements and country-specific privacy compliance
- Performance optimizations and type safety improvements

This project is part of the RePORTaLiN (Report India Clinical Study) consortium.
