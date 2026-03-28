#!/usr/bin/env python3
"""Clean and deploy pre-extracted PDF variable JSONs to the canonical output.

This script handles the case where the LLM extraction step (Step 1b) has
already been completed externally (e.g. via the Jupyter notebook or a prior
pipeline run) and the ``*_variables.json`` files exist in a staging area
(typically ``tmp/extracted_variables/``).

It performs two operations on JSON files **only** (no JSONL):

1. **Within-file duplicate removal** — if the LLM produced the same variable
   abbreviation more than once inside a single form JSON (e.g. repeated
   header fields on multi-page forms), the richest definition is kept and
   extras are removed.  Cross-form duplicates (SUBJID, FID across forms)
   are intentionally **not** touched here — that is the registry builder's
   responsibility at Trio level (Step 4).

2. **Deploy to canonical output** — cleaned JSONs are written to
   ``output/{STUDY}/trio_bundle/pdf_extractions/`` so downstream pipeline
   steps (Trio bundle, variable registry, chunker) can consume them.

The LLM extraction step is completely skipped — this script assumes the JSON
files are already correct (including any manual fixes such as adding missing
variables like ``ICF`` to Form 1B).

Usage:
    $ python -m scripts.extraction.clean_pdf_variables
    $ python -m scripts.extraction.clean_pdf_variables --source tmp/extracted_variables
    $ python -m scripts.extraction.clean_pdf_variables --dry-run
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import config
from scripts.extraction.extract_pdf_data import (
    JSON_VARIABLES_SUFFIX,
    _variable_richness_score,
)
from scripts.extraction.io import FILE_ENCODING, atomic_write_json
from scripts.utils import logging_system as log

__all__ = ["clean_and_deploy_pdf_variables"]

NAMED_TEMP_PREFIX: str = "reportalin_clean_pdf_"

# Default staging location for pre-extracted JSONs
DEFAULT_SOURCE_DIR: str = "tmp/extracted_variables"


# ---------------------------------------------------------------------------
# Within-file duplicate removal (per-form only, not cross-form)
# ---------------------------------------------------------------------------


def remove_within_file_duplicates(
    json_file: Path,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Check a single form JSON for duplicate variable abbreviations.

    LLM extractions can sometimes produce the same abbreviation twice within
    a single form (e.g. repeated header fields on multi-page PDFs, or the
    model listing a variable under two sections).  When found, the richest
    definition (most fields populated) is kept and extras are removed.

    This does **not** touch cross-form duplicates (SUBJID appearing in
    Form 1A and Form 1B) — that dedup belongs to the registry builder.

    Args:
        json_file: Path to a single ``*_variables.json`` file.
        dry_run: If True, report only — don't modify.

    Returns:
        Dict with ``duplicates_removed`` (int), ``details`` (list), and
        optionally ``cleaned_data`` (the modified dict, only when not dry_run
        and changes were made).
    """
    try:
        with open(json_file, encoding=FILE_ENCODING) as fh:
            data = json.load(fh)
    except (json.JSONDecodeError, OSError) as e:
        return {"error": str(e), "duplicates_removed": 0, "details": []}

    variables = data.get("variables", {})
    if not variables:
        return {"duplicates_removed": 0, "details": []}

    # JSON dicts can't have duplicate keys at the Python level — json.load
    # silently keeps the last one.  But we can detect case-insensitive
    # collisions (e.g. "subjid" vs "SUBJID" in the same file).
    seen: dict[str, str] = {}  # casefold → first-seen canonical name
    case_dupes: list[tuple[str, str]] = []  # (kept, removed)

    for var_name in list(variables.keys()):
        folded = var_name.casefold()
        if folded in seen:
            canonical = seen[folded]
            # Compare richness — keep the one with more populated fields
            existing_score = _variable_richness_score(variables[canonical])
            new_score = _variable_richness_score(variables[var_name])
            if new_score > existing_score:
                # New one is richer — swap
                case_dupes.append((var_name, canonical))
                if not dry_run:
                    variables[canonical] = variables[var_name]
                    del variables[var_name]
                    # Update sections
                    for sec_data in data.get("sections", {}).values():
                        sec_vars = sec_data.get("variables", [])
                        if canonical in sec_vars and var_name in sec_vars:
                            sec_vars.remove(var_name)
                        elif var_name in sec_vars:
                            idx = sec_vars.index(var_name)
                            sec_vars[idx] = canonical
            else:
                case_dupes.append((canonical, var_name))
                if not dry_run:
                    del variables[var_name]
                    for sec_data in data.get("sections", {}).values():
                        sec_vars = sec_data.get("variables", [])
                        if var_name in sec_vars:
                            sec_vars.remove(var_name)
        else:
            seen[folded] = var_name

    result: dict[str, Any] = {
        "duplicates_removed": len(case_dupes),
        "details": [
            {"kept": kept, "removed": removed} for kept, removed in case_dupes
        ],
    }
    if case_dupes and not dry_run:
        result["cleaned_data"] = data

    return result


# ---------------------------------------------------------------------------
# Main orchestration
# ---------------------------------------------------------------------------


