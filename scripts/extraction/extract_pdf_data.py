#!/usr/bin/env python3
"""Extract annotated study PDFs into structured variable JSON.

Reads annotated clinical research PDFs from ``data/raw/{STUDY}/annotated_pdfs/``
and produces per-form ``{stem}_variables.json`` files in
``output/{STUDY}/trio_bundle/pdf_extractions/``.

This module is extraction-only: it sends PDFs to an LLM, parses the
returned JSON, and writes one per-form JSON file.

Supports **Anthropic Claude** and **Google Gemini** for PDF vision extraction.
Provider and API key are resolved from environment variables
(``LLM_PROVIDER``, ``ANTHROPIC_API_KEY`` / ``GOOGLE_API_KEY``, ``LLM_MODEL``).

Output JSON schema (per-form)::

    { "form_name", "source_pdf", "version", "summary",
      "variables": { "ABBREV": { "description", "values", "depends_on",
                                  "condition", "section_context" } },
      "sections": { "NAME": { "context", "variables": [...] } } }

Usage::

    >>> from scripts.extraction.extract_pdf_data import extract_pdfs_to_jsonl
    >>> result = extract_pdfs_to_jsonl()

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
from typing import Any, cast

import config
from scripts.extraction.dedup import clean_cross_form_duplicates, remove_within_file_duplicates
from scripts.extraction.io import (
    FILE_ENCODING,
    atomic_write_json,
)
from scripts.utils import logging_system as log

vlog = log.get_verbose_logger()

# --- Constants ---

PDF_PATTERN: str = "*.pdf"
MODULE_LOGGER: str = "scripts.extraction.extract_pdf_data"
JSON_VARIABLES_SUFFIX: str = "_variables.json"
NAMED_TEMP_PREFIX: str = config.TEMP_PREFIX_PDF


# ---------------------------------------------------------------------------
# Inlined from former pdf_helpers.py (single-caller collapse)
# ---------------------------------------------------------------------------


def discover_variable_jsons(directory: Path) -> list[Path]:
    """Return sorted list of ``*_variables.json`` files, excluding junk files.

    Hidden files (``.*``) and Excel lock files (``~$*``) are skipped.
    Returns an empty list when *directory* does not exist, is not a
    directory, or contains no matching files.
    """
    if not directory.is_dir():
        return []

    return sorted(
        p
        for p in directory.glob(f"*{JSON_VARIABLES_SUFFIX}")
        if p.is_file() and not p.name.startswith(".") and not p.name.startswith("~")
    )


def load_variables_json(path: Path) -> dict[str, Any]:
    """Load and return a variables JSON file.

    Raises:
        json.JSONDecodeError: If the file is not valid JSON.
        OSError: If the file cannot be read.
    """
    with path.open(encoding=FILE_ENCODING) as fh:
        return json.load(fh)  # type: ignore[no-any-return]


RESULT_FILES_FOUND: str = "files_found"
RESULT_FILES_CREATED: str = "files_created"
RESULT_FILES_SKIPPED: str = "files_skipped"
RESULT_TOTAL_CHUNKS: str = "total_chunks"
RESULT_DUPLICATES_CLEANED: str = "duplicates_cleaned"
RESULT_ERRORS: str = "errors"
RESULT_PROCESSING_TIME: str = "processing_time"

INTER_PDF_DELAY: float = config.PDF_EXTRACTION_INTER_DELAY

__all__ = [
    "clean_existing_jsons",
    "extract_pdfs_to_jsonl",
    "process_single_pdf",
    "validate_depends_on",
]

# --- Prompts ---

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
    '3. Capture conditional logic: if a field only appears when another field has a specific value, note this in "depends_on" and "condition".\n'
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


# --- Provider initialization ---


# --- Vision-capable providers for PDF extraction ---

_PDF_VISION_PROVIDERS = frozenset({"anthropic", "google"})


def _init_pdf_anthropic(api_key: str, model: str) -> tuple[Any, str, dict[str, Any]]:
    """Initialize Anthropic client for PDF extraction."""
    try:
        import anthropic
    except ImportError as exc:
        raise ImportError("anthropic package required: pip install anthropic") from exc
    return anthropic.Anthropic(api_key=api_key), model, {}


def _init_pdf_google(api_key: str, model: str) -> tuple[Any, str, dict[str, Any]]:
    """Initialize Google GenAI client for PDF extraction."""
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise ImportError("google-genai package required: pip install google-genai") from exc
    client = genai.Client(api_key=api_key)
    return client, model, {"types": types}


def _resolve_pdf_provider() -> tuple[str, Any, str, dict[str, Any]]:
    """Resolve LLM provider, client, and model for PDF extraction.

    Reads LLM provider, API key, and model from environment variables
    (``LLM_PROVIDER``, ``ANTHROPIC_API_KEY`` / ``GOOGLE_API_KEY``,
    ``LLM_MODEL``).  PDF extraction requires a vision-capable provider
    (``anthropic`` or ``google``).

    Returns:
        ``(provider_name, client, model, extras)``

    Raises:
        ValueError: If no API key is configured or the provider lacks
            PDF vision support.
    """
    provider = os.environ.get("LLM_PROVIDER", "").strip().lower()
    api_key = ""
    if provider == "anthropic":
        api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    elif provider == "google":
        api_key = os.environ.get("GOOGLE_API_KEY", "").strip()
    model = os.environ.get("LLM_MODEL", "").strip()

    if not provider:
        raise ValueError(
            "No LLM provider configured.\n\n"
            "  Set LLM_PROVIDER in your .env file (anthropic or google recommended\n"
            "  for PDF extraction) and provide the corresponding API key.\n\n"
            "  Example .env:\n"
            "    LLM_PROVIDER=anthropic\n"
            "    ANTHROPIC_API_KEY=sk-ant-...\n"
        )

    if provider not in _PDF_VISION_PROVIDERS:
        raise ValueError(
            f"PDF extraction requires a vision-capable LLM provider.\n\n"
            f"  Current provider: {provider}\n"
            f"  Supported for PDF extraction: {', '.join(sorted(_PDF_VISION_PROVIDERS))}\n\n"
            f"  PDF forms must be sent as documents to the LLM for structured\n"
            f"  variable extraction. Only Anthropic (Claude) and Google (Gemini)\n"
            f"  support native PDF document input.\n\n"
            f"  To fix: set LLM_PROVIDER=anthropic or LLM_PROVIDER=google\n"
            f"  in your .env file with the corresponding API key."
        )

    if not api_key:
        env_var = "ANTHROPIC_API_KEY" if provider == "anthropic" else "GOOGLE_API_KEY"
        raise ValueError(
            f"No API key found for {provider} provider.\n\n  Set {env_var} in your .env file."
        )

    if not model:
        _default_models = {
            "anthropic": "claude-sonnet-4-20250514",
            "google": "gemini-2.5-pro",
        }
        model = _default_models[provider]
        log.info("No model configured — defaulting to %s for PDF extraction", model)

    if provider == "anthropic":
        return ("anthropic", *_init_pdf_anthropic(api_key, model))
    else:
        return ("google", *_init_pdf_google(api_key, model))


# --- LLM extraction dispatch ---


def _extract_via_anthropic(client: Any, pdf_path: Path, model: str) -> str:
    """Send PDF to Anthropic Claude, return raw response text."""
    pdf_data = base64.standard_b64encode(pdf_path.read_bytes()).decode("utf-8")
    full_response = ""
    with client.messages.stream(
        model=model,
        max_tokens=config.PDF_EXTRACTION_MAX_TOKENS,
        temperature=0.0,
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
                    {"type": "text", "text": PDF_EXTRACTION_USER_PROMPT},
                ],
            }
        ],
    ) as stream:
        for text in stream.text_stream:
            full_response += text

    final_msg = stream.get_final_message()
    usage = getattr(final_msg, "usage", None)
    if usage:
        log.debug(
            "PDF tokens for %s: in=%s, out=%s",
            pdf_path.name,
            f"{getattr(usage, 'input_tokens', 0):,}",
            f"{getattr(usage, 'output_tokens', 0):,}",
        )
    if getattr(final_msg, "stop_reason", "") == "max_tokens":
        log.warning("Max tokens reached for %s — extraction may be truncated", pdf_path.name)
    return full_response


def _extract_via_google(client: Any, types_mod: Any, pdf_path: Path, model: str) -> str:
    """Send PDF to Google Gemini, return raw response text."""
    cfg = types_mod.GenerateContentConfig(
        max_output_tokens=config.PDF_EXTRACTION_MAX_TOKENS,
        temperature=0.0,
        system_instruction=PDF_EXTRACTION_SYSTEM_PROMPT,
    )
    response = client.models.generate_content(
        model=model,
        contents=[
            types_mod.Part.from_bytes(data=pdf_path.read_bytes(), mime_type="application/pdf"),
            PDF_EXTRACTION_USER_PROMPT,
        ],
        config=cfg,
    )
    usage = getattr(response, "usage_metadata", None)
    if usage:
        log.debug(
            "PDF tokens for %s: in=%s, out=%s",
            pdf_path.name,
            f"{getattr(usage, 'prompt_token_count', 0):,}",
            f"{getattr(usage, 'candidates_token_count', 0):,}",
        )
    text = getattr(response, "text", None)
    if not text:
        parts: list[str] = []
        for c in getattr(response, "candidates", []) or []:
            for p in getattr(getattr(c, "content", None), "parts", []) or []:
                t = getattr(p, "text", None)
                if t:
                    parts.append(t)
        text = "".join(parts)
    return text or ""


def _extract_variables_from_pdf(
    provider: str,
    client: Any,
    pdf_path: Path,
    model: str,
    **kw: Any,
) -> dict[str, Any]:
    """Send PDF to LLM and parse structured variable JSON response."""
    if provider == "anthropic":
        raw = _extract_via_anthropic(client, pdf_path, model)
    elif provider == "google":
        raw = _extract_via_google(client, kw.get("types"), pdf_path, model)
    else:
        raise ValueError(f"Unsupported PDF extraction provider: {provider}")
    json_str = re.sub(r"^```json\s*|\s*```$", "", raw.strip())
    result: dict[str, Any] = json.loads(json_str)
    return result


# --- Cross-form dedup (thin wrapper) ---


def clean_duplicate_variables(
    json_files: list[Path],
) -> dict[str, dict[str, Any]]:
    """Remove cross-form duplicate variables from a set of per-form JSONs.

    Thin file-I/O wrapper around the pure
    :func:`~scripts.extraction.dedup.clean_cross_form_duplicates` helper.
    """
    if not json_files:
        return {}

    form_data: dict[str, dict[str, Any]] = {}
    for fp in json_files:
        try:
            form_data[fp.name] = load_variables_json(fp)
        except (json.JSONDecodeError, OSError) as e:
            log.warning("Skipping %s during dedup scan: %s", fp.name, e)
            continue

    return clean_cross_form_duplicates(form_data)


# --- File integrity ---


def check_json_integrity(file_path: Path) -> bool:
    """Validate variables JSON file: exists, non-empty, and parseable."""
    try:
        if not file_path.exists() or file_path.stat().st_size == 0:
            return False
        with open(file_path, encoding=FILE_ENCODING) as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return False
        typed_data = cast(dict[str, Any], data)
        variables = typed_data.get("variables")
        return isinstance(variables, dict) and len(cast(dict[str, Any], variables)) > 0
    except (json.JSONDecodeError, OSError):
        return False


# --- Validation & cleaning ---


def validate_depends_on(json_files: list[Path]) -> list[tuple[str, str, str]]:
    """Check for broken depends_on references across variable JSONs."""
    broken: list[tuple[str, str, str]] = []
    for fp in json_files:
        try:
            data = load_variables_json(fp)
        except (json.JSONDecodeError, OSError):
            continue
        variables = data.get("variables", {})
        var_names = set(variables.keys())
        for vn, vd in variables.items():
            dep = vd.get("depends_on")
            if dep and dep not in var_names:
                broken.append((fp.name, vn, dep))
    return broken


def clean_existing_jsons(
    json_dir: Path | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run dedup + cross-form dedup + validation on existing JSONs in-place.

    Operates on the canonical output directory (default
    ``config.PDF_EXTRACTIONS_DIR``) without re-running LLM extraction.
    """
    src = Path(json_dir) if json_dir else Path(config.PDF_EXTRACTIONS_DIR)
    json_files = discover_variable_jsons(src)
    if not json_files:
        log.warning("No *_variables.json files found in %s", src)
        return {"error": f"No JSON files found in {src}"}

    log.info("Found %d variable JSONs in %s", len(json_files), src)

    # Within-file dedup
    total_within_dupes = 0
    total_vars = 0
    for fp in json_files:
        try:
            data = load_variables_json(fp)
        except (json.JSONDecodeError, OSError) as e:
            log.warning("%s: %s", fp.name, e)
            continue
        result = remove_within_file_duplicates(data, dry_run=dry_run)
        n_dupes = result.get("duplicates_removed", 0)
        if n_dupes > 0:
            total_within_dupes += n_dupes
            log.info("%s: removed %d within-file duplicate(s)", fp.name, n_dupes)
            if not dry_run and "cleaned_data" in result:
                atomic_write_json(fp, result["cleaned_data"], prefix=NAMED_TEMP_PREFIX)
                data = result["cleaned_data"]
        total_vars += len(data.get("variables", {}))

    if total_within_dupes == 0:
        log.info("No within-file duplicates")
    log.info("Total: %d variables across %d forms", total_vars, len(json_files))

    if dry_run:
        return {
            "files_found": len(json_files),
            "total_variables": total_vars,
            "within_file_duplicates_removed": total_within_dupes,
        }

    # Cross-form dedup
    modified = clean_duplicate_variables(json_files)
    cross_dupes = 0
    if modified:
        for filename, cleaned_data in modified.items():
            atomic_write_json(src / filename, cleaned_data, prefix=NAMED_TEMP_PREFIX)
            cross_dupes += 1

    # Validate depends_on
    broken_refs = validate_depends_on(json_files)
    if broken_refs:
        log.warning("%d broken depends_on references:", len(broken_refs))
        for fname, vn, dep in broken_refs:
            log.warning("%s: %s -> %s (MISSING)", fname, vn, dep)

    return {
        "files_found": len(json_files),
        "total_variables": total_vars,
        "within_file_duplicates_removed": total_within_dupes,
        "cross_form_duplicates_removed": cross_dupes,
        "broken_refs": broken_refs,
    }


