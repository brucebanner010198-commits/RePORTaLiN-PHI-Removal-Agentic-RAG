"""Canonical Trio bundle builder for RePORTaLiN.

This module assembles the deterministic, study-scoped Trio bundle
from clean extraction legs:

- dictionary JSONL under ``output/{STUDY}/trio_bundle/data_dictionary_mappings/``
- PDF extraction JSON under ``output/{STUDY}/trio_bundle/pdf_extractions/``
  (``*_variables.json`` — one JSON object per file; optional when
  ``pdf_required=False``)
- (optional) dataset JSONL under ``output/{STUDY}/trio_bundle/datasets/``

The output is a single manifest at:

    output/{STUDY}/trio_bundle/manifest.jsonl

Design rules:
  - Deterministic ordering across runs.
  - Fail fast on missing, empty, or malformed source inputs.
  - Zone guards enforce filesystem boundaries (no raw data access).
  - One JSON object per output line.
  - Manifest writes are atomic.
  - Manifest includes integrity hash for downstream verification.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, cast

from tqdm import tqdm

import config
from __version__ import __version__ as _pipeline_version
from scripts.extraction.io import atomic_write_jsonl
from scripts.extraction.io.jsonl_reader import JSONLParseError, load_json_object_line
from scripts.security.secure_env import assert_not_raw, assert_output_zone
from scripts.utils import logging_system as log

__all__ = [
    "TrioBundleError",
    "TrioBundleManifest",
    "TrioBundleRecord",
    "build_initial_trio_bundle",
    "load_trio_bundle_manifest",
]

MANIFEST_FILENAME = "manifest.jsonl"
NAMED_TEMP_PREFIX = config.TEMP_PREFIX_TRIO_BUNDLE
ALLOWED_SOURCE_LEGS = frozenset({"dictionary", "pdf", "dataset"})


def _atomic_write_jsonl_lines(output_path: Path, lines: Iterable[dict[str, Any]]) -> None:
    """Write JSONL lines atomically via shared :mod:`scripts.extraction.io` helper."""
    atomic_write_jsonl(
        output_path,
        lines,
        sort_keys=True,
        prefix=NAMED_TEMP_PREFIX,
    )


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
        Deterministic SHA-256 hex digest (first 32 chars) of the
        serialized record content.  Enables integrity checks.
    content : dict
        The original JSONL record (dictionary or PDF), stored verbatim.
    """

    source_leg: str
    source_file: str
    record_index: int
    record_hash: str
    content: dict[str, Any] = field(default_factory=lambda: {})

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
    dataset_record_count: int = 0
    dataset_included: bool = False
    records: list[TrioBundleRecord] = field(default_factory=lambda: [])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _hash_record(record: dict[str, Any]) -> str:
    """Deterministic SHA-256 hash (first 32 hex chars) of *record*."""
    canonical = json.dumps(record, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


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

    # PDF leg uses *_variables.json (one JSON object per file);
    # dictionary and dataset legs use *.jsonl (one JSON object per line).
    if leg_name == "pdf":
        json_files = sorted(leg_dir.rglob("*_variables.json"))
        for json_path in tqdm(
            json_files,
            desc=f"Collecting {leg_name} JSON",
            unit="file",
            file=sys.stdout,
            dynamic_ncols=True,
            leave=True,
            bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]",
        ):
            if json_path.name.startswith(".") or json_path.name.startswith("~"):
                continue
            relative = str(json_path.relative_to(leg_dir))
            try:
                with json_path.open("r", encoding="utf-8") as fh:
                    raw = json.load(fh)
            except (json.JSONDecodeError, OSError) as exc:
                raise TrioBundleError(f"Failed to read PDF JSON file {json_path}: {exc}") from exc
            if not isinstance(raw, dict):
                raise TrioBundleError(f"PDF JSON file {json_path} does not contain a JSON object")
            content: dict[str, Any] = cast(dict[str, Any], raw)
            records.append(
                TrioBundleRecord(
                    source_leg=leg_name,
                    source_file=relative,
                    record_index=0,
                    record_hash=_hash_record(content),
                    content=content,
                )
            )
        log.info(
            "Collected %d records from %s leg (%d files)",
            len(records),
            leg_name,
            len(json_files),
        )
    else:
        jsonl_files = sorted(leg_dir.rglob("*.jsonl"))
        for jsonl_path in tqdm(
            jsonl_files,
            desc=f"Collecting {leg_name} JSONL",
            unit="file",
            file=sys.stdout,
            dynamic_ncols=True,
            leave=True,
            bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]",
        ):
            relative = str(jsonl_path.relative_to(leg_dir))
            record_seq = 0
            with jsonl_path.open("r", encoding="utf-8") as fh:
                for idx, line in enumerate(fh, start=1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        content = load_json_object_line(
                            line, source_path=jsonl_path, line_number=idx
                        )
                    except JSONLParseError as exc:
                        raise TrioBundleError(str(exc)) from exc
                    records.append(
                        TrioBundleRecord(
                            source_leg=leg_name,
                            source_file=relative,
                            record_index=record_seq,
                            record_hash=_hash_record(content),
                            content=content,
                        )
                    )
                    record_seq += 1
        log.info(
            "Collected %d records from %s leg (%d files)",
            len(records),
            leg_name,
            len(jsonl_files),
        )

    return records


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


class TrioBundleError(Exception):
    """Raised when bundle construction cannot proceed."""


def _compute_manifest_hash(records: list[TrioBundleRecord]) -> str:
    """SHA-256 hex digest of concatenated record hashes (in current order)."""
    combined = "".join(r.record_hash for r in records)
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()


def _check_duplicates(records: list[TrioBundleRecord]) -> None:
    """Log warnings for duplicate record hashes after sort."""
    seen: dict[str, TrioBundleRecord] = {}
    for rec in records:
        if rec.record_hash in seen:
            prev = seen[rec.record_hash]
            if prev.source_file == rec.source_file and prev.record_index == rec.record_index:
                log.warning(
                    "Exact duplicate record: hash=%s file=%s index=%d",
                    rec.record_hash,
                    rec.source_file,
                    rec.record_index,
                )
            else:
                log.warning(
                    "Hash collision across provenance: hash=%s (%s:%s:%d vs %s:%s:%d)",
                    rec.record_hash,
                    prev.source_leg,
                    prev.source_file,
                    prev.record_index,
                    rec.source_leg,
                    rec.source_file,
                    rec.record_index,
                )
        else:
            seen[rec.record_hash] = rec


def build_initial_trio_bundle(
    study_name: str,
    dictionary_dir: str | Path,
    pdf_dir: str | Path,
    output_dir: str | Path,
    *,
    dataset_dir: str | Path | None = None,
    pdf_required: bool = True,
) -> tuple[Path, TrioBundleManifest]:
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
    pdf_required : bool
        If ``False``, an empty *pdf_dir* emits a warning instead of
        raising ``TrioBundleError``.  Default ``True`` preserves
        backward compatibility.

    Returns
    -------
    tuple[Path, TrioBundleManifest]
        Absolute path to the written ``manifest.jsonl`` and the
        populated manifest object.

    Raises
    ------
    TrioBundleError
        If *dictionary_dir* does not exist or contains zero JSONL
        records, or if *pdf_dir* fails the same checks while
        *pdf_required* is ``True``.
    ZoneViolationError
        If any source directory is under ``data/raw/`` or the output
        directory is outside ``output/``.
    """
    dictionary_dir = Path(dictionary_dir)
    pdf_dir = Path(pdf_dir)
    output_dir = Path(output_dir)

    # ── Zone guard: enforce filesystem boundaries ──
    assert_not_raw(dictionary_dir)
    assert_not_raw(pdf_dir)
    assert_output_zone(output_dir)

    # ── Fail-fast: validate source directories ──
    if not dictionary_dir.is_dir():
        raise TrioBundleError(
            f"Dictionary output directory not found: {dictionary_dir}\n"
            f"Expected: output/{study_name}/trio_bundle/data_dictionary_mappings/"
        )
    # ── Collect records from each leg ──
    dict_records = _collect_leg("dictionary", dictionary_dir)

    # ── Collect PDF records ──
    pdf_records: list[TrioBundleRecord] = []
    if pdf_dir.is_dir():
        pdf_records = _collect_leg("pdf", pdf_dir)
    elif pdf_required:
        raise TrioBundleError(
            f"PDF output directory not found: {pdf_dir}\n"
            f"Expected: output/{study_name}/trio_bundle/pdf_extractions/"
        )
    else:
        log.warning(
            "PDF output directory not found: %s — study forms will not be included in bundle",
            pdf_dir,
        )

    if not dict_records:
        raise TrioBundleError(f"Dictionary directory contains no JSONL records: {dictionary_dir}")
    if not pdf_records and pdf_required:
        raise TrioBundleError(f"PDF directory contains no JSONL records: {pdf_dir}")
    elif not pdf_records:
        log.warning(
            "PDF directory contains no JSONL records: %s — study forms will not be included in bundle",
            pdf_dir,
        )

    # ── Optional dataset leg (post-sanitization) ──
    dataset_records: list[TrioBundleRecord] = []
    has_datasets = False
    if dataset_dir is not None:
        ds_path = Path(dataset_dir)
        assert_not_raw(ds_path)
        if ds_path.is_dir() and list(ds_path.glob("**/*.jsonl")):
            dataset_records = _collect_leg("dataset", ds_path)
            has_datasets = bool(dataset_records)

    # ── Assemble manifest ──
    all_records = dict_records + pdf_records + dataset_records
    manifest = TrioBundleManifest(
        study_name=study_name,
        dictionary_record_count=len(dict_records),
        pdf_record_count=len(pdf_records),
        dataset_record_count=len(dataset_records),
        dataset_included=has_datasets,
        records=all_records,
    )
    manifest.records.sort(key=lambda rec: (rec.source_leg, rec.source_file, rec.record_index))

    # ── Duplicate detection (log only, no removal) ──
    _check_duplicates(manifest.records)

    # ── Compute manifest integrity hash ──
    manifest_hash = _compute_manifest_hash(manifest.records)

    # ── Write manifest.jsonl ──
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / MANIFEST_FILENAME

    header: dict[str, Any] = {
        "_type": "header",
        "manifest_version": 1,
        "study_name": manifest.study_name,
        "dictionary_record_count": manifest.dictionary_record_count,
        "pdf_record_count": manifest.pdf_record_count,
        "dataset_record_count": manifest.dataset_record_count,
        "dataset_included": manifest.dataset_included,
        "total_records": len(manifest.records),
        "manifest_hash": manifest_hash,
        "built_at": datetime.datetime.now(datetime.UTC).isoformat(),
        "pipeline_version": _pipeline_version,
    }
    lines: list[dict[str, Any]] = [header]
    lines.extend({"_type": "record", **rec.to_dict()} for rec in manifest.records)
    _atomic_write_jsonl_lines(manifest_path, lines)

    return manifest_path, manifest


# ---------------------------------------------------------------------------
# Manifest loader
# ---------------------------------------------------------------------------


def load_trio_bundle_manifest(manifest_path: str | Path) -> TrioBundleManifest:
    """Load and validate a Trio bundle manifest from disk.

    Parameters
    ----------
    manifest_path : str | Path
        Path to ``manifest.jsonl``.

    Returns
    -------
    TrioBundleManifest
        Populated manifest with all records.

    Raises
    ------
    TrioBundleError
        If the file is missing, the header is invalid, the manifest
        version is unsupported, or the integrity hash does not match.
    """
    manifest_path = Path(manifest_path)
    if not manifest_path.is_file():
        raise TrioBundleError(f"Manifest file not found: {manifest_path}")

    with manifest_path.open("r", encoding="utf-8") as fh:
        lines = [line.strip() for line in fh if line.strip()]

    if not lines:
        raise TrioBundleError(f"Manifest file is empty: {manifest_path}")

    # ── Parse header (line 1) ──
    try:
        header_raw: Any = json.loads(lines[0])
    except json.JSONDecodeError as exc:
        raise TrioBundleError(f"Invalid JSON in manifest header: {exc}") from exc

    if not isinstance(header_raw, dict):
        raise TrioBundleError("Manifest header is not a JSON object")
    header: dict[str, Any] = cast(dict[str, Any], header_raw)
    if header.get("_type") != "header":
        raise TrioBundleError(
            f"Manifest header missing or invalid _type: expected 'header', "
            f"got {header.get('_type')!r}"
        )

    version = header.get("manifest_version")
    if version != 1:
        raise TrioBundleError(
            f"Missing or unsupported manifest_version: expected 1, got {version!r}"
        )

    # ── Parse records (lines 2+) ──
    records: list[TrioBundleRecord] = []
    for idx, raw_line in enumerate(
        tqdm(
            lines[1:],
            desc="Loading manifest records",
            unit="rec",
            file=sys.stdout,
            dynamic_ncols=True,
            leave=True,
            bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]",
        ),
        start=2,
    ):
        try:
            data_raw: Any = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            raise TrioBundleError(f"Invalid JSON on manifest line {idx}: {exc}") from exc

        if not isinstance(data_raw, dict):
            raise TrioBundleError(f"Manifest line {idx} is not a JSON object")
        data: dict[str, Any] = cast(dict[str, Any], data_raw)
        if data.get("_type") != "record":
            raise TrioBundleError(
                f"Manifest line {idx}: expected _type='record', got {data.get('_type')!r}"
            )

        for required_field in ("source_leg", "source_file", "record_index", "record_hash"):
            if required_field not in data:
                raise TrioBundleError(
                    f"Manifest line {idx}: missing required field '{required_field}'"
                )

        records.append(
            TrioBundleRecord(
                source_leg=data["source_leg"],
                source_file=data["source_file"],
                record_index=data["record_index"],
                record_hash=data["record_hash"],
                content=data.get("content", {}),
            )
        )

    # ── Validate manifest integrity hash ──
    expected_hash = header.get("manifest_hash")
    if expected_hash is not None:
        actual_hash = _compute_manifest_hash(records)
        if actual_hash != expected_hash:
            raise TrioBundleError(
                f"Manifest integrity check failed: "
                f"expected hash {expected_hash}, computed {actual_hash}"
            )

    # ── Assemble TrioBundleManifest ──
    return TrioBundleManifest(
        study_name=header.get("study_name", ""),
        dictionary_record_count=header.get("dictionary_record_count", 0),
        pdf_record_count=header.get("pdf_record_count", 0),
        dataset_record_count=header.get("dataset_record_count", 0),
        dataset_included=header.get("dataset_included", False),
        records=records,
    )