def clean_and_deploy_pdf_variables(
    source_dir: Path | str | None = None,
    output_dir: Path | str | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Clean pre-extracted PDF variable JSONs and deploy to canonical output.

    Skips the LLM extraction entirely — reads existing ``*_variables.json``
    files, removes within-file duplicates, and writes cleaned JSONs to the
    pipeline's canonical output directory.

    Cross-form duplicates (e.g. SUBJID appearing in every form) are
    intentionally preserved here — that deduplication is the registry
    builder's job at Trio level (Step 4).

    Args:
        source_dir: Directory containing ``*_variables.json`` files.
            Defaults to ``tmp/extracted_variables/``.
        output_dir: Canonical output directory.
            Defaults to ``config.PDF_EXTRACTIONS_DIR``.
        dry_run: If True, report what would happen without writing files.

    Returns:
        Summary dict with counts and details.
    """
    src = Path(source_dir) if source_dir else Path(config.BASE_DIR) / DEFAULT_SOURCE_DIR
    dest = Path(output_dir) if output_dir else Path(config.PDF_EXTRACTIONS_DIR)

    # Validate source
    if not src.exists() or not src.is_dir():
        print(f"ERROR: Source directory not found: {src}")
        return {"error": f"Source directory not found: {src}"}

    # Discover JSON files (exclude the notebook and any non-JSON)
    json_files = sorted(
        p for p in src.glob(f"*{JSON_VARIABLES_SUFFIX}")
        if not p.name.startswith(".") and not p.name.startswith("~")
    )

    if not json_files:
        print(f"No *_variables.json files found in {src}")
        return {"error": f"No JSON files found in {src}"}

    print(f"Found {len(json_files)} extracted variable JSONs in {src}")

    # ── Step 1: Within-file dedup ──
    print("\n  Step 1: Checking for within-file duplicate variables...")
    total_within_dupes = 0
    modified_files: dict[str, dict[str, Any]] = {}  # filename → cleaned data

    for fp in json_files:
        result = remove_within_file_duplicates(fp, dry_run=dry_run)
        if result.get("error"):
            print(f"    ⚠ {fp.name}: {result['error']}")
            continue
        n_dupes = result["duplicates_removed"]
        if n_dupes > 0:
            total_within_dupes += n_dupes
            print(f"    {fp.name}: removed {n_dupes} within-file duplicate(s)")
            for d in result["details"]:
                print(f"      kept {d['kept']}, removed {d['removed']}")
            if "cleaned_data" in result:
                modified_files[fp.name] = result["cleaned_data"]

    if total_within_dupes == 0:
        print("    ✓ No within-file duplicates found")

    # Count totals
    total_vars = 0
    for fp in json_files:
        if fp.name in modified_files:
            total_vars += len(modified_files[fp.name].get("variables", {}))
        else:
            with open(fp, encoding=FILE_ENCODING) as fh:
                data = json.load(fh)
            total_vars += len(data.get("variables", {}))

    print(f"    Total variables across {len(json_files)} forms: {total_vars}")

    if dry_run:
        print("\n  [DRY RUN] No files written.")
        return {
            "files_found": len(json_files),
            "total_variables": total_vars,
            "within_file_duplicates_removed": total_within_dupes,
        }

    # ── Step 2: Deploy to canonical output ──
    print(f"\n  Step 2: Deploying JSONs to {dest}")
    dest.mkdir(parents=True, exist_ok=True)

    files_written = 0
    for fp in json_files:
        out_path = dest / fp.name
        if fp.name in modified_files:
            atomic_write_json(out_path, modified_files[fp.name], prefix=NAMED_TEMP_PREFIX)
            files_written += 1
            print(f"    ✓ {fp.name} (cleaned)")
        else:
            shutil.copy2(fp, out_path)
            files_written += 1
            print(f"    ✓ {fp.name}")

    print(f"\n  Done: {files_written} JSON files deployed to {dest}")

    # Validate integrity of all output files
    print("\n  Validating output integrity...")
    total_vars_after = 0
    for fp in sorted(dest.glob(f"*{JSON_VARIABLES_SUFFIX}")):
        with open(fp, encoding=FILE_ENCODING) as fh:
            data = json.load(fh)
        total_vars_after += len(data.get("variables", {}))

    print(f"    {files_written} files, {total_vars_after} total variables")

    # Check for any broken depends_on references
    broken_refs = []
    for fp in sorted(dest.glob(f"*{JSON_VARIABLES_SUFFIX}")):
        with open(fp, encoding=FILE_ENCODING) as fh:
            data = json.load(fh)
        var_names = set(data.get("variables", {}).keys())
        for vn, vd in data.get("variables", {}).items():
            dep = vd.get("depends_on")
            if dep and dep not in var_names:
                broken_refs.append((fp.name, vn, dep))

    if broken_refs:
        print(f"\n  ⚠ Found {len(broken_refs)} broken depends_on references:")
        for fname, vn, dep in broken_refs:
            print(f"      {fname}: {vn} → {dep} (MISSING)")
    else:
        print("    ✓ No broken depends_on references")

    summary = {
        "files_written": files_written,
        "total_variables": total_vars_after,
        "within_file_duplicates_removed": total_within_dupes,
        "broken_refs": broken_refs,
        "output_dir": str(dest),
    }

    log.info(
        "[PDF CLEAN+DEPLOY] source=%s dest=%s files=%d vars=%d within_dupes=%d",
        src, dest, files_written, total_vars_after, total_within_dupes,
    )

    return summary


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import argparse
    import contextlib

    with contextlib.suppress(Exception):
        log.setup_logging(
            module_name="scripts.extraction.clean_pdf_variables",
            log_level=getattr(config, "LOG_LEVEL", "INFO"),
        )

    parser = argparse.ArgumentParser(
        description="Clean and deploy pre-extracted PDF variable JSONs"
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help=f"Source directory with *_variables.json (default: {DEFAULT_SOURCE_DIR})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=f"Output directory (default: {config.PDF_EXTRACTIONS_DIR})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would change without writing files",
    )
    args = parser.parse_args()

    result = clean_and_deploy_pdf_variables(
        source_dir=args.source,
        output_dir=args.output,
        dry_run=args.dry_run,
    )

    if result.get("error"):
        sys.exit(1)
    elif result.get("broken_refs"):
        sys.exit(2)
    else:
        sys.exit(0)
