"""Dataset cleanup for the trio bundle datasets directory.

Runs **after** sanitized datasets are promoted to
``trio_bundle/datasets/`` and **before** the trio bundle manifest is built.
Only clean, unique datasets remain in the trio bundle.

Responsibilities:
    1. Remove known junk files (test/error artifacts).
    2. Detect structurally-duplicate dataset pairs via schema + row-count
       comparison.
    3. Merge confirmed duplicates — keep the file with more records (or
       union if complementary). Remove the duplicate.

All removals are logged. No raw-data access occurs — this module only
touches the output zone.

Usage:
    >>> from scripts.extraction.dataset_cleanup import clean_trio_datasets
    >>> report = clean_trio_datasets(datasets_dir)
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

import config
from scripts.extraction.io import atomic_write_jsonl
from scripts.security.secure_env import assert_output_zone

logger = logging.getLogger(__name__)

__all__ = ["clean_trio_datasets"]


# ── Configuration ───────────────────────────────────────────────────────────

# Files that are known test/error artifacts — always removed.
JUNK_PATTERNS: frozenset[str] = frozenset(
    {
        "Paste Errors",
        "TEST1EK",
    }
)

# Suspected duplicate pairs: (fileA_stem, fileB_stem).
# Each pair will be structurally compared; if schemas match, the smaller
# file is removed and the larger (or union) is kept.
SUSPECTED_DUPLICATE_PAIRS: list[tuple[str, str]] = [
    ("14_CaseControl", "14_Case_Control"),
    ("2A_ICBaseline", "2A_ICBaseline_1"),
    ("101_HHC_Recontact", "101_HHC_Recontact_1"),
    ("21_DSTISO", "21_DSTIsolate"),
]


# ── Data model ──────────────────────────────────────────────────────────────


@dataclass
class CleanupReport:
    """Summary of dataset cleanup actions."""

    junk_removed: list[str] = field(default_factory=list)
    duplicates_merged: list[dict[str, str]] = field(default_factory=list)
    duplicates_skipped: list[dict[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def total_actions(self) -> int:
        return len(self.junk_removed) + len(self.duplicates_merged)


# ── Helpers ─────────────────────────────────────────────────────────────────


def _read_jsonl_df(path: Path) -> pd.DataFrame:
    """Read a JSONL file into a DataFrame."""
    return pd.read_json(path, lines=True)


def _schemas_match(df_a: pd.DataFrame, df_b: pd.DataFrame) -> bool:
    """Check if two DataFrames have identical column sets (order-independent)."""
    return set(df_a.columns) == set(df_b.columns)


def _is_subset(df_small: pd.DataFrame, df_large: pd.DataFrame) -> bool:
    """Check if the smaller DataFrame's rows are a subset of the larger one.

    Uses column intersection and checks if all rows in df_small exist in
    df_large (after dedup).
    """
    shared_cols = sorted(set(df_small.columns) & set(df_large.columns))
    if not shared_cols:
        return False
    try:
        merged = df_small[shared_cols].merge(
            df_large[shared_cols],
            how="left",
            indicator=True,
        )
        return bool((merged["_merge"] == "both").all())
    except Exception:
        return False


# ── Core ────────────────────────────────────────────────────────────────────


def _remove_junk(datasets_dir: Path, report: CleanupReport) -> None:
    """Remove known junk/test files from the datasets directory."""
    for jsonl_file in sorted(datasets_dir.glob("*.jsonl")):
        if jsonl_file.stem in JUNK_PATTERNS:
            try:
                jsonl_file.unlink()
                report.junk_removed.append(jsonl_file.name)
                logger.info("Removed junk file: %s", jsonl_file.name)
            except OSError as exc:
                msg = f"Failed to remove junk file {jsonl_file.name}: {exc}"
                report.errors.append(msg)
                logger.warning(msg)


def _merge_duplicate_pair(
    datasets_dir: Path,
    stem_a: str,
    stem_b: str,
    report: CleanupReport,
) -> None:
    """Compare two suspected duplicates and merge if structurally equivalent."""
    file_a = datasets_dir / f"{stem_a}.jsonl"
    file_b = datasets_dir / f"{stem_b}.jsonl"

    # Both must exist
    if not file_a.is_file() or not file_b.is_file():
        logger.debug(
            "Duplicate pair (%s, %s): one or both files missing — skipped",
            stem_a,
            stem_b,
        )
        return

    try:
        df_a = _read_jsonl_df(file_a)
        df_b = _read_jsonl_df(file_b)
    except Exception as exc:
        msg = f"Failed to read duplicate pair ({stem_a}, {stem_b}): {exc}"
        report.errors.append(msg)
        logger.warning(msg)
        return

    # Schemas must match (or at least overlap substantially)
    if not _schemas_match(df_a, df_b):
        report.duplicates_skipped.append(
            {
                "pair": f"{stem_a} / {stem_b}",
                "reason": "schemas differ",
                "cols_a": str(sorted(df_a.columns.tolist())),
                "cols_b": str(sorted(df_b.columns.tolist())),
            }
        )
        logger.info(
            "Duplicate pair (%s, %s): schemas differ — kept both",
            stem_a,
            stem_b,
        )
        return

    # Determine which to keep: the one with more records
    keep_stem, keep_df, drop_stem, drop_file = (
        (stem_a, df_a, stem_b, file_b) if len(df_a) >= len(df_b) else (stem_b, df_b, stem_a, file_a)
    )
    drop_df = df_b if keep_stem == stem_a else df_a

    # Check if the smaller is a subset of the larger
    is_sub = _is_subset(drop_df, keep_df)

    if is_sub or len(df_a) == len(df_b):
        # Subset or identical row count with same schema → drop the smaller
        try:
            drop_file.unlink()
            report.duplicates_merged.append(
                {
                    "kept": f"{keep_stem}.jsonl",
                    "removed": f"{drop_stem}.jsonl",
                    "kept_rows": str(len(keep_df)),
                    "removed_rows": str(len(drop_df)),
                    "reason": "subset" if is_sub else "same_schema_same_count",
                }
            )
            logger.info(
                "Merged duplicate: kept %s (%d rows), removed %s (%d rows)",
                keep_stem,
                len(keep_df),
                drop_stem,
                len(drop_df),
            )
        except OSError as exc:
            msg = f"Failed to remove duplicate {drop_stem}: {exc}"
            report.errors.append(msg)
            logger.warning(msg)
    else:
        # Same schema but not a subset — union them into the keep file
        try:
            combined = pd.concat([keep_df, drop_df], ignore_index=True).drop_duplicates()
            records: list[dict[str, object]] = json.loads(combined.to_json(orient="records"))
            atomic_write_jsonl(
                datasets_dir / f"{keep_stem}.jsonl",
                records,
                prefix=config.TEMP_PREFIX_DATASET,
            )
            drop_file.unlink()
            report.duplicates_merged.append(
                {
                    "kept": f"{keep_stem}.jsonl",
                    "removed": f"{drop_stem}.jsonl",
                    "kept_rows": str(len(combined)),
                    "original_rows_a": str(len(df_a)),
                    "original_rows_b": str(len(df_b)),
                    "reason": "union_merge",
                }
            )
            logger.info(
                "Union-merged duplicates: %s + %s → %s (%d rows)",
                stem_a,
                stem_b,
                keep_stem,
                len(combined),
            )
        except Exception as exc:
            msg = f"Failed to union-merge ({stem_a}, {stem_b}): {exc}"
            report.errors.append(msg)
            logger.warning(msg)


def clean_trio_datasets(
    datasets_dir: Path | None = None,
) -> CleanupReport:
    """Clean the trio bundle datasets directory.

    Removes junk files and merges confirmed structural duplicates.
    Must run **after** dataset promotion and **before** trio bundle
    manifest creation.

    Args:
        datasets_dir: Path to ``trio_bundle/datasets/``. Defaults to
            ``config.TRIO_DATASETS_DIR``.

    Returns:
        CleanupReport with details of all actions taken.
    """
    if datasets_dir is None:
        datasets_dir = config.TRIO_DATASETS_DIR

    assert_output_zone(datasets_dir)

    report = CleanupReport()

    if not datasets_dir.is_dir():
        logger.info("Datasets directory does not exist — nothing to clean: %s", datasets_dir)
        return report

    existing = sorted(f.stem for f in datasets_dir.glob("*.jsonl"))
    logger.info(
        "Dataset cleanup: %d JSONL files in %s",
        len(existing),
        datasets_dir,
    )

    # Phase 1: Remove junk
    _remove_junk(datasets_dir, report)

    # Phase 2: Merge duplicates
    for stem_a, stem_b in SUSPECTED_DUPLICATE_PAIRS:
        _merge_duplicate_pair(datasets_dir, stem_a, stem_b, report)

    # Summary
    remaining = sorted(f.stem for f in datasets_dir.glob("*.jsonl"))
    logger.info(
        "Dataset cleanup complete: %d files remaining (removed %d junk, merged %d duplicates, %d skipped, %d errors)",
        len(remaining),
        len(report.junk_removed),
        len(report.duplicates_merged),
        len(report.duplicates_skipped),
        len(report.errors),
    )

    return report
