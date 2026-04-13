"""Shared fixtures for the RePORTaLiN test suite.

All fixtures use tmp_path to avoid touching real data or output directories.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

# ── Synthetic data helpers ──────────────────────────────────────────────────


def _fake_records(n: int = 10) -> list[dict[str, Any]]:
    """Generate synthetic JSONL records with known PHI fields."""
    return [
        {
            "SUBJID": f"SUBJ-{i:04d}",
            "VISDAT": f"2014-07-{15 + (i % 15):02d}",
            "AGE": 25 + i * 3,
            "NAME": f"TestName{i}",
            "PHONE": f"555-000-{i:04d}",
            "RESULT": f"value_{i}",
            "SCORE": float(i * 1.5),
        }
        for i in range(n)
    ]


# ── Core fixtures ──────────────────────────────────────────────────────────


@pytest.fixture()
def synthetic_jsonl_records() -> list[dict[str, Any]]:
    """10 synthetic records with known PHI fields (fake names, dates, IDs)."""
    return _fake_records(10)


@pytest.fixture()
def trio_bundle_dir(tmp_path: Path) -> Path:
    """Temporary trio bundle tree with datasets/, data_dictionary_mappings/,
    and pdf_extractions/ subdirs."""
    ds = tmp_path / "trio_bundle" / "datasets"
    dd = tmp_path / "trio_bundle" / "data_dictionary_mappings"
    pdf = tmp_path / "trio_bundle" / "pdf_extractions"
    ds.mkdir(parents=True)
    dd.mkdir(parents=True)
    pdf.mkdir(parents=True)
    return tmp_path / "trio_bundle"


@pytest.fixture()
def keyvault_fixture(tmp_path: Path) -> Any:
    """A Keyvault backed by a temp directory with a random key."""
    from scripts.security.vault import Keyvault

    return Keyvault(tmp_path / "keyvault", key=os.urandom(32))


@pytest.fixture()
def monkeypatch_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Patch config paths to tmp_path-based locations and return the root."""
    import config

    trio = tmp_path / "trio_bundle"
    trio.mkdir(exist_ok=True)
    (trio / "datasets").mkdir(exist_ok=True)
    (trio / "data_dictionary_mappings").mkdir(exist_ok=True)
    (trio / "pdf_extractions").mkdir(exist_ok=True)
    (tmp_path / "audit").mkdir(exist_ok=True)
    (tmp_path / "keyvault").mkdir(exist_ok=True)

    monkeypatch.setattr(config, "TRIO_BUNDLE_DIR", trio)
    monkeypatch.setattr(config, "TRIO_DATASETS_DIR", trio / "datasets")
    monkeypatch.setattr(config, "DICTIONARY_JSON_OUTPUT_DIR", trio / "data_dictionary_mappings")
    monkeypatch.setattr(config, "PDF_EXTRACTIONS_DIR", trio / "pdf_extractions")
    monkeypatch.setattr(config, "VARIABLES_JSON_PATH", trio / "variables.json")
    monkeypatch.setattr(config, "STUDY_AUDIT_DIR", tmp_path / "audit")
    monkeypatch.setattr(config, "STUDY_KEYVAULT_DIR", tmp_path / "keyvault")
    monkeypatch.setattr(config, "STUDY_OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path)

    # Also patch secure_env markers so zone guards accept tmp_path-based paths
    import scripts.security.secure_env as _se

    monkeypatch.setattr(_se, "_OUTPUT_MARKER", str(tmp_path.resolve()))
    monkeypatch.setattr(_se, "_CLEAN_MARKER", str(trio.resolve()))
    monkeypatch.setattr(_se, "_KEYVAULT_MARKER", str((tmp_path / "keyvault").resolve()))
    monkeypatch.setattr(_se, "_RAW_MARKER", str((tmp_path / "raw").resolve()))
    monkeypatch.setattr(_se, "_DATA_MARKER", str((tmp_path / "data").resolve()))

    return tmp_path


@pytest.fixture()
def synthetic_excel(tmp_path: Path) -> Path:
    """Create a minimal .xlsx file with known columns/rows."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["SUBJID", "AGE", "RESULT", "VISDAT"])
    for i in range(5):
        ws.append([f"SUBJ-{i:04d}", 25 + i, f"val_{i}", f"2014-07-{15 + i}"])
    path = tmp_path / "test_data.xlsx"
    wb.save(path)
    return path


# ── JSONL helpers ──────────────────────────────────────────────────────────


@pytest.fixture()
def write_jsonl(tmp_path: Path):
    """Factory fixture: write records to a JSONL file and return the path."""

    def _write(records: list[dict[str, Any]], filename: str = "data.jsonl") -> Path:
        path = tmp_path / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w") as fh:
            for rec in records:
                fh.write(json.dumps(rec) + "\n")
        return path

    return _write


# ── Pytest markers ─────────────────────────────────────────────────────────


def pytest_configure(config: Any) -> None:
    """Register custom markers."""
    config.addinivalue_line(
        "markers", "slow: marks tests as slow (Presidio NER, real LLM calls)"
    )
