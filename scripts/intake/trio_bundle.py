"""Canonical Trio bundle builder for RePORTaLiN.

This module assembles the deterministic, study-scoped pre-dataset Trio bundle
from the two clean extraction legs that already exist at this stage:

- dictionary JSONL under ``output/{STUDY}/trio_bundle/data_dictionary_mappings/``
- PDF extraction JSONL under ``output/{STUDY}/trio_bundle/pdf_extractions/``

It intentionally excludes dataset content. The output is a single manifest at:

    output/{STUDY}/trio_bundle/manifest.jsonl

Design rules:
  - Deterministic ordering across runs.
  - Dataset leg excluded explicitly.
  - Fail fast on missing, empty, or malformed source inputs.
  - One JSON object per output line.
  - Manifest writes are atomic.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "TrioBundleRecord",
    "TrioBundleManifest",
    "TrioBundleError",
    "build_initial_trio_bundle",
]

MANIFEST_FILENAME = "manifest.jsonl"
ATOMIC_WRITE_SUFFIX = ".tmp"
NAMED_TEMP_PREFIX = "reportalin_trio_bundle_"
ALLOWED_SOURCE_LEGS = frozenset({"dictionary", "pdf", "dataset"})


def _atomic_write_jsonl_lines(output_path: Path, lines: Iterable[dict[str, Any]]) -> None:
    """Write JSONL lines atomically using a named temporary sibling file."""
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
            for line in lines:
                fh.write(json.dumps(line, sort_keys=True, ensure_ascii=False) + "\n")
        tmp_path.replace(output_path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TrioBundleRecord:
    """One entry in the Trio bundle manifest.

    Attributes
    ----------
    source_leg : str
        ``"dictionary"`` or ``"pdf"``.  Identifies which Trio leg this
        record originates from.
    source_file : str
        Relative filename within the leg directory (e.g.
        ``"tblENROL/tblENROL_table.jsonl"``).
    record_index : int
        Zero-based index of this record within *source_file*.
    record_hash : str
        Deterministic SHA-256 hex digest (first 16 chars) of the
        serialized record content.  Enables integrity checks.
    content : dict
        The original JSONL record (dictionary or PDF), stored verbatim.
    """

    source_leg: str
    source_file: str
    record_index: int
    record_hash: str
    content: dict = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TrioBundleManifest:
    """Aggregated manifest for the initial Trio bundle.

    Attributes
    ----------
    study_name : str
        Active study identifier.
    dictionary_record_count : int
        Total records contributed by the dictionary leg.
    pdf_record_count : int
        Total records contributed by the PDF leg.
    dataset_included : bool
        Always ``False`` in Phase 4 — the dataset is explicitly excluded.
    records : list[TrioBundleRecord]
        Ordered list of all bundle records.
    """

    study_name: str
    dictionary_record_count: int = 0
    pdf_record_count: int = 0
    dataset_included: bool = False
    records: list[TrioBundleRecord] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _hash_record(record: dict) -> str:
    """Deterministic SHA-256 hash (first 16 hex chars) of *record*."""
    canonical = json.dumps(record, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _load_json_object_line(line: str, *, source_path: Path, line_number: int) -> dict[str, Any]:
    """Parse one JSONL line and require a top-level JSON object."""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise TrioBundleError(
            f"Malformed JSON in {source_path} at line {line_number}: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise TrioBundleError(f"Non-object JSON record in {source_path} at line {line_number}")
    return payload


def _collect_leg(
    leg_name: str,
    leg_dir: Path,
) -> list[TrioBundleRecord]:
    """Read all JSONL files under *leg_dir* and return bundle records.

    Files are discovered recursively and sorted for deterministic ordering.
    Within each file, records are numbered sequentially (0-based).
    """
    if leg_name not in ALLOWED_SOURCE_LEGS:
        raise TrioBundleError(f"Unsupported Trio leg: {leg_name}")
    if not leg_dir.is_dir():
        raise TrioBundleError(f"Trio leg directory not found: {leg_dir}")

    records: list[TrioBundleRecord] = []
    jsonl_files = sorted(leg_dir.rglob("*.jsonl"))

    for jsonl_path in jsonl_files:
        relative = str(jsonl_path.relative_to(leg_dir))
        with jsonl_path.open("r", encoding="utf-8") as fh:
            for idx, line in enumerate(fh, start=1):
                line = line.strip()
                if not line:
                    continue
                content = _load_json_object_line(line, source_path=jsonl_path, line_number=idx)
                records.append(
                    TrioBundleRecord(
                        source_leg=leg_name,
                        source_file=relative,
                        record_index=idx - 1,
                        record_hash=_hash_record(content),
                        content=content,
                    )
                )
    return records


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


class TrioBundleError(Exception):
    """Raised when bundle construction cannot proceed."""


def build_initial_trio_bundle(
    study_name: str,
    dictionary_dir: str | Path,
    pdf_dir: str | Path,
    output_dir: str | Path,
    *,
    dataset_dir: str | Path | None = None,
) -> Path:
    """Build the Trio bundle from dictionary, PDF, and optionally dataset legs.

    Parameters
    ----------
    study_name : str
        Active study identifier (e.g. ``"Indo-VAP"``).
    dictionary_dir : str | Path
        ``output/{STUDY}/trio_bundle/data_dictionary_mappings/``
    pdf_dir : str | Path
        ``output/{STUDY}/trio_bundle/pdf_extractions/``
    output_dir : str | Path
        ``output/{STUDY}/trio_bundle/``
        The manifest will be written here as ``manifest.jsonl``.
    dataset_dir : str | Path | None
        Optional ``output/{STUDY}/trio_bundle/datasets/``
        If provided and non-empty, datasets are included in the manifest.

    Returns
    -------
    Path
        Absolute path to the written ``manifest.jsonl``.

    Raises
    ------
    TrioBundleError
        If *dictionary_dir* or *pdf_dir* do not exist, or if either
        contains zero JSONL records.
    """
    dictionary_dir = Path(dictionary_dir)
    pdf_dir = Path(pdf_dir)
    output_dir = Path(output_dir)

    # ── Fail-fast: validate source directories ──
    if not dictionary_dir.is_dir():
        raise TrioBundleError(
            f"Dictionary output directory not found: {dictionary_dir}\n"
            f"Expected: output/{study_name}/trio_bundle/data_dictionary_mappings/"
        )
    if not pdf_dir.is_dir():
        raise TrioBundleError(
            f"PDF output directory not found: {pdf_dir}\n"
            f"Expected: output/{study_name}/trio_bundle/pdf_extractions/"
        )

    # ── Collect records from each leg ──
    dict_records = _collect_leg("dictionary", dictionary_dir)
    pdf_records = _collect_leg("pdf", pdf_dir)

    if not dict_records:
        raise TrioBundleError(f"Dictionary directory contains no JSONL records: {dictionary_dir}")
    if not pdf_records:
        raise TrioBundleError(f"PDF directory contains no JSONL records: {pdf_dir}")

    # ── Optional dataset leg (post-sanitization) ──
    dataset_records: list[TrioBundleRecord] = []
    has_datasets = False
    if dataset_dir is not None:
        ds_path = Path(dataset_dir)
        if ds_path.is_dir() and list(ds_path.glob("**/*.jsonl")):
            dataset_records = _collect_leg("dataset", ds_path)
            has_datasets = bool(dataset_records)

    # ── Assemble manifest ──
    all_records = dict_records + pdf_records + dataset_records
    manifest = TrioBundleManifest(
        study_name=study_name,
        dictionary_record_count=len(dict_records),
        pdf_record_count=len(pdf_records),
        dataset_included=has_datasets,
        records=all_records,
    )
    manifest.records.sort(key=lambda rec: (rec.source_leg, rec.source_file, rec.record_index))

    # ── Write manifest.jsonl ──
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / MANIFEST_FILENAME

    header = {
        "study_name": manifest.study_name,
        "dictionary_record_count": manifest.dictionary_record_count,
        "pdf_record_count": manifest.pdf_record_count,
        "dataset_record_count": len(dataset_records),
        "dataset_included": manifest.dataset_included,
        "total_records": len(manifest.records),
    }
    lines: list[dict[str, Any]] = [header]
    lines.extend(rec.to_dict() for rec in manifest.records)
    _atomic_write_jsonl_lines(manifest_path, lines)

    return manifest_path
