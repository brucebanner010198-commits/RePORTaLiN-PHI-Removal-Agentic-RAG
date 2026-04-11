"""Tool registry for the RePORTaLiN agentic RAG system.

All tools enforce output-zone boundaries — they never access raw data.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import config
from scripts.security.secure_env import assert_output_zone

logger = logging.getLogger(__name__)


def get_study_variables(query: str | None = None) -> list[dict[str, Any]]:
    """Retrieve study variable definitions from the trio bundle.

    Args:
        query: Optional regex pattern to filter variables by name.

    Returns:
        List of variable definition dicts.
    """
    variables_path = config.TRIO_BUNDLE_DIR / "data_dictionary_mappings"
    assert_output_zone(variables_path)

    results: list[dict[str, Any]] = []
    if not variables_path.exists():
        logger.warning("Dictionary mappings not found: %s", variables_path)
        return results

    pattern = re.compile(query, re.IGNORECASE) if query else None

    for json_file in sorted(variables_path.glob("*.json")):
        try:
            with open(json_file, encoding="utf-8") as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, OSError):
            continue

        entries = data if isinstance(data, list) else [data]
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = entry.get("variable_name", "")
            if pattern is None or pattern.search(name):
                results.append(entry)

    logger.debug("get_study_variables(%s) → %d results", query, len(results))
    return results


def get_dataset_summary() -> dict[str, Any]:
    """Return summary statistics for all datasets in the trio bundle.

    Returns structural info only — no raw PHI values.
    """
    datasets_dir = config.TRIO_DATASETS_DIR
    assert_output_zone(datasets_dir)

    summary: dict[str, Any] = {"datasets": [], "total_records": 0, "total_files": 0}

    if not datasets_dir.exists():
        return summary

    for jsonl_file in sorted(datasets_dir.glob("*.jsonl")):
        record_count = 0
        columns: set[str] = set()
        with open(jsonl_file, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                    columns.update(record.keys())
                    record_count += 1
                except json.JSONDecodeError:
                    continue

        summary["datasets"].append(
            {
                "file": jsonl_file.name,
                "records": record_count,
                "columns": sorted(columns),
                "column_count": len(columns),
            }
        )
        summary["total_records"] += record_count
        summary["total_files"] += 1

    return summary


def get_pdf_forms() -> list[dict[str, Any]]:
    """List available PDF form extractions from the trio bundle."""
    pdf_dir = config.PDF_EXTRACTIONS_DIR
    assert_output_zone(pdf_dir)

    forms: list[dict[str, Any]] = []
    if not pdf_dir.exists():
        return forms

    for json_file in sorted(pdf_dir.glob("*.json")):
        try:
            with open(json_file, encoding="utf-8") as fh:
                data = json.load(fh)
            form_info: dict[str, Any] = {
                "file": json_file.name,
                "form_name": json_file.stem,
            }
            if isinstance(data, list):
                form_info["variable_count"] = len(data)
            elif isinstance(data, dict):
                form_info["variable_count"] = len(data.get("variables", data))
            forms.append(form_info)
        except (json.JSONDecodeError, OSError):
            continue

    return forms
