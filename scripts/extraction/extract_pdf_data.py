#!/usr/bin/env python3
"""Extract annotated study PDFs into structured variable JSON + flat JSONL.

This is the canonical PDF extraction module for the single-study, local-first
RePORTaLiN pipeline.  It reads annotated clinical research PDFs from
``data/raw/{STUDY_NAME}/annotated_pdfs/`` and produces:

1. **Per-form variable JSON** — one ``{stem}_variables.json`` per PDF containing
   the complete structured extraction (form_name, variables, sections, etc.).
   These live in ``output/{STUDY_NAME}/trio_bundle/pdf_extractions/``.

2. **Per-form flat JSONL** — one ``{stem}.jsonl`` per PDF containing the same
   content serialized as one-record-per-variable JSONL lines that the downstream
   Trio bundle, variable registry, and clean chunker can consume.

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
    Annotated PDFs → Anthropic Claude (PDF document) → Structured JSON → JSONL
         ↓                    ↓                            ↓             ↓
    data/raw/{STUDY}/    Visual comprehension     {stem}_variables.json  {stem}.jsonl
    annotated_pdfs/      of form layout,          (rich structured)      (flat, for
                         questions, codes,                                trio bundle)
                         conditional logic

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

Output JSONL schema (per-record, downstream-compatible):
    {"source", "form_code", "form_title", "chunk_index", "page_number",
     "section_title", "text", "token_count", "chunk_strategy",
     "folder_path", "annotations", "metadata"}

Dependencies:
    - anthropic SDK (already a project dependency)
    - scripts.llm.llm_client: for config/credential resolution
    - scripts.extraction.io: atomic file writing
    - scripts.utils.logging_system: centralized logging
    - config: ANNOTATED_PDFS_DIR, PDF_EXTRACTIONS_DIR, STUDY_NAME

Typical usage:
    >>> from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl
    >>> result = extract_pdfs_to_jsonl()
    >>> print(f"Extracted {result['total_chunks']} chunks from {result['files_created']} PDFs")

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
from scripts.extraction.io import FILE_ENCODING, JSONL_EXT, atomic_write_json, atomic_write_jsonl
from scripts.utils import logging_system as log

vlog = log.get_verbose_logger()

# ============================================================================
# Constants
# ============================================================================

PDF_PATTERN: str = "*.pdf"
MODULE_LOGGER: str = "scripts.extraction.extract_pdf_data"
JSON_VARIABLES_SUFFIX: str = "_variables.json"

NAMED_TEMP_PREFIX: str = "reportalin_pdf_extract_"

RESULT_FILES_FOUND: str = "files_found"
RESULT_FILES_CREATED: str = "files_created"
RESULT_FILES_SKIPPED: str = "files_skipped"
RESULT_TOTAL_CHUNKS: str = "total_chunks"
RESULT_DUPLICATES_CLEANED: str = "duplicates_cleaned"
RESULT_ERRORS: str = "errors"
RESULT_PROCESSING_TIME: str = "processing_time"

# Default extraction model — Claude Sonnet is optimal for document understanding.
# Override via ANTHROPIC_PDF_MODEL env var or config.yaml anthropic.model.
# NOTE: This system is model-agnostic. When the LLM adapter layer supports
# document/vision input for other providers (Gemini, LLaMA 3 on HPC, Ollama),
# swap the provider in config.yaml — the prompts and JSON schema are portable.
DEFAULT_PDF_MODEL: str = "claude-sonnet-4-20250514"

# Rate-limit pause between consecutive PDF extractions (seconds)
INTER_PDF_DELAY: float = 10.0

__all__ = ["extract_pdfs_to_jsonl", "process_single_pdf", "clean_duplicate_variables"]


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
        max_tokens=64000,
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


def _variables_json_to_jsonl_records(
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
# Cross-form duplicate variable removal
# ============================================================================
# Analogous to clean_duplicate_columns() in extract_dataset.py but operates
# on the structured variable JSON dictionaries produced by the LLM.
#
# Clinical forms share common header variables (SUBJID, FID, dates, initials,
# signatures) that appear identically on every form.  These are legitimate
# per-form but redundant for downstream consumers (variable registry, RAG
# retrieval, embeddings) where a single canonical definition suffices.
#
# Strategy:
#   1. Scan all per-form JSONs and collect every variable abbreviation.
#   2. For variables appearing in >1 form, keep the "richest" definition
#      (most fields populated, longest description) as the canonical one.
#   3. Remove the variable from all other forms' JSON.
#   4. Rewrite cleaned JSON + regenerate JSONL for each affected form.
#   5. Log all removals for auditability.
# ============================================================================

# Common clinical form header fields that are expected duplicates.
# These are the typical cross-form variables found in CRF studies.
KNOWN_HEADER_VARIABLES: frozenset[str] = frozenset({
    "SUBJID", "SUBJID2", "FID", "FID2",
    "VISIT_DATE", "VISITDT", "VISITDATE",
})


def _variable_richness_score(var_data: dict[str, Any]) -> tuple[int, int, str]:
    """Score a variable definition by completeness for dedup tie-breaking.

    Returns a tuple (fields_populated, description_length, description) that
    sorts higher for richer definitions.  Used to pick the canonical definition
    when the same abbreviation appears in multiple forms.
    """
    fields_populated = 0
    desc = var_data.get("description", "") or ""
    if desc:
        fields_populated += 1
    if var_data.get("values"):
        fields_populated += 1
    if var_data.get("depends_on"):
        fields_populated += 1
    if var_data.get("condition"):
        fields_populated += 1
    if var_data.get("section_context"):
        fields_populated += 1
    return (fields_populated, len(desc), desc)


def clean_duplicate_variables(
    json_files: list[Path],
) -> dict[str, dict[str, Any]]:
    """Remove cross-form duplicate variables from a set of per-form JSONs.

    Mirrors the pattern of ``clean_duplicate_columns()`` in
    ``extract_dataset.py``.  Scans all extracted variable JSONs, identifies
    variables appearing in more than one form, keeps the richest definition,
    and strips the duplicates from every other form.

    Args:
        json_files: Paths to ``{stem}_variables.json`` files.

    Returns:
        Dict mapping each JSON filename to its cleaned data dict.
        Only files that were actually modified are included.
        Callers should rewrite these files and regenerate their JSONL.
    """
    if not json_files:
        return {}

    # ── Phase 1: Load all JSONs and build cross-form variable index ──
    form_data: dict[str, dict[str, Any]] = {}  # filename → parsed JSON
    var_index: dict[str, list[tuple[str, dict[str, Any]]]] = {}  # abbr → [(filename, var_data)]

    for fp in json_files:
        try:
            with open(fp, encoding=FILE_ENCODING) as fh:
                data = json.load(fh)
            form_data[fp.name] = data
            for abbr, vdata in data.get("variables", {}).items():
                var_index.setdefault(abbr, []).append((fp.name, vdata))
        except (json.JSONDecodeError, OSError) as e:
            log.warning("Skipping %s during dedup scan: %s", fp.name, e)
            continue

    # ── Phase 2: Identify duplicates and pick canonical definitions ──
    cross_dupes: dict[str, list[tuple[str, dict[str, Any]]]] = {
        abbr: entries for abbr, entries in var_index.items() if len(entries) > 1
    }

    if not cross_dupes:
        log.debug("No cross-form duplicate variables found")
        vlog.detail("No cross-form duplicate variables found")
        return {}

    # For each duplicate variable, pick the richest definition as canonical
    canonical: dict[str, str] = {}  # abbr → filename that keeps it
    total_removals = 0

    for abbr, entries in cross_dupes.items():
        # Sort by richness score (descending) — first entry wins
        scored = sorted(
            entries,
            key=lambda e: _variable_richness_score(e[1]),
            reverse=True,
        )
        winner_file = scored[0][0]
        canonical[abbr] = winner_file

    # ── Phase 3: Remove duplicates from non-canonical forms ──
    modified_files: dict[str, dict[str, Any]] = {}
    removal_log: list[str] = []

    for abbr, entries in cross_dupes.items():
        winner = canonical[abbr]
        for filename, _vdata in entries:
            if filename == winner:
                continue
            # Remove this variable from the non-canonical form
            data = form_data[filename]
            if abbr in data.get("variables", {}):
                del data["variables"][abbr]
                modified_files[filename] = data
                total_removals += 1
                removal_log.append(
                    f"{abbr} removed from {filename} (canonical in {winner})"
                )

                # Also remove from sections.variables lists
                for _sec_name, sec_data in data.get("sections", {}).items():
                    sec_vars = sec_data.get("variables", [])
                    if abbr in sec_vars:
                        sec_vars.remove(abbr)

    # ── Phase 4: Log summary ──
    if total_removals:
        print(
            f"    → Removed {total_removals} cross-form duplicate variable(s) "
            f"from {len(modified_files)} form(s)"
        )
        log.info(
            "Removed %d cross-form duplicate variables across %d forms: %s",
            total_removals,
            len(modified_files),
            ", ".join(sorted(cross_dupes.keys())),
        )
        for entry in removal_log:
            vlog.detail(f"  dedup: {entry}")
    else:
        log.debug("No cross-form duplicate variables removed")
        vlog.detail("No cross-form duplicate variables removed")

    return modified_files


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


def check_jsonl_integrity(file_path: Path) -> bool:
    """Validate JSONL file: exists, non-empty, and first line is a JSON object."""
    try:
        if not file_path.exists() or file_path.stat().st_size == 0:
            return False
        with open(file_path, encoding=FILE_ENCODING) as f:
            first_line = f.readline().strip()
            if not first_line:
                return False
            data = json.loads(first_line)
            return isinstance(data, dict) and len(data) > 0
    except (json.JSONDecodeError, OSError):
        return False


# ============================================================================
# Single PDF processing
# ============================================================================


def process_single_pdf(
    pdf_path: Path,
    output_dir: Path,
    client: Any,
    model: str,
) -> tuple[bool, int, str | None]:
    """Extract one PDF into structured JSON + flat JSONL.

    Produces two files per PDF:
    - ``{stem}_variables.json`` — the rich structured extraction
    - ``{stem}.jsonl`` — flat per-variable records for the pipeline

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

        # Convert to flat JSONL for downstream pipeline
        jsonl_records = _variables_json_to_jsonl_records(variables_json, pdf_path.name)
        jsonl_output = output_dir / f"{stem}{JSONL_EXT}"
        atomic_write_jsonl(jsonl_output, jsonl_records, default=str, prefix=NAMED_TEMP_PREFIX)

        elapsed = time.time() - start
        vlog.detail(
            f"✓ {pdf_path.name}: {var_count} variables, "
            f"{len(jsonl_records)} JSONL records ({elapsed:.1f}s)"
        )
        log.debug("Extracted %s: %d variables", pdf_path.name, var_count)

        return True, len(jsonl_records), None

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
    """Extract all annotated PDFs into structured JSON + flat JSONL outputs.

    Main orchestration function for the canonical PDF extraction path. It
    discovers PDFs, initializes one Anthropic client, and writes per-form
    structured JSON (``_variables.json``) and flat JSONL files.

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
        total_chunks, errors, processing_time.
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

    total_chunks, files_created, files_skipped = 0, 0, 0
    errors: list[dict[str, str]] = []

    with vlog.file_processing("PDF extraction", total_records=len(pdf_files)):
        for idx, pdf_path in enumerate(pdf_files, 1):
            # Skip check — look for both JSON and JSONL outputs
            json_out = dest_dir / f"{pdf_path.stem}{JSON_VARIABLES_SUFFIX}"
            jsonl_out = dest_dir / f"{pdf_path.stem}{JSONL_EXT}"

            if (
                not force
                and json_out.exists()
                and check_json_integrity(json_out)
                and jsonl_out.exists()
                and check_jsonl_integrity(jsonl_out)
            ):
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
                total_chunks += count
            elif error_msg:
                errors.append({"file": pdf_path.name, "error": error_msg})

            # Rate-limit between API calls
            if idx < len(pdf_files) and success:
                time.sleep(INTER_PDF_DELAY)

    # ── Post-extraction: cross-form duplicate variable removal ──
    # Analogous to clean_duplicate_columns() in the dataset extraction path.
    # Scans all per-form JSONs, identifies variables appearing in >1 form,
    # keeps the richest definition, and strips duplicates from other forms.
    # Modified JSONs are rewritten and their JSONL regenerated.
    duplicates_removed = 0
    all_json_outputs = sorted(dest_dir.glob(f"*{JSON_VARIABLES_SUFFIX}"))
    if all_json_outputs:
        print("\n  Cleaning cross-form duplicate variables...")
        modified = clean_duplicate_variables(all_json_outputs)
        if modified:
            for filename, cleaned_data in modified.items():
                json_path = dest_dir / filename
                atomic_write_json(json_path, cleaned_data, prefix=NAMED_TEMP_PREFIX)

                # Regenerate JSONL from cleaned JSON
                stem = filename.replace(JSON_VARIABLES_SUFFIX, "")
                source_pdf_name = cleaned_data.get("source_pdf", f"{stem}.pdf")
                jsonl_records = _variables_json_to_jsonl_records(
                    cleaned_data, source_pdf_name
                )
                jsonl_path = dest_dir / f"{stem}{JSONL_EXT}"
                atomic_write_jsonl(
                    jsonl_path, jsonl_records, default=str, prefix=NAMED_TEMP_PREFIX
                )
                duplicates_removed += 1
        else:
            print("    No cross-form duplicates found")

    elapsed = time.time() - overall_start

    # Summary
    print("\nPDF Extraction complete:")
    print(f"  ✓ {total_chunks} total JSONL records extracted")
    print(f"  ✓ {files_created} files created (JSON + JSONL per PDF)")
    print(f"  ⊙ {files_skipped} files skipped (already exist)")
    if duplicates_removed:
        print(f"  🧹 {duplicates_removed} files cleaned (cross-form duplicates removed)")
    print(f"  → Output: {dest_dir}")
    if errors:
        print(f"  ✗ {len(errors)} files had errors")

    log.info(
        "[PDF EXTRACTION] study=%s files=%d created=%d "
        "skipped=%d chunks=%d deduped=%d errors=%d elapsed=%.1fs",
        config.STUDY_NAME,
        len(pdf_files),
        files_created,
        files_skipped,
        total_chunks,
        duplicates_removed,
        len(errors),
        elapsed,
    )

    return {
        RESULT_FILES_FOUND: len(pdf_files),
        RESULT_FILES_CREATED: files_created,
        RESULT_FILES_SKIPPED: files_skipped,
        RESULT_TOTAL_CHUNKS: total_chunks,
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
            help="Output directory for JSON + JSONL files",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Force reprocessing of all files",
        )
        args = parser.parse_args()

        result = extract_pdfs_to_jsonl(
            pdf_dir=args.pdf_dir,
            output_dir=args.output_dir,
            force=args.force,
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
