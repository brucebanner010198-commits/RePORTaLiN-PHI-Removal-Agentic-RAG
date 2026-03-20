"""Canonical per-form schema builder for RePORTaLiN.

This module builds deterministic per-form ``.schema.json`` artifacts by fusing:

- dictionary JSONL for variable names, labels, types, and table identity
- PDF extraction JSONL for form code, title, version clues, and field context

The flat variable registry remains the primary lookup artifact. Per-form schemas
are an enriched companion artifact for UI and form-specific inspection.

Design rules:
  - Deterministic ordering across runs.
  - PDF content may enrich known variables but must not invent new ones.
  - Malformed JSON source input fails fast.
  - Final schema writes are atomic.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any

from scripts.utils import logging_system as log

__all__ = ["FormSchemaBuilderError", "build_form_schemas"]


class FormSchemaBuilderError(ValueError):
    """Raised when dictionary or PDF schema-source JSONL is malformed."""


ATOMIC_WRITE_SUFFIX = ".tmp"
NAMED_TEMP_PREFIX = "reportalin_form_schema_"


def _atomic_write_json(output_path: Path, payload: dict[str, Any]) -> None:
    """Write a JSON document atomically using a named temporary sibling file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output_path.parent,
            prefix=NAMED_TEMP_PREFIX,
            suffix=ATOMIC_WRITE_SUFFIX,
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            fh.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        tmp_path.replace(output_path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _load_json_object_line(line: str, *, source_path: Path, line_number: int) -> dict[str, Any]:
    """Parse one JSONL line and require a top-level JSON object."""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise FormSchemaBuilderError(
            f"Malformed JSON in {source_path} at line {line_number}: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise FormSchemaBuilderError(
            f"Non-object JSON record in {source_path} at line {line_number}"
        )
    return payload


def _load_dictionary_by_table(jsonl_dir: Path) -> dict[str, list[dict[str, Any]]]:
    """Group dictionary variables by their source table.

    Returns:
        Mapping of table_name → list of variable records.
    """
    tables: dict[str, list[dict[str, Any]]] = {}
    for jf in sorted(jsonl_dir.rglob("*.jsonl")):
        # Infer table name from parent directory or file
        table_name = jf.parent.name if jf.parent.name != jsonl_dir.name else jf.stem
        with open(jf, encoding="utf-8") as fh:
            for line_number, line in enumerate(fh, start=1):
                line = line.strip()
                if not line:
                    continue
                rec = _load_json_object_line(line, source_path=jf, line_number=line_number)
                var_name = (
                    rec.get("Variable")
                    or rec.get("variable")
                    or rec.get("Question Short Name (Databank Fieldname)")
                )
                if not var_name or not isinstance(var_name, str):
                    continue
                tbl = rec.get("Table") or rec.get("table") or rec.get("__table__") or table_name
                tables.setdefault(tbl, []).append(rec)
    return tables


def _extract_form_metadata(pdf_jsonl: Path) -> dict[str, Any]:
    """Extract form code, title, and version from a PDF JSONL file.

    Returns dict with keys: form_code, form_title, version, full_text.
    """
    form_code = ""
    form_title = ""
    version = ""
    full_text_parts: list[str] = []

    with open(pdf_jsonl, encoding="utf-8") as fh:
        for line_number, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            rec = _load_json_object_line(line, source_path=pdf_jsonl, line_number=line_number)
            text = rec.get("text", "")
            if isinstance(text, str) and text:
                full_text_parts.append(text)
            if not form_code:
                form_code = rec.get("form_code") or ""
            if not form_title:
                form_title = rec.get("form_title") or ""

    full_text = "\n".join(full_text_parts)

    # Try to extract version from filename or text
    if not version:
        m = re.search(r"v\s*(\d+\.\d+)", pdf_jsonl.stem, re.IGNORECASE)
        if m:
            version = f"v{m.group(1)}"

    return {
        "form_code": form_code,
        "form_title": form_title,
        "version": version,
        "full_text": full_text,
    }


def _match_pdf_to_table(
    pdf_stem: str,
    table_names: list[str],
) -> str | None:
    """Heuristically match a PDF filename stem to a dictionary table name.

    Uses form code extraction (e.g., '1A' from '1A Index Case Screening v1.0')
    and fuzzy stem matching against table names.
    """
    # Extract form code from PDF stem (e.g., "1A", "12B", "99A")
    m = re.match(r"^(\d{1,2}[A-Za-z]?)\b", pdf_stem.strip())
    code = m.group(1).upper() if m else ""

    # Normalize PDF stem for comparison
    pdf_norm = re.sub(r"\s*v\d+\.\d+$", "", pdf_stem, flags=re.IGNORECASE).strip().lower()

    for tbl in table_names:
        tbl_lower = tbl.lower()
        # Direct code match at start of table name
        tbl_code_m = re.match(r"^(\d{1,2}[A-Za-z]?)\b", tbl.strip())
        if tbl_code_m and tbl_code_m.group(1).upper() == code and code:
            return tbl
        # Substring match
        if pdf_norm and pdf_norm in tbl_lower:
            return tbl
        if tbl_lower and tbl_lower in pdf_norm:
            return tbl

    return None


def _extract_allowed_values(text: str, var_name: str) -> list[str] | None:
    """Try to extract allowed values for a variable from PDF full text.

    Looks for patterns like:
        - "Yes / No" near the variable name
        - Checkbox-style options
    Returns None if no values detected.
    """
    # Find text near the variable name
    pattern = re.compile(
        rf"\b{re.escape(var_name)}\b[^\n]{{0,200}}",
        re.IGNORECASE,
    )
    match = pattern.search(text)
    if not match:
        return None

    context = match.group(0)

    # Check for Yes/No pattern
    if re.search(r"\bYes\b.*\bNo\b", context, re.IGNORECASE):
        return ["Yes", "No"]

    # Check for Male/Female
    if re.search(r"\bMale\b.*\bFemale\b", context, re.IGNORECASE):
        return ["Male", "Female"]

    return None


def _build_field_entry(
    rec: dict[str, Any],
    pdf_text: str,
) -> dict[str, Any]:
    """Build a single field entry for the form schema."""
    var_name = (
        rec.get("Variable")
        or rec.get("variable")
        or rec.get("Question Short Name (Databank Fieldname)")
        or ""
    ).strip()
    label = (rec.get("Label") or rec.get("label") or rec.get("Question") or "").strip()
    var_type = (rec.get("Type") or rec.get("type") or "").strip()

    # Try to get allowed values from dictionary first
    allowed = rec.get("Allowed_Values") or rec.get("allowed_values")
    if isinstance(allowed, str) and allowed.strip():
        allowed = [v.strip() for v in allowed.split(",") if v.strip()]
    elif not isinstance(allowed, list):
        # Fall back to PDF text extraction
        allowed = _extract_allowed_values(pdf_text, var_name)

    # Build notes from type info and any extra dictionary fields
    notes_parts: list[str] = []
    if var_type:
        notes_parts.append(f"Type: {var_type}")
    for extra_key in ("Notes", "notes", "Comment", "comment"):
        extra = rec.get(extra_key)
        if extra and isinstance(extra, str) and extra.strip():
            notes_parts.append(extra.strip())

    return {
        "name": var_name,
        "description": label or None,
        "allowed_values": allowed if allowed else None,
        "notes": "; ".join(notes_parts) if notes_parts else None,
    }


def build_form_schemas(
    dictionary_jsonl_dir: str | Path,
    pdf_jsonl_dir: str | Path,
    output_dir: str | Path,
) -> list[Path]:
    """Build per-form variable schemas from dictionary + PDF JSONL.

    For each PDF form, finds the matching dictionary table and produces
    a `.schema.json` file fusing both sources.

    Args:
        dictionary_jsonl_dir: Path to dictionary JSONL (e.g., output/{study}/trio_bundle/data_dictionary_mappings/).
        pdf_jsonl_dir: Path to flat PDF JSONL dir (e.g., output/{study}/trio_bundle/pdf_extractions/).
        output_dir: Output directory for .schema.json files.

    Returns:
        List of paths to created schema files.
    """
    dictionary_jsonl_dir = Path(dictionary_jsonl_dir)
    pdf_jsonl_dir = Path(pdf_jsonl_dir)
    output_dir = Path(output_dir)

    if not dictionary_jsonl_dir.is_dir():
        raise FileNotFoundError(f"Dictionary JSONL directory not found: {dictionary_jsonl_dir}")
    if not pdf_jsonl_dir.is_dir():
        raise FileNotFoundError(f"PDF JSONL directory not found: {pdf_jsonl_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)

    # Load dictionary grouped by table
    dict_tables = _load_dictionary_by_table(dictionary_jsonl_dir)
    table_names = list(dict_tables.keys())

    log.info(
        "Building form schemas: %d dictionary tables, scanning %s for PDFs",
        len(table_names),
        pdf_jsonl_dir,
    )

    created: list[Path] = []

    # Process each PDF JSONL file
    for pdf_jsonl in sorted(pdf_jsonl_dir.glob("*.jsonl")):
        meta = _extract_form_metadata(pdf_jsonl)
        form_code = meta["form_code"]
        form_title = meta["form_title"]
        version = meta["version"] or "v1.0"
        full_text = meta["full_text"]

        # Match to dictionary table
        matched_table = _match_pdf_to_table(pdf_jsonl.stem, table_names)

        # Build form label
        if form_code and form_title:
            form_label = f"Form {form_code} - {form_title}"
        elif form_title:
            form_label = form_title
        else:
            form_label = pdf_jsonl.stem

        # Build fields from dictionary records (if matched)
        fields: list[dict[str, Any]] = []
        if matched_table and matched_table in dict_tables:
            sorted_records = sorted(
                dict_tables[matched_table],
                key=lambda rec: ((rec.get("Variable") or rec.get("variable") or "").casefold()),
            )
            for rec in sorted_records:
                fields.append(_build_field_entry(rec, full_text))

        schema: dict[str, Any] = {
            "form": form_label,
            "version": version,
            "fields": fields,
        }

        # Output filename: sanitize stem
        safe_stem = re.sub(r"[^\w\s-]", "", pdf_jsonl.stem).strip().replace(" ", "_")
        out_path = output_dir / f"{safe_stem}.schema.json"
        _atomic_write_json(out_path, schema)
        created.append(out_path)

    log.success("Form schema builder complete: %d schemas written to %s", len(created), output_dir)

    return created
