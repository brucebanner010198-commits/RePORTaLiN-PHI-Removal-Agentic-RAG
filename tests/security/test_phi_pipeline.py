"""Tests for Phase 3: PHI sanitization pipeline, keyvault, and query-time gate.

Acceptance criteria (main.instructions.md §3):
  * Known PHI strings from fixtures never appear in clean dataset JSONL.
  * Query-time gate blocks PHI-like queries and evidence.
  * Keyvault encrypts/decrypts round-trip correctly.
  * Audit report is generated with correct structure.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.security.keyvault import Keyvault
from scripts.security.phi_gate import PHIGateResult, phi_gate_check
from scripts.security.phi_sanitizer import sanitize_raw_jsonl

# ============================================================================
# Fixtures
# ============================================================================

_PHI_RECORDS = [
    {
        "SUBJID": "SUBJ-001",
        "patient_name": "John Smith",
        "email": "john.smith@hospital.org",
        "ssn": "123-45-6789",
        "phone": "+1 (555) 123-4567",
        "mrn": "MRN: 12345678",
        "notes": "Dr. Johnson reviewed patient on 01/15/2024",
        "source_file": "test_enrollment.xlsx",
    },
    {
        "SUBJID": "SUBJ-002",
        "patient_name": "Jane Doe",
        "email": "jane.doe@clinic.com",
        "ssn": "987-65-4321",
        "phone": "555-987-6543",
        "mrn": "MRN-87654321",
        "notes": "Follow-up scheduled at 192.168.1.100",
        "source_file": "test_enrollment.xlsx",
    },
]

_KNOWN_PHI = [
    "John Smith",
    "Jane Doe",
    "john.smith@hospital.org",
    "jane.doe@clinic.com",
    "123-45-6789",
    "987-65-4321",
    "555-987-6543",
    "12345678",
    "87654321",
    "192.168.1.100",
]

_PDF_RECORD = {
    "source": "CRF-ENR.pdf",
    "text": "SUBJID: Subject Identifier",
    "metadata": {"source_type": "pdf"},
}


@pytest.fixture()
def phi_raw_dir(tmp_path: Path) -> Path:
    """Create a temp raw dir with PHI-laden dataset JSONL and a PDF JSONL.

    Structure mirrors real pipeline output:
        raw/datasets/cleaned/test_enrollment.jsonl  (dataset — sanitized)
        raw/pdf_extractions/CRF-ENR.jsonl           (PDF — forwarded)
    """
    raw = tmp_path / "raw"
    # Dataset must be under datasets/cleaned/ for the sanitizer to detect it
    dataset_dir = raw / "datasets" / "cleaned"
    dataset_dir.mkdir(parents=True)
    (dataset_dir / "test_enrollment.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _PHI_RECORDS) + "\n",
        encoding="utf-8",
    )
    # PDF goes under pdf_extractions/ (forwarded as-is)
    pdf_dir = raw / "pdf_extractions"
    pdf_dir.mkdir(parents=True)
    (pdf_dir / "CRF-ENR.jsonl").write_text(json.dumps(_PDF_RECORD) + "\n", encoding="utf-8")
    return raw


@pytest.fixture()
def clean_dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    clean_jsonl = tmp_path / "clean" / "jsonl"
    audit = tmp_path / "clean" / "audit"
    vault = tmp_path / "keyvault"
    return clean_jsonl, audit, vault


# ============================================================================
# 3.1 — Offline sanitization
# ============================================================================


class TestOfflineSanitizer:
    """Tests for JSONL sanitization pipeline."""

    def test_known_phi_never_in_clean_output(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """Acceptance: known PHI strings from fixtures never appear in clean dataset JSONL."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        clean_dataset = clean_jsonl / "datasets" / "cleaned" / "test_enrollment.jsonl"
        assert clean_dataset.exists(), f"Expected sanitized output at {clean_dataset}"
        content = clean_dataset.read_text(encoding="utf-8")

        for phi in _KNOWN_PHI:
            assert phi not in content, f"PHI leaked into clean output: {phi!r}"

    def test_pdf_records_forwarded_unchanged(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """PDF JSONL must be forwarded unchanged."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        clean_pdf = clean_jsonl / "pdf_extractions" / "CRF-ENR.jsonl"
        assert clean_pdf.exists(), f"Expected forwarded PDF at {clean_pdf}"
        record = json.loads(clean_pdf.read_text(encoding="utf-8").strip())
        assert record["text"] == _PDF_RECORD["text"]

    def test_deterministic_pseudonyms(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """Same salt → same pseudonyms across runs."""
        clean_jsonl, audit, vault = clean_dirs
        salt = "fixed-test-salt-abc123"

        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, salt=salt, presidio=False)
        run1 = (clean_jsonl / "datasets" / "cleaned" / "test_enrollment.jsonl").read_text(
            encoding="utf-8"
        )

        # Second run to a different output
        clean2 = clean_jsonl.parent / "jsonl2"
        sanitize_raw_jsonl(phi_raw_dir, clean2, audit, vault, salt=salt, presidio=False)
        run2 = (clean2 / "datasets" / "cleaned" / "test_enrollment.jsonl").read_text(
            encoding="utf-8"
        )

        assert run1 == run2

    def test_only_dataset_records_sanitized(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """Records without dataset source_file should not be redacted."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        # PDF record should be untouched
        pdf_content = (
            (clean_jsonl / "pdf_extractions" / "CRF-ENR.jsonl").read_text(encoding="utf-8").strip()
        )
        original = json.dumps(_PDF_RECORD, ensure_ascii=False)
        assert json.loads(pdf_content) == json.loads(original)


# ============================================================================
# 3.2 — Keyvault
# ============================================================================


class TestKeyvault:
    """Tests for AES-GCM keyvault."""

    def test_round_trip(self, tmp_path: Path) -> None:
        vault = Keyvault(tmp_path / "vault")
        data = {"original": "John Smith", "pseudonym": "PATIENT-ABC123"}
        vault.save("test_mapping", data)
        loaded = vault.load("test_mapping")
        assert loaded == data

    def test_wrong_key_fails(self, tmp_path: Path) -> None:
        vault1 = Keyvault(tmp_path / "vault1")
        vault1.save("secret", {"a": 1})

        vault2 = Keyvault(tmp_path / "vault1", key=b"\x00" * 32)
        with pytest.raises(Exception):
            vault2.load("secret")

    def test_key_persisted(self, tmp_path: Path) -> None:
        vdir = tmp_path / "vault"
        v1 = Keyvault(vdir)
        v1.save("data", {"x": 42})
        v2 = Keyvault(vdir)  # Should reload same key
        assert v2.load("data") == {"x": 42}


# ============================================================================
# 3.3 — Audit report
# ============================================================================


class TestAuditReport:
    """Tests for PHI audit report generation."""

    def test_audit_report_written(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        report_path = audit / "phi_report.json"
        assert report_path.exists()
        report = json.loads(report_path.read_text(encoding="utf-8"))

        assert "counts_by_category" in report
        assert "total_redactions" in report
        assert report["total_redactions"] > 0
        assert "input_hashes" in report
        assert "output_hashes" in report
        assert "generated_at" in report

    def test_audit_counts_match_redactions(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        result = sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        total_from_cats = sum(result["counts_by_category"].values())
        assert total_from_cats == result["total_redactions"]


# ============================================================================
# 3.4 — Query-time PHI gate
# ============================================================================


class TestPHIGate:
    """Tests for query-time PHI gate."""

    @pytest.mark.parametrize(
        "text,should_block",
        [
            ("What is the enrollment rate?", False),
            ("Show results for SSN 123-45-6789", True),
            ("Contact john.smith@hospital.org", True),
            ("Patient phone: 555-123-4567", True),
            ("MRN: 12345678 records", True),
            ("Server at 192.168.1.100", True),
            ("Dr. Johnson saw the patient", True),
            ("Average age of participants", False),
        ],
    )
    def test_gate_blocks_phi(self, text: str, should_block: bool) -> None:
        result = phi_gate_check(text, presidio=False)
        assert result.blocked == should_block, (
            f"text={text!r}, expected blocked={should_block}, "
            f"got blocked={result.blocked}, findings={result.findings}"
        )

    def test_gate_blocks_phi_in_evidence_chunks(self) -> None:
        """Gate must scan ALL evidence chunks."""
        safe = "The enrollment rate was 85%."
        toxic = "Patient email: test@example.com"
        result = phi_gate_check([safe, toxic], presidio=False)
        assert result.blocked is True
        assert "EMAIL" in result.findings

    def test_gate_returns_result_type(self) -> None:
        result = phi_gate_check("Hello world", presidio=False)
        assert isinstance(result, PHIGateResult)
        assert result.blocked is False
        assert bool(result) is True  # truthy = safe

    def test_gate_multiple_findings(self) -> None:
        text = "SSN 123-45-6789 and email test@test.com"
        result = phi_gate_check(text, presidio=False)
        assert result.blocked is True
        assert "SSN" in result.findings
        assert "EMAIL" in result.findings
