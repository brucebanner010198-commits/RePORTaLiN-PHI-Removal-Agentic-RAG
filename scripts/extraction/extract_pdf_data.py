#!/usr/bin/env python3
"""Extract annotated study PDFs into structured variable JSON.

This is the canonical PDF extraction module for the single-study, local-first
RePORTaLiN pipeline.  It reads annotated clinical research PDFs from
``data/raw/{STUDY_NAME}/annotated_pdfs/`` and produces:

**Per-form variable JSON** — one ``{stem}_variables.json`` per PDF containing
the complete structured extraction (form_name, variables, sections, etc.).
These live in ``output/{STUDY_NAME}/trio_bundle/pdf_extractions/``.

.. note::

   This module writes **only** JSON files.  The flat per-variable JSONL that
   downstream consumers (Trio bundle, variable registry, clean chunker) need
   is produced by :func:`json_to_jsonl_bridge`, which can be invoked
   separately after extraction (or after any manual edits to the JSONs).

The extraction uses an LLM with native PDF/document understanding support.
Currently Anthropic Claude is the default provider; however the system is
designed to be model-agnostic — Google Gemini (latest) or open-source models
such as LLaMA 3 (70B+) hosted on HPC / internal infrastructure can also be
used when they support document/vision input.  See ``config/config.yaml``
``llm`` section for provider selection.

The LLM reads the actual PDF visually (no pdfplumber/pypdf text extraction),
producing highly accurate variable definitions including:
- Variable abbreviations exactly as printed on the form
- Complete question/field descriptions
- All categorical response options with codes
- Conditional logic and dependencies between fields
- Section groupings with context

Credentials are resolved from the project's existing LLM configuration system:
``config/config.yaml`` anthropic section + ``ANTHROPIC_API_KEY`` env var.

Architecture:
    Annotated PDFs → Anthropic Claude (PDF document) → Structured JSON
         ↓                    ↓                            ↓
    data/raw/{STUDY}/    Visual comprehension     {stem}_variables.json
    annotated_pdfs/      of form layout,          (rich structured)
                         questions, codes,
                         conditional logic

    Downstream bridge (optional, on-demand):
    {stem}_variables.json  →  json_to_jsonl_bridge()  →  {stem}.jsonl

Output JSON schema (per-form):
    {
      "form_name": str,
      "source_pdf": str,
      "version": str,
      "summary": str,
      "variables": {
        "ABBREVIATION": {
          "description": str,
          "values": {"code": "label", ...} | null,
          "depends_on": str | null,
          "condition": str | null,
          "section_context": str | null
        }
      },
      "sections": {
        "SECTION_NAME": {
          "context": str,
          "variables": [str, ...]
        }
      }
    }

Dependencies:
    - anthropic SDK (already a project dependency)
    - scripts.llm.llm_client: for config/credential resolution
    - scripts.extraction.io: atomic file writing
    - scripts.utils.logging_system: centralized logging
    - config: ANNOTATED_PDFS_DIR, PDF_EXTRACTIONS_DIR, STUDY_NAME

Typical usage:
    >>> from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl
    >>> result = extract_pdfs_to_jsonl()
    >>> print(f"Extracted {result['variables_extracted']} vars from {result['files_created']} PDFs")

    # Convert extracted JSONs → JSONL for downstream pipeline
    >>> from scripts.extraction.extract_pdf_data import json_to_jsonl_bridge
    >>> json_to_jsonl_bridge()

    $ python -m scripts.extraction.extract_pdf_data
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import config
from scripts.extraction.dedup import (
    clean_cross_form_duplicates,
)
from scripts.extraction.io import FILE_ENCODING, atomic_write_json
from scripts.utils import logging_system as log

vlog = log.get_verbose_logger()

# ============================================================================
# Constants
# ============================================================================

PDF_PATTERN: str = "*.pdf"
MODULE_LOGGER: str = "scripts.extraction.extract_pdf_data"
JSON_VARIABLES_SUFFIX: str = "_variables.json"

NAMED_TEMP_PREFIX: str = config.TEMP_PREFIX_PDF

RESULT_FILES_FOUND: str = "files_found"
RESULT_FILES_CREATED: str = "files_created"
RESULT_FILES_SKIPPED: str = "files_skipped"
RESULT_TOTAL_CHUNKS: str = "total_chunks"
RESULT_DUPLICATES_CLEANED: str = "duplicates_cleaned"
RESULT_ERRORS: str = "errors"
RESULT_PROCESSING_TIME: str = "processing_time"

# Default extraction model — from centralized config.
DEFAULT_PDF_MODEL: str = config.PDF_EXTRACTION_MODEL

# Rate-limit pause between consecutive PDF extractions (seconds)
INTER_PDF_DELAY: float = config.PDF_EXTRACTION_INTER_DELAY

__all__ = [
    "extract_pdfs_to_jsonl",
    "process_single_pdf",
    "json_to_jsonl_bridge",
    "variables_json_to_jsonl_records",
]


# ============================================================================
# System prompt — exact replica of the proven extraction prompt
# ============================================================================

PDF_EXTRACTION_SYSTEM_PROMPT: str = (
    "You are an expert clinical data analyst who extracts variable definitions from clinical research case report forms.\n"
    " \n"
    "Your task: given a form (as a PDF), produce a complete JSON dictionary that "
    "maps every field on the form to a structured variable definition.\n"
    " \n"
    "## Output format\n"
    " \n"
    "Return ONLY valid JSON (no markdown fences, no commentary) with this schema:\n"
    " \n"
    "{\n"
    '  "form_name": "Human-readable form title (e.g. Form 1A - Index Case Screening)",\n'
    '  "source_pdf": "the original PDF filename for traceability",\n'
    '  "version": "use the version number = v1.0",\n'
    '  "summary": "a brief high-level description of the form\'s purpose and content",\n'
    '  "variables": {\n'
    '    "ABBREVIATION": {\n'
    '        "description": "Full question or field text as written on the form",\n'
    '        "values": {\n'
    '            "1": "label",\n'
    '            "2": "label", // increase this list as needed for all categorical options\n'
    "        },  // only for categorical; null otherwise\n"
    '        "depends_on": "PARENT_ABBREVIATION or null",\n'
    '        "condition": "Human-readable activation condition, or null", \n'
    '        "section_context": "Full instruction text or description for the section containing this variable, if applicable",\n'
    "    }\n"
    "  },\n"
    '  "sections": {\n'
    '    "SECTION_NAME": {\n'
    '      "context": "Full instruction text or description for this specific section containing this variable, if applicable",\n'
    '      "variables": ["ABBREV1", "ABBREV2"] // list of variable abbreviations that belong to this section, if applicable\n'
    "    }\n"
    "  }\n"
    "}\n"
    "\n"
    "# Rules and tips:\n"
    "\n"
    "1. Extract variable abbreviations EXACTLY as printed on the form. Do not modify or create new abbreviations.\n"
    "\n"
    "2. For categorical variables (e.g. checkboxes, yes or no), extract ALL response options and their codes/labels directly from the FORM.\n"
    "\n"
    "3. Capture conditional logic: if a field only appears when another field has a specific value, note this in \"depends_on\" and \"condition\".\n"
    "\n"
    "4. Be thorough: capture every single field on the form.\n"
    "\n"
    "5. DONOT wraps the JSON in markdown code block\n"
)

PDF_EXTRACTION_USER_PROMPT: str = (
    "I'm providing a clinical research form (CRF) as a PDF.\n\n"
    "Please extract all variables from this form and return them in the specified JSON format. "
    "Be thorough — capture every single field, including:\n"
    "- All variable abbreviations exactly as printed on the form\n"
    "- Complete question/field descriptions\n"
    "- All categorical response options with their codes\n"
    "- Any conditional logic or dependencies between fields\n"
    "- Section groupings and their context"
)


# ============================================================================
# Anthropic client initialization (uses existing config system)
# ============================================================================


def _get_anthropic_client() -> Any:
    """Build an Anthropic client using the project's config system.

    Resolution order:
    1. ANTHROPIC_API_KEY env var
    2. config/config.yaml → llm.anthropic.api_key
    3. config.py → config.ANTHROPIC_API_KEY

    Raises:
        ImportError: If anthropic SDK is not installed.
        ValueError: If no API key is found.
    """
    try:
        import anthropic
    except ImportError as exc:
        raise ImportError(
            "anthropic package required for PDF extraction: pip install anthropic"
        ) from exc

    # Try env var first (highest priority)
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")

    # Fall back to config.yaml
    if not api_key:
        try:
            from scripts.llm.llm_client import load_llm_config

            cfg = load_llm_config()
            if str(cfg.get("provider", "")) == "anthropic":
                api_key = str(cfg.get("api_key", ""))
        except Exception:
            pass

    # Fall back to config.py
    if not api_key:
        api_key = getattr(config, "ANTHROPIC_API_KEY", "") or ""

    if not api_key:
        raise ValueError(
            "ANTHROPIC_API_KEY required for PDF extraction. "
            "Set via env var, config/config.yaml anthropic section, or config.py."
        )

    return anthropic.Anthropic(api_key=api_key)


def _get_pdf_model() -> str:
    """Resolve the model to use for PDF extraction.

    Resolution: ANTHROPIC_PDF_MODEL env var > config.yaml anthropic.model > default.
    """
    env_model = os.environ.get("ANTHROPIC_PDF_MODEL", "")
    if env_model:
        return env_model

    try:
        from scripts.llm.llm_client import load_llm_config

        cfg = load_llm_config()
        # Only use config model if provider is anthropic
        if str(cfg.get("provider", "")) == "anthropic":
            model = str(cfg.get("model", ""))
            if model:
                return model
    except Exception:
        pass

    return DEFAULT_PDF_MODEL


# ============================================================================
# Core extraction — sends PDF to Claude and parses structured JSON response
# ============================================================================


def _extract_variables_from_pdf(
    client: Any,
    pdf_path: Path,
    model: str,
) -> dict[str, Any]:
    """Send a PDF to Claude and extract structured variable definitions.

    Uses Anthropic's native PDF document support — the model reads the PDF
    visually, understanding two-column layouts, conditional logic, section
    boundaries, and form structure.

    Args:
        client: Initialized Anthropic client.
        pdf_path: Path to the annotated PDF.
        model: Anthropic model identifier.

    Returns:
        Parsed JSON dict with form_name, source_pdf, version, summary,
        variables, and sections.

    Raises:
        json.JSONDecodeError: If the model response is not valid JSON.
        anthropic.APIError: If the API call fails.
    """
    # Read and encode PDF
    with open(pdf_path, "rb") as f:
        pdf_data = base64.standard_b64encode(f.read()).decode("utf-8")

    # Stream the response for large forms
    full_response = ""
    with client.messages.stream(
        model=model,
        max_tokens=config.PDF_EXTRACTION_MAX_TOKENS,
        system=PDF_EXTRACTION_SYSTEM_PROMPT,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "document",
                        "source": {
                            "type": "base64",
                            "media_type": "application/pdf",
                            "data": pdf_data,
                        },
                    },
                    {
                        "type": "text",
                        "text": PDF_EXTRACTION_USER_PROMPT,
                    },
                ],
            }
        ],
    ) as stream:
        for text in stream.text_stream:
            full_response += text

    # Parse response — strip markdown fences if the model wrapped anyway
    json_str = re.sub(r"^```json\s*|\s*```$", "", full_response.strip())
    parsed = json.loads(json_str)

    # Log token usage
    final_message = stream.get_final_message()
    usage = getattr(final_message, "usage", None)
    if usage:
        input_tokens = getattr(usage, "input_tokens", 0)
        output_tokens = getattr(usage, "output_tokens", 0)
        log.debug(
            "PDF extraction tokens for %s: input=%s, output=%s",
            pdf_path.name,
            f"{input_tokens:,}",
            f"{output_tokens:,}",
        )

    # Warn if max_tokens was hit
    if getattr(final_message, "stop_reason", "") == "max_tokens":
        log.warning(
            "Max tokens reached for %s — extraction may be truncated", pdf_path.name
        )

    return parsed


# ============================================================================
# JSON → JSONL bridge (structured JSON → flat downstream-compatible JSONL)
# ============================================================================


def _estimate_token_count(text: str) -> int:
    """Approximate token count via whitespace splitting."""
    return len(text.split())


def variables_json_to_jsonl_records(
    variables_json: dict[str, Any],
    source_filename: str,
) -> list[dict[str, Any]]:
    """Convert a structured variables JSON into flat JSONL records.

    Each variable becomes one JSONL record compatible with the downstream
    trio bundle, clean chunker, and variable registry.

    The text field is constructed as a rich natural-language representation
    of the variable that is semantically meaningful to embedding models
    and the RAG retrieval pipeline.
    """
    form_name = variables_json.get("form_name", "")
    version = variables_json.get("version", "")
    summary = variables_json.get("summary", "")
    variables = variables_json.get("variables", {})
    sections = variables_json.get("sections", {})

    # Detect form_code from form_name (e.g. "Form 1A - Index Case Screening" → "1A")
    form_code = ""
    form_code_match = re.match(r"Form\s+(\S+)", form_name)
    if form_code_match:
        form_code = form_code_match.group(1).rstrip(" -–—")

    # Detect form_title (everything after the form code marker)
    form_title = form_name
    title_match = re.match(r"Form\s+\S+\s*[-–—]\s*(.+)", form_name)
    if title_match:
        form_title = title_match.group(1).strip()

    # Build a reverse lookup: variable → section name
    var_to_section: dict[str, str] = {}
    for section_name, section_data in sections.items():
        for var_abbr in section_data.get("variables", []):
            var_to_section[var_abbr] = section_name

    records: list[dict[str, Any]] = []

    # Record 0: Form-level summary record
    summary_text_parts = [f"Form {form_code}: {form_title}." if form_code else form_name + "."]
    if version:
        summary_text_parts.append(f"Version: {version}.")
    if summary:
        summary_text_parts.append(summary)
    summary_text_parts.append(
        f"This form contains {len(variables)} variables across {len(sections)} sections."
    )

    # List all sections with their variables
    for section_name, section_data in sections.items():
        sec_ctx = section_data.get("context", "")
        sec_vars = section_data.get("variables", [])
        sec_line = f"Section {section_name}: {sec_ctx}" if sec_ctx else f"Section {section_name}"
        if sec_vars:
            sec_line += f" Variables: {', '.join(sec_vars)}."
        summary_text_parts.append(sec_line)

    summary_text = " ".join(summary_text_parts)

    records.append(
        {
            "source": source_filename,
            "form_code": form_code or None,
            "form_title": form_title or None,
            "chunk_index": 0,
            "page_number": 1,
            "section_title": "Form Summary",
            "text": summary_text,
            "token_count": _estimate_token_count(summary_text),
            "chunk_strategy": "llm_form_summary",
            "folder_path": ".",
            "annotations": [],
            "metadata": {
                "source_type": "pdf",
                "filename": source_filename,
                "version": version,
                "extraction_method": "anthropic_document",
            },
        }
    )

    # One record per variable
    for chunk_idx, (var_abbr, var_data) in enumerate(variables.items(), start=1):
        description = var_data.get("description", "")
        values = var_data.get("values")
        depends_on = var_data.get("depends_on")
        condition = var_data.get("condition")
        section_context = var_data.get("section_context")

        section_name = var_to_section.get(var_abbr, "")

        # Build rich text representation for this variable
        text_parts: list[str] = []

        # Context header
        header_parts: list[str] = []
        if form_code:
            header_parts.append(f"Form {form_code}")
        if form_title:
            header_parts.append(form_title)
        if section_name:
            header_parts.append(f"Section: {section_name}")
        if header_parts:
            text_parts.append(f"[{' | '.join(header_parts)}]")

        # Variable definition
        text_parts.append(f"Variable {var_abbr}: {description}")

        # Response options
        if values:
            options = [f"  {code}: {label}" for code, label in values.items()]
            text_parts.append("Response options:\n" + "\n".join(options))

        # Conditional logic
        if depends_on:
            dep_text = f"Depends on: {depends_on}"
            if condition:
                dep_text += f" — {condition}"
            text_parts.append(dep_text)

        # Section context
        if section_context:
            text_parts.append(f"Context: {section_context}")

        text = "\n".join(text_parts)

        # Build annotation record (for downstream _format_pdf_chunk compatibility)
        annotation: dict[str, Any] = {
            "variable_name": var_abbr,
            "normalized_name": var_abbr.upper().replace("-", "_").replace(" ", "_"),
            "annotation_class": "variable",
            "page_number": 1,
            "x0": 0.0,
            "top": 0.0,
            "x1": 0.0,
            "bottom": 0.0,
            "nearby_text": description[:200] if description else "",
        }

        records.append(
            {
                "source": source_filename,
                "form_code": form_code or None,
                "form_title": form_title or None,
                "chunk_index": chunk_idx,
                "page_number": 1,
                "section_title": section_name,
                "text": text,
                "token_count": _estimate_token_count(text),
                "chunk_strategy": "llm_variable_extraction",
                "folder_path": ".",
                "annotations": [annotation],
                "metadata": {
                    "source_type": "pdf",
                    "filename": source_filename,
                    "variable_name": var_abbr,
                    "has_values": values is not None,
                    "depends_on": depends_on,
                    "extraction_method": "anthropic_document",
                },
            }
        )

    return records


# ============================================================================
# Cross-form duplicate variable removal — delegated to dedup.py
# ============================================================================
# The unified dedup module (scripts.extraction.dedup) provides:
#   - clean_cross_form_duplicates()  (pure: data in → data out)
#   - remove_within_file_duplicates()
#   - variable_richness_score()
#
# See ``clean_duplicate_variables`` below for the thin wrapper that reads
# files, delegates to the pure helper, and returns modified data dicts.


def clean_duplicate_variables(
    json_files: list[Path],
) -> dict[str, dict[str, Any]]:
    """Remove cross-form duplicate variables from a set of per-form JSONs.

    Thin file-I/O wrapper around the pure
    :func:`~scripts.extraction.dedup.clean_cross_form_duplicates` helper.

    Args:
        json_files: Paths to ``{stem}_variables.json`` files.

    Returns:
        Dict mapping each JSON filename to its cleaned data dict.
        Only files that were actually modified are included.
        Callers should rewrite these JSON files.
    """
    if not json_files:
        return {}

    # Load all JSONs into a dict[filename, parsed_data]
    form_data: dict[str, dict[str, Any]] = {}
    for fp in json_files:
        try:
            with open(fp, encoding=FILE_ENCODING) as fh:
                data = json.load(fh)
            form_data[fp.name] = data
        except (json.JSONDecodeError, OSError) as e:
            log.warning("Skipping %s during dedup scan: %s", fp.name, e)
            continue

    return clean_cross_form_duplicates(form_data)


# ============================================================================
# File integrity checks
# ============================================================================


def check_json_integrity(file_path: Path) -> bool:
    """Validate variables JSON file: exists, non-empty, and parseable."""
    try:
        if not file_path.exists() or file_path.stat().st_size == 0:
            return False
        with open(file_path, encoding=FILE_ENCODING) as f:
            data = json.load(f)
        return (
            isinstance(data, dict)
            and "variables" in data
            and len(data["variables"]) > 0
        )
    except (json.JSONDecodeError, OSError):
        return False


# ============================================================================
# JSON → JSONL bridge (on-demand conversion for downstream consumers)
# ============================================================================


def json_to_jsonl_bridge(
    json_dir: Path | None = None,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Convert all ``*_variables.json`` files in a directory to flat JSONL.

    This is the canonical way to produce the per-variable JSONL that the
    downstream Trio bundle, variable registry, and clean chunker consume.
    It should be called **after** :func:`extract_pdfs_to_jsonl` (or after
    manual editing of the JSON files) so that the JSONL always reflects
    the latest JSON content.

    Each ``{stem}_variables.json`` produces one ``{stem}.jsonl`` in the
    same (or a specified) output directory.

    Args:
        json_dir: Directory containing ``*_variables.json`` files.
            Defaults to ``config.PDF_EXTRACTIONS_DIR``.
        output_dir: Where to write the JSONL files.
            Defaults to *json_dir* (side-by-side with the JSONs).

    Returns:
        Summary dict with ``files_converted``, ``total_records``, and
        ``errors``.
    """
    from scripts.extraction.io import JSONL_EXT, atomic_write_jsonl

    src = Path(json_dir) if json_dir else Path(config.PDF_EXTRACTIONS_DIR)
    dest = Path(output_dir) if output_dir else src

    json_files = sorted(src.glob(f"*{JSON_VARIABLES_SUFFIX}"))
    if not json_files:
        log.info("json_to_jsonl_bridge: no JSON files found in %s", src)
        return {"files_converted": 0, "total_records": 0, "errors": []}

    dest.mkdir(parents=True, exist_ok=True)

    files_converted = 0
    total_records = 0
    bridge_errors: list[dict[str, str]] = []

    for fp in json_files:
        try:
            with open(fp, encoding=FILE_ENCODING) as fh:
                data = json.load(fh)

            source_pdf_name = data.get("source_pdf", f"{fp.stem.replace('_variables', '')}.pdf")
            records = variables_json_to_jsonl_records(data, source_pdf_name)

            stem = fp.stem.replace("_variables", "")
            jsonl_path = dest / f"{stem}{JSONL_EXT}"
            atomic_write_jsonl(jsonl_path, records, default=str, prefix=NAMED_TEMP_PREFIX)

            files_converted += 1
            total_records += len(records)
        except (json.JSONDecodeError, OSError) as e:
            bridge_errors.append({"file": fp.name, "error": str(e)})
            log.warning("json_to_jsonl_bridge: skipping %s: %s", fp.name, e)

    log.info(
        "json_to_jsonl_bridge: converted %d JSONs → %d JSONL records",
        files_converted,
        total_records,
    )
    return {
        "files_converted": files_converted,
        "total_records": total_records,
        "errors": bridge_errors,
    }