# --- Single PDF processing ---


def process_single_pdf(
    pdf_path: Path,
    output_dir: Path,
    client: Any,
    model: str,
    *,
    provider: str = "anthropic",
    **kw: Any,
) -> tuple[bool, int, str | None]:
    """Extract one PDF into structured JSON.

    Produces ``{stem}_variables.json``.

    Args:
        pdf_path: Path to the annotated PDF file.
        output_dir: Output directory.
        client: Initialized LLM client (Anthropic or Google).
        model: Model identifier.
        provider: ``"anthropic"`` or ``"google"``.
        **kw: Extra provider kwargs (e.g. ``types`` for Google).

    Returns:
        ``(success, variable_count, error_message)``.
    """
    start = time.time()
    stem = pdf_path.stem

    try:
        variables_json = _extract_variables_from_pdf(provider, client, pdf_path, model, **kw)

        var_count = len(variables_json.get("variables", {}))
        if var_count == 0:
            log.warning("No variables extracted from %s", pdf_path.name)
            return False, 0, None

        # Within-file dedup (catch case-insensitive collisions from LLM)
        dedup_result = remove_within_file_duplicates(variables_json, dry_run=False)
        n_deduped = dedup_result.get("duplicates_removed", 0)
        if n_deduped and "cleaned_data" in dedup_result:
            variables_json = dedup_result["cleaned_data"]
            var_count = len(variables_json.get("variables", {}))
            log.info("Within-file dedup for %s: removed %d duplicate(s)", pdf_path.name, n_deduped)

        json_output = output_dir / f"{stem}{JSON_VARIABLES_SUFFIX}"
        atomic_write_json(json_output, variables_json, prefix=NAMED_TEMP_PREFIX)

        elapsed = time.time() - start
        vlog.detail(f"✓ {pdf_path.name}: {var_count} variables ({elapsed:.1f}s)")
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


