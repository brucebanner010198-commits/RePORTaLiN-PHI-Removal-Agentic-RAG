"""Initial Trio bundle skeleton — pre-dataset semantic/context layer.

Phase 4: Assemble a deterministic, study-scoped bundle from the two already-
completed extraction legs (dictionary and PDF) **without** any dataset content.

The bundle is a single JSONL manifest stored at::

    output/{STUDY}/clean/jsonl/trio_bundle/manifest.jsonl

Each line in the manifest is a JSON object referencing one source record with
provenance metadata (source leg, source file, record index).  The manifest
preserves source identity clearly — dictionary records and PDF records are
never flattened into one untraceable blob.

Design constraints
------------------
* **Determinism**: repeated runs with identical inputs produce byte-identical
  output (stable sort, no random IDs, no timestamps in artifact names).
* **Dataset exclusion**: this phase intentionally omits the dataset leg.
  No dataset paths are read; no placeholder entries are created.
* **Storage**: bundle artifacts live exclusively under the study-scoped
  ``output/{STUDY}/clean/jsonl/trio_bundle/`` directory — no duplicate
  root, no ``output/trio/`` path.
* **Fail-fast**: if either source leg directory is missing or empty the
  builder raises immediately rather than producing a partial bundle.

Public API
----------
``build_initial_trio_bundle(study_name, dictionary_dir, pdf_dir, output_dir)``
    → Path to the written ``manifest.jsonl``
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "TrioBundleRecord",
    "TrioBundleManifest",
    "build_initial_trio_bundle",
]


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


def _collect_leg(
    leg_name: str,
    leg_dir: Path,
) -> list[TrioBundleRecord]:
    """Read all JSONL files under *leg_dir* and return bundle records.

    Files are discovered recursively and sorted for deterministic ordering.
    Within each file, records are numbered sequentially (0-based).
    """
    records: list[TrioBundleRecord] = []
    jsonl_files = sorted(leg_dir.rglob("*.jsonl"))

    for jsonl_path in jsonl_files:
        relative = str(jsonl_path.relative_to(leg_dir))
        with jsonl_path.open("r", encoding="utf-8") as fh:
            for idx, line in enumerate(fh):
                line = line.strip()
                if not line:
                    continue
                content = json.loads(line)
                records.append(
                    TrioBundleRecord(
                        source_leg=leg_name,
                        source_file=relative,
                        record_index=idx,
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
) -> Path:
    """Build the initial (pre-dataset) Trio bundle skeleton.

    Parameters
    ----------
    study_name : str
        Active study identifier (e.g. ``"Indo-VAP"``).
    dictionary_dir : str | Path
        ``output/{STUDY}/clean/jsonl/data_dictionary_mappings/``
    pdf_dir : str | Path
        ``output/{STUDY}/clean/jsonl/pdf_extractions/``
    output_dir : str | Path
        ``output/{STUDY}/clean/jsonl/trio_bundle/``
        The manifest will be written here as ``manifest.jsonl``.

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
            f"Expected: output/{study_name}/clean/jsonl/data_dictionary_mappings/"
        )
    if not pdf_dir.is_dir():
        raise TrioBundleError(
            f"PDF output directory not found: {pdf_dir}\n"
            f"Expected: output/{study_name}/clean/jsonl/pdf_extractions/"
        )

    # ── Collect records from each leg ──
    dict_records = _collect_leg("dictionary", dictionary_dir)
    pdf_records = _collect_leg("pdf", pdf_dir)

    if not dict_records:
        raise TrioBundleError(
            f"Dictionary directory contains no JSONL records: {dictionary_dir}"
        )
    if not pdf_records:
        raise TrioBundleError(
            f"PDF directory contains no JSONL records: {pdf_dir}"
        )

    # ── Assemble manifest ──
    manifest = TrioBundleManifest(
        study_name=study_name,
        dictionary_record_count=len(dict_records),
        pdf_record_count=len(pdf_records),
        dataset_included=False,  # Explicit exclusion — Phase 4 only
        records=dict_records + pdf_records,
    )

    # ── Write manifest.jsonl ──
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "manifest.jsonl"

    with manifest_path.open("w", encoding="utf-8") as fh:
        # First line: bundle header (no record content — just metadata)
        header = {
            "study_name": manifest.study_name,
            "dictionary_record_count": manifest.dictionary_record_count,
            "pdf_record_count": manifest.pdf_record_count,
            "dataset_included": manifest.dataset_included,
            "total_records": len(manifest.records),
        }
        fh.write(json.dumps(header, sort_keys=True, ensure_ascii=False) + "\n")

        # Subsequent lines: one record per line (deterministic order)
        for rec in manifest.records:
            fh.write(json.dumps(rec.to_dict(), sort_keys=True, ensure_ascii=False) + "\n")

    return manifest_path