# ============================================================================
# Single PDF processing
# ============================================================================


def process_single_pdf(
    pdf_path: Path,
    output_dir: Path,
    client: Any,
    model: str,
) -> tuple[bool, int, str | None]:
    """Extract one PDF into structured JSON.

    Produces one file per PDF:
    - ``{stem}_variables.json`` — the rich structured extraction

    .. note::
       JSONL for downstream consumers is produced separately by
       :func:`json_to_jsonl_bridge`.

    Args:
        pdf_path: Path to the annotated PDF file.
        output_dir: Output directory.
        client: Initialized Anthropic client.
        model: Anthropic model identifier.

    Returns:
        Tuple of (success, variable_count, error_message).
    """
    start = time.time()
    stem = pdf_path.stem

    try:
        # Extract structured JSON via Claude
        variables_json = _extract_variables_from_pdf(client, pdf_path, model)

        var_count = len(variables_json.get("variables", {}))
        if var_count == 0:
            log.warning("No variables extracted from %s", pdf_path.name)
            return False, 0, None

        # Write structured JSON
        json_output = output_dir / f"{stem}{JSON_VARIABLES_SUFFIX}"
        atomic_write_json(json_output, variables_json, prefix=NAMED_TEMP_PREFIX)

        elapsed = time.time() - start
        vlog.detail(
            f"✓ {pdf_path.name}: {var_count} variables ({elapsed:.1f}s)"
        )
        log.debug("Extracted %s: %d variables", pdf_path.name, var_count)

        return True, var_count, None

    except json.JSONDecodeError as e:
        error_msg = f"JSON parse error for {pdf_path.name}: {e}"
        log.error(error_msg)
        return False, 0, error_msg
    except FileNotFoundError as e:
        error_msg = f"PDF not found: {pdf_path.name}: {e}"
        log.error(error_msg)
        return False, 0, error_msg
    except Exception as e:
        error_msg = f"Error extracting {pdf_path.name}: {e}"
        log.error(error_msg)
        vlog.detail(f"✗ {error_msg}")
        return False, 0, error_msg