# --- Result helper ---


def _empty_result(
    files_found: int = 0,
    errors: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Return a zero-count result dict for early exits."""
    return {
        RESULT_FILES_FOUND: files_found,
        RESULT_FILES_CREATED: 0,
        RESULT_FILES_SKIPPED: 0,
        RESULT_TOTAL_CHUNKS: 0,
        RESULT_DUPLICATES_CLEANED: 0,
        RESULT_ERRORS: errors or [],
        RESULT_PROCESSING_TIME: 0,
    }


# --- Main orchestration ---


def extract_pdfs_to_jsonl(
    pdf_dir: Path | None = None,
    output_dir: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Extract all annotated PDFs into structured JSON outputs.

    Discovers PDFs, initializes one LLM client, and writes per-form
    structured JSON (``_variables.json``) files.

    .. note::
       Despite its name (kept for backward compatibility), this function now
       writes **only** JSON.

    Args:
        pdf_dir: Directory containing annotated PDFs.
            Defaults to ``config.ANNOTATED_PDFS_DIR``.
        output_dir: Output directory.
            Defaults to ``config.PDF_EXTRACTIONS_DIR``.
        force: If True, reprocess all files even if output exists.

    Returns:
        Dict with keys: files_found, files_created, files_skipped,
        variables_extracted, duplicates_cleaned, errors, processing_time.
    """
    overall_start = time.time()

    src_dir = Path(pdf_dir) if pdf_dir else Path(config.ANNOTATED_PDFS_DIR)
    dest_dir = Path(output_dir) if output_dir else Path(config.PDF_EXTRACTIONS_DIR)

    # Validate source
    if not src_dir.exists() or not src_dir.is_dir():
        msg = f"PDF directory not found: {src_dir}"
        log.error(msg)
        print(f"ERROR: {msg}")
        return _empty_result(errors=[{"file": "", "error": msg}])

    # Discover PDFs (ignore hidden/system junk files)
    pdf_files = sorted(
        p
        for p in src_dir.glob(PDF_PATTERN)
        if not p.name.startswith(".") and not p.name.startswith("~")
    )
    if not pdf_files:
        log.warning(f"No PDF files found in {src_dir}")
        print(f"No PDF files found in {src_dir}")
        return _empty_result()

    print(f"Found {len(pdf_files)} annotated PDFs to extract...")
    log.info(f"Found {len(pdf_files)} PDFs in {src_dir}")
    vlog.detail(f"Source: {src_dir}, Output: {dest_dir}")

    dest_dir.mkdir(parents=True, exist_ok=True)

    # Initialize LLM provider
    provider = "anthropic"
    extras: dict[str, Any] = {}
    try:
        provider, client, model, extras = _resolve_pdf_provider()
        log.info("PDF extraction: provider=%s, model=%s", provider, model)
        print(f"  Using {provider}: {model}")
    except (ImportError, ValueError) as e:
        msg = f"Failed to initialize LLM client: {e}"
        log.error(msg)
        print(f"ERROR: {msg}")
        return _empty_result(
            files_found=len(pdf_files),
            errors=[{"file": "", "error": msg}],
        )

    total_vars, files_created, files_skipped = 0, 0, 0
    errors: list[dict[str, str]] = []

    with vlog.file_processing("PDF extraction", total_records=len(pdf_files)):
        for idx, pdf_path in enumerate(pdf_files, 1):
            json_out = dest_dir / f"{pdf_path.stem}{JSON_VARIABLES_SUFFIX}"

            if not force and json_out.exists() and check_json_integrity(json_out):
                files_skipped += 1
                print(
                    f"  ⊙ [{idx}/{len(pdf_files)}] Skipping {pdf_path.name} (valid output exists)"
                )
                continue

            print(f"  → [{idx}/{len(pdf_files)}] Extracting {pdf_path.name}")

            success, count, error_msg = process_single_pdf(
                pdf_path,
                dest_dir,
                client,
                model,
                provider=provider,
                **extras,
            )

            if success:
                files_created += 1
                total_vars += count
            elif error_msg:
                errors.append({"file": pdf_path.name, "error": error_msg})

            # Rate-limit between API calls
            if idx < len(pdf_files) and success:
                time.sleep(INTER_PDF_DELAY)

    # Post-extraction: cross-form duplicate variable removal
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

    # Post-extraction: validate depends_on references
    broken_refs = validate_depends_on(all_json_outputs)
    if broken_refs:
        print(f"\n  ⚠ {len(broken_refs)} broken depends_on references:")
        for fname, vn, dep in broken_refs:
            print(f"      {fname}: {vn} → {dep} (MISSING)")
    else:
        print("    ✓ No broken depends_on references")

    elapsed = time.time() - overall_start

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
        str(config.STUDY_NAME),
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


# --- CLI ---

if __name__ == "__main__":
    try:
        log.setup_logging(
            module_name=MODULE_LOGGER,
            log_level=getattr(config, "LOG_LEVEL", "INFO"),
        )

        import argparse

        parser = argparse.ArgumentParser(
            description="Extract annotated study PDFs using LLM document understanding"
        )
        parser.add_argument(
            "--pdf-dir",
            type=Path,
            default=None,
            help=f"PDF source directory (default: {config.ANNOTATED_PDFS_DIR})",
        )
        parser.add_argument(
            "--output-dir", type=Path, default=None, help="Output directory for JSON files"
        )
        parser.add_argument("--force", action="store_true", help="Force reprocessing of all files")
        parser.add_argument(
            "--clean-only",
            action="store_true",
            help="Run dedup + validation on existing JSONs (no LLM extraction)",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would change without writing files (use with --clean-only)",
        )
        args = parser.parse_args()

        if args.clean_only:
            result = clean_existing_jsons(
                json_dir=args.output_dir or Path(config.PDF_EXTRACTIONS_DIR),
                dry_run=args.dry_run,
            )
            sys.exit(1 if result.get("error") else 0)

        result = extract_pdfs_to_jsonl(
            pdf_dir=args.pdf_dir,
            output_dir=args.output_dir,
            force=args.force,
        )

        sys.exit(1 if result[RESULT_ERRORS] else 0)

    except KeyboardInterrupt:
        print("\n⚠ Extraction cancelled by user")
        sys.exit(130)
    except Exception as e:
        log.error(f"Fatal error: {e}")
        print(f"\n✗ Fatal error: {e}")
        sys.exit(1)