# ============================================================================
# Main orchestration
# ============================================================================


def extract_pdfs_to_jsonl(
    pdf_dir: Path | None = None,
    output_dir: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Extract all annotated PDFs into structured JSON outputs.

    Main orchestration function for the canonical PDF extraction path. It
    discovers PDFs, initializes one Anthropic client, and writes per-form
    structured JSON (``_variables.json``) files.

    .. note::
       Despite its name (kept for backward compatibility), this function now
       writes **only** JSON.  Call :func:`json_to_jsonl_bridge` afterwards
       to produce the flat JSONL that downstream consumers expect.

    Existing valid outputs are skipped unless ``force=True``.

    Source: ``data/raw/{STUDY_NAME}/annotated_pdfs/``
    Output: ``output/{STUDY_NAME}/trio_bundle/pdf_extractions/``

    Args:
        pdf_dir: Directory containing annotated PDFs.
            Defaults to config.ANNOTATED_PDFS_DIR.
        output_dir: Output directory.
            Defaults to config.PDF_EXTRACTIONS_DIR.
        force: If True, reprocess all files even if output exists.

    Returns:
        Dict with keys: files_found, files_created, files_skipped,
        variables_extracted, duplicates_cleaned, errors, processing_time.
    """
    overall_start = time.time()

    # Resolve directories
    src_dir = Path(pdf_dir) if pdf_dir else Path(config.ANNOTATED_PDFS_DIR)
    dest_dir = Path(output_dir) if output_dir else Path(config.PDF_EXTRACTIONS_DIR)

    # Validate source
    if not src_dir.exists() or not src_dir.is_dir():
        error_msg = f"PDF directory not found: {src_dir}"
        log.error(error_msg)
        print(f"ERROR: {error_msg}")
        return {
            RESULT_FILES_FOUND: 0,
            RESULT_FILES_CREATED: 0,
            RESULT_FILES_SKIPPED: 0,
            RESULT_TOTAL_CHUNKS: 0,
            RESULT_ERRORS: [{"file": "", "error": error_msg}],
            RESULT_PROCESSING_TIME: 0,
        }

    # Discover PDFs (ignore hidden/system junk files)
    pdf_files = sorted(
        p
        for p in src_dir.glob(PDF_PATTERN)
        if not p.name.startswith(".") and not p.name.startswith("~")
    )
    if not pdf_files:
        log.warning(f"No PDF files found in {src_dir}")
        print(f"No PDF files found in {src_dir}")
        return {
            RESULT_FILES_FOUND: 0,
            RESULT_FILES_CREATED: 0,
            RESULT_FILES_SKIPPED: 0,
            RESULT_TOTAL_CHUNKS: 0,
            RESULT_ERRORS: [],
            RESULT_PROCESSING_TIME: 0,
        }

    print(f"Found {len(pdf_files)} annotated PDFs to extract...")
    log.info(f"Found {len(pdf_files)} PDFs in {src_dir}")
    vlog.detail(f"Source: {src_dir}, Output: {dest_dir}")

    # Ensure output dir
    dest_dir.mkdir(parents=True, exist_ok=True)

    # Initialize Anthropic client once
    try:
        client = _get_anthropic_client()
        model = _get_pdf_model()
        log.info("PDF extraction: using model=%s", model)
        print(f"  Using model: {model}")
    except (ImportError, ValueError) as e:
        error_msg = f"Failed to initialize Anthropic client: {e}"
        log.error(error_msg)
        print(f"ERROR: {error_msg}")
        return {
            RESULT_FILES_FOUND: len(pdf_files),
            RESULT_FILES_CREATED: 0,
            RESULT_FILES_SKIPPED: 0,
            RESULT_TOTAL_CHUNKS: 0,
            RESULT_ERRORS: [{"file": "", "error": error_msg}],
            RESULT_PROCESSING_TIME: 0,
        }

    total_vars, files_created, files_skipped = 0, 0, 0
    errors: list[dict[str, str]] = []

    with vlog.file_processing("PDF extraction", total_records=len(pdf_files)):
        for idx, pdf_path in enumerate(pdf_files, 1):
            # Skip check — only need valid JSON output
            json_out = dest_dir / f"{pdf_path.stem}{JSON_VARIABLES_SUFFIX}"

            if not force and json_out.exists() and check_json_integrity(json_out):
                files_skipped += 1
                print(
                    f"  ⊙ [{idx}/{len(pdf_files)}] Skipping {pdf_path.name} "
                    f"(valid output exists)"
                )
                continue

            print(f"  → [{idx}/{len(pdf_files)}] Extracting {pdf_path.name}")

            success, count, error_msg = process_single_pdf(
                pdf_path, dest_dir, client, model
            )

            if success:
                files_created += 1
                total_vars += count
            elif error_msg:
                errors.append({"file": pdf_path.name, "error": error_msg})

            # Rate-limit between API calls
            if idx < len(pdf_files) and success:
                time.sleep(INTER_PDF_DELAY)

    # ── Post-extraction: cross-form duplicate variable removal ──
    duplicates_removed = 0
    all_json_outputs = sorted(dest_dir.glob(f"*{JSON_VARIABLES_SUFFIX}"))
    if all_json_outputs:
        print("\n  Cleaning cross-form duplicate variables...")
        modified = clean_duplicate_variables(all_json_outputs)
        if modified:
            for filename, cleaned_data in modified.items():
                json_path = dest_dir / filename
                atomic_write_json(json_path, cleaned_data, prefix=NAMED_TEMP_PREFIX)
                duplicates_removed += 1
        else:
            print("    No cross-form duplicates found")

    elapsed = time.time() - overall_start

    # Summary
    print("\nPDF Extraction complete:")
    print(f"  ✓ {total_vars} total variables extracted")
    print(f"  ✓ {files_created} JSON files created")
    print(f"  ⊙ {files_skipped} files skipped (already exist)")
    if duplicates_removed:
        print(f"  🧹 {duplicates_removed} files cleaned (cross-form duplicates removed)")
    print(f"  → Output: {dest_dir}")
    if errors:
        print(f"  ✗ {len(errors)} files had errors")

    log.info(
        "[PDF EXTRACTION] study=%s files=%d created=%d "
        "skipped=%d vars=%d deduped=%d errors=%d elapsed=%.1fs",
        config.STUDY_NAME,
        len(pdf_files),
        files_created,
        files_skipped,
        total_vars,
        duplicates_removed,
        len(errors),
        elapsed,
    )

    return {
        RESULT_FILES_FOUND: len(pdf_files),
        RESULT_FILES_CREATED: files_created,
        RESULT_FILES_SKIPPED: files_skipped,
        RESULT_TOTAL_CHUNKS: total_vars,
        RESULT_DUPLICATES_CLEANED: duplicates_removed,
        RESULT_ERRORS: errors,
        RESULT_PROCESSING_TIME: elapsed,
    }


# ============================================================================
# CLI
# ============================================================================


if __name__ == "__main__":
    try:
        log.setup_logging(
            module_name=MODULE_LOGGER,
            log_level=config.LOG_LEVEL if hasattr(config, "LOG_LEVEL") else "INFO",
        )

        import argparse

        parser = argparse.ArgumentParser(
            description="Extract annotated study PDFs using Claude document understanding"
        )
        parser.add_argument(
            "--pdf-dir",
            type=Path,
            default=None,
            help=f"PDF source directory (default: {config.ANNOTATED_PDFS_DIR})",
        )
        parser.add_argument(
            "--output-dir",
            type=Path,
            default=None,
            help="Output directory for JSON files",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Force reprocessing of all files",
        )
        parser.add_argument(
            "--bridge",
            action="store_true",
            help="Also run json_to_jsonl_bridge after extraction",
        )
        args = parser.parse_args()

        result = extract_pdfs_to_jsonl(
            pdf_dir=args.pdf_dir,
            output_dir=args.output_dir,
            force=args.force,
        )

        if args.bridge and not result[RESULT_ERRORS]:
            dest = Path(args.output_dir) if args.output_dir else Path(config.PDF_EXTRACTIONS_DIR)
            bridge_result = json_to_jsonl_bridge(json_dir=dest, output_dir=dest)
            print(
                f"  → Bridge: {bridge_result['files_converted']} JSONs → "
                f"{bridge_result['total_records']} JSONL records"
            )

        if result[RESULT_ERRORS]:
            sys.exit(1)
        else:
            sys.exit(0)

    except KeyboardInterrupt:
        print("\n⚠ Extraction cancelled by user")
        sys.exit(130)
    except Exception as e:
        log.error(f"Fatal error: {e}")
        print(f"\n✗ Fatal error: {e}")
        sys.exit(1)
