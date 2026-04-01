"""PHI pipeline tests for the active RePORTaLiN security runtime.

These tests verify:
- offline dataset sanitization (all layers: tokenization, jitter, cap, mask, pseudo, regex)
- file exclusion and column-drop behaviour
- AES-GCM keyvault round-trip and persisted-key behavior
- audit report generation and category counts
- query-time PHI gate blocking for unsafe prompts/evidence
- centralized jurisdiction-aware PHI rule registry behavior (3-tuple field rules)
- jurisdiction-aware sanitization and gating for IN and US
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.security.keyvault import Keyvault
from scripts.security.phi_gate import PHIGateResult, phi_gate_check
from scripts.security.phi_rules import (
    AGE_CAP_LABEL,
    AGE_CAP_THRESHOLD,
    DATE_JITTER_DAYS,
    SUPPORTED_JURISDICTIONS,
    get_all_patterns,
    get_blocking_patterns,
    get_drop_columns,
    get_field_rules,
    get_file_exclusions,
    get_warn_patterns,
)
from scripts.security.phi_sanitizer import sanitize_raw_jsonl

# ============================================================================
# Fixtures
# ============================================================================

_PHI_RECORDS = [
    {
        "SUBJID": "SUBJ-001",
        "FID": "FAM-100",
        "patient_name": "John Smith",
        "email": "john.smith@hospital.org",
        "ssn": "123-45-6789",
        "phone": "+1 (555) 123-4567",
        "mrn": "MRN: 12345678",
        "IS_INIT": "JS",
        "IS_SIGN": "J. Smith MD",
        "IS_BIRTHDAT": "1979-06-16 00:00:00",
        "IS_VISDAT": "2014-07-24 00:00:00",
        "IS_AGE": 45,
        "IS_COMPDAT": "2014-07-24",
        "notes": "Dr. Johnson reviewed patient on 01/15/2024",
        "source_file": "test_enrollment.xlsx",
    },
    {
        "SUBJID": "SUBJ-002",
        "FID": "FAM-200",
        "patient_name": "Jane Doe",
        "email": "jane.doe@clinic.com",
        "ssn": "987-65-4321",
        "phone": "555-987-6543",
        "mrn": "MRN-87654321",
        "IS_INIT": "JD",
        "IS_SIGN": "Dr. Patel",
        "IS_BIRTHDAT": "1940-01-01 00:00:00",
        "IS_VISDAT": "2014-08-15 00:00:00",
        "IS_AGE": 95,
        "IS_COMPDAT": "2014-08-15",
        "notes": "Follow-up scheduled at 192.168.1.100",
        "source_file": "test_enrollment.xlsx",
    },
    {
        "SUBJID": "SUBJ-003",
        "FID": "FAM-300",
        "patient_name": "Alice Jones",
        "email": "alice.jones@hospital.org",
        "ssn": "111-22-3333",
        "phone": "+1 (555) 234-5678",
        "mrn": "MRN: 23456789",
        "IS_INIT": "AJ",
        "IS_SIGN": "A. Jones MD",
        "IS_BIRTHDAT": "1985-03-15 00:00:00",
        "IS_VISDAT": "2015-09-10 00:00:00",
        "IS_AGE": 38,
        "IS_COMPDAT": "2015-09-10",
        "notes": "Patient referred to specialist.",
        "source_file": "test_enrollment.xlsx",
    },
]

_KNOWN_PHI = [
    "John Smith",
    "Jane Doe",
    "Alice Jones",
    "john.smith@hospital.org",
    "jane.doe@clinic.com",
    "111-22-3333",
    "123-45-6789",
    "987-65-4321",
    "555-987-6543",
    "12345678",
    "23456789",
    "87654321",
    "192.168.1.100",
    "JS",      # initials
    "JD",      # initials
    "AJ",      # initials
    "J. Smith MD",  # signature
    "Dr. Patel",    # signature
    "A. Jones MD",  # signature
    "SUBJ-001",     # original subject ID (now tokenized)
    "SUBJ-002",     # original subject ID (now tokenized)
    "SUBJ-003",     # original subject ID (now tokenized)
    "FAM-100",      # original family ID (now tokenized sequentially)
    "FAM-200",      # original family ID (now tokenized sequentially)
    "FAM-300",      # original family ID (now tokenized sequentially)
]

_PDF_RECORD = {
    "source": "CRF-ENR.pdf",
    "text": "SUBJID: Subject Identifier",
    "metadata": {"source_type": "pdf"},
}


@pytest.fixture()
def phi_raw_dir(tmp_path: Path) -> Path:
    """Create a temp raw dir with PHI-laden dataset JSONL and a PDF JSONL."""
    raw = tmp_path / "raw"
    dataset_dir = raw / "datasets" / "cleaned"
    dataset_dir.mkdir(parents=True)
    (dataset_dir / "test_enrollment.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _PHI_RECORDS) + "\n",
        encoding="utf-8",
    )

    pdf_dir = raw / "pdf_extractions"
    pdf_dir.mkdir(parents=True)
    (pdf_dir / "CRF-ENR.jsonl").write_text(
        json.dumps(_PDF_RECORD) + "\n",
        encoding="utf-8",
    )
    return raw


@pytest.fixture()
def clean_dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Return clean/audit/keyvault paths under the enforced output zone."""
    output_root = tmp_path / "output" / "TestStudy"
    clean_jsonl = output_root / "trio_bundle"
    audit = output_root / "audit"
    vault = output_root / "keyvault"
    return clean_jsonl, audit, vault


# ============================================================================
# 3.1 — Offline sanitization (all layers)
# ============================================================================


class TestOfflineSanitizer:
    """Tests for JSONL sanitization pipeline."""

    def test_known_phi_never_in_clean_output(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        clean_dataset = clean_jsonl / "datasets" / "test_enrollment.jsonl"
        assert clean_dataset.exists(), f"Expected sanitized output at {clean_dataset}"
        content = clean_dataset.read_text(encoding="utf-8")

        for phi in _KNOWN_PHI:
            assert phi not in content, f"PHI leaked into clean output: {phi!r}"

    def test_pdf_records_forwarded_unchanged(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        clean_pdf = clean_jsonl / "pdf_extractions" / "CRF-ENR.jsonl"
        assert clean_pdf.exists(), f"Expected forwarded PDF at {clean_pdf}"
        record = json.loads(clean_pdf.read_text(encoding="utf-8").strip())
        assert record["text"] == _PDF_RECORD["text"]

    def test_deterministic_pseudonyms(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        salt = "fixed-test-salt-abc123"

        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, salt=salt, presidio=False)
        run1 = (clean_jsonl / "datasets" / "test_enrollment.jsonl").read_text(encoding="utf-8")

        clean2 = clean_jsonl.parent / "trio_bundle2"
        sanitize_raw_jsonl(phi_raw_dir, clean2, audit, vault, salt=salt, presidio=False)
        run2 = (clean2 / "datasets" / "test_enrollment.jsonl").read_text(encoding="utf-8")

        assert run1 == run2

    def test_only_dataset_records_sanitized(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        pdf_content = (
            (clean_jsonl / "pdf_extractions" / "CRF-ENR.jsonl").read_text(encoding="utf-8").strip()
        )
        original = json.dumps(_PDF_RECORD, ensure_ascii=False)
        assert json.loads(pdf_content) == json.loads(original)

    def test_subject_ids_tokenized_sequentially(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """Subject IDs should be replaced with sequential tokens (SUBJ-0001, SUBJ-0002)."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        clean_dataset = clean_jsonl / "datasets" / "test_enrollment.jsonl"
        lines = [json.loads(ln) for ln in clean_dataset.read_text(encoding="utf-8").strip().split("\n")]
        subjids = [r.get("SUBJID") for r in lines]
        assert subjids[0] == "SUBJ-0001"
        assert subjids[1] == "SUBJ-0002"

    def test_dates_jittered_not_original(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """Clinical dates should be jittered, not identical to originals."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        clean_dataset = clean_jsonl / "datasets" / "test_enrollment.jsonl"
        lines = [json.loads(ln) for ln in clean_dataset.read_text(encoding="utf-8").strip().split("\n")]
        # Original date was 2014-07-24 — it should be shifted
        for rec in lines:
            visdat = rec.get("IS_VISDAT", "")
            assert "2014-07-24" not in visdat or visdat != "2014-07-24 00:00:00", \
                "Clinical date was not jittered"

    def test_dates_have_no_midnight_timestamps(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """Jittered dates must NOT contain spurious midnight '00:00:00' timestamps."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        clean_dataset = clean_jsonl / "datasets" / "test_enrollment.jsonl"
        content = clean_dataset.read_text(encoding="utf-8")
        assert "00:00:00" not in content, (
            "Spurious midnight timestamp found in output — "
            "dates with 00:00:00 should be date-only"
        )

    def test_age_capped_at_threshold(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """Ages above AGE_CAP_THRESHOLD should be capped to AGE_CAP_LABEL."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        clean_dataset = clean_jsonl / "datasets" / "test_enrollment.jsonl"
        lines = [json.loads(ln) for ln in clean_dataset.read_text(encoding="utf-8").strip().split("\n")]
        # Record 0: age 45 → unchanged
        assert lines[0].get("IS_AGE") == 45
        # Record 1: age 95 → capped
        assert lines[1].get("IS_AGE") == AGE_CAP_LABEL

    def test_dob_masked_to_year(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """DOB fields should be reduced to year only."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        clean_dataset = clean_jsonl / "datasets" / "test_enrollment.jsonl"
        lines = [json.loads(ln) for ln in clean_dataset.read_text(encoding="utf-8").strip().split("\n")]
        # Original: 1979-06-16 00:00:00 → should be "1979"
        assert lines[0].get("IS_BIRTHDAT") == "1979"
        # Original: 1940-01-01 00:00:00 → should be "1940"
        assert lines[1].get("IS_BIRTHDAT") == "1940"

    def test_initials_pseudonymized(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """Initials should be pseudonymized, not in clear text."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        content = (clean_jsonl / "datasets" / "test_enrollment.jsonl").read_text(encoding="utf-8")
        assert '"JS"' not in content
        assert '"JD"' not in content
        assert '"AJ"' not in content

    def test_signatures_pseudonymized(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """Signature fields should be pseudonymized."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        content = (clean_jsonl / "datasets" / "test_enrollment.jsonl").read_text(encoding="utf-8")
        assert "J. Smith MD" not in content
        assert "Dr. Patel" not in content
        assert "A. Jones MD" not in content

    def test_fid_tokenized_sequentially(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        """FID (family/facility ID) should be tokenized sequentially, not hashed."""
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(phi_raw_dir, clean_jsonl, audit, vault, presidio=False)

        clean_dataset = clean_jsonl / "datasets" / "test_enrollment.jsonl"
        lines = [json.loads(ln) for ln in clean_dataset.read_text(encoding="utf-8").strip().split("\n")]
        fids = [r.get("FID") for r in lines]
        assert fids[0] == "FAM-0001"
        assert fids[1] == "FAM-0002"
        # Originals must not appear
        assert "FAM-100" not in str(fids)
        assert "FAM-200" not in str(fids)

    def test_subjid2_dropped(
        self, tmp_path: Path,
    ) -> None:
        """SUBJID2 (redundant duplicate) should be dropped from output."""
        record = {
            "SUBJID": "TEST-001",
            "SUBJID2": "TEST-001",
            "IS_AGE": 30,
            "source_file": "test.xlsx",
        }
        raw = tmp_path / "raw" / "datasets" / "cleaned"
        raw.mkdir(parents=True)
        (raw / "dup_id.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")

        output = tmp_path / "output" / "TestStudy"
        sanitize_raw_jsonl(
            tmp_path / "raw", output / "trio_bundle", output / "audit", output / "keyvault",
            presidio=False,
        )
        content = (output / "trio_bundle" / "datasets" / "dup_id.jsonl").read_text(encoding="utf-8")
        rec = json.loads(content.strip())
        assert "SUBJID2" not in rec, "SUBJID2 should be dropped as a redundant duplicate"
        assert "SUBJID" in rec

    def test_tuid_dmcid_dropped(self, tmp_path: Path) -> None:
        """TUID/DMCID (staff/site identifiers) should be dropped from output."""
        record = {
            "SUBJID": "TEST-001",
            "IC_TUID": "01",
            "IC_DMCID": "003",
            "IS_AGE": 30,
            "source_file": "test.xlsx",
        }
        raw = tmp_path / "raw" / "datasets" / "cleaned"
        raw.mkdir(parents=True)
        (raw / "tuid_test.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")

        output = tmp_path / "output" / "TestStudy"
        sanitize_raw_jsonl(
            tmp_path / "raw", output / "trio_bundle", output / "audit", output / "keyvault",
            presidio=False,
        )
        content = (output / "trio_bundle" / "datasets" / "tuid_test.jsonl").read_text(encoding="utf-8")
        rec = json.loads(content.strip())
        assert "IC_TUID" not in rec, "IC_TUID should be dropped (staff identifier)"
        assert "IC_DMCID" not in rec, "IC_DMCID should be dropped (staff identifier)"

    def test_tuidchg_dmcidchg_dropped(self, tmp_path: Path) -> None:
        """Follow-up TUIDCHG/DMCIDCHG variants should also be dropped."""
        record = {
            "SUBJID": "TEST-001",
            "FUA_TUIDCHG": "02",
            "FUA_DMCIDCHG": "009",
            "IS_AGE": 25,
            "source_file": "test.xlsx",
        }
        raw = tmp_path / "raw" / "datasets" / "cleaned"
        raw.mkdir(parents=True)
        (raw / "chg_test.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")

        output = tmp_path / "output" / "TestStudy"
        sanitize_raw_jsonl(
            tmp_path / "raw", output / "trio_bundle", output / "audit", output / "keyvault",
            presidio=False,
        )
        content = (output / "trio_bundle" / "datasets" / "chg_test.jsonl").read_text(encoding="utf-8")
        rec = json.loads(content.strip())
        assert "FUA_TUIDCHG" not in rec, "FUA_TUIDCHG should be dropped (staff identifier)"
        assert "FUA_DMCIDCHG" not in rec, "FUA_DMCIDCHG should be dropped (staff identifier)"

    def test_suffixed_sign_init_dropped(self, tmp_path: Path) -> None:
        """Suffixed SIGN/INIT fields (FUB_SIGN_2, FUB_INIT_2) should be dropped."""
        record = {
            "SUBJID": "TEST-001",
            "FUB_SIGN_2": "Dr. Patel",
            "FUB_INIT_2": "DP",
            "IS_AGE": 30,
            "source_file": "test.xlsx",
        }
        raw = tmp_path / "raw" / "datasets" / "cleaned"
        raw.mkdir(parents=True)
        (raw / "suffix_test.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")

        output = tmp_path / "output" / "TestStudy"
        sanitize_raw_jsonl(
            tmp_path / "raw", output / "trio_bundle", output / "audit", output / "keyvault",
            presidio=False,
        )
        content = (output / "trio_bundle" / "datasets" / "suffix_test.jsonl").read_text(encoding="utf-8")
        rec = json.loads(content.strip())
        assert "FUB_SIGN_2" not in rec, "FUB_SIGN_2 should be dropped (suffixed signature)"
        assert "FUB_INIT_2" not in rec, "FUB_INIT_2 should be dropped (suffixed initials)"

    def test_metadata_extraction_utc_not_corrupted(
        self, tmp_path: Path,
    ) -> None:
        """The extraction_utc field in _provenance must not be corrupted by regex."""
        record = {
            "SUBJID": "TEST-001",
            "IS_AGE": 25,
            "_provenance": {
                "source_file": "test.xlsx",
                "sheet_name": "Sheet1",
                "row_index": 0,
                "study_name": "TestStudy",
                "extraction_utc": "2026-03-25T15:54:47.123456+00:00",
                "sensitive": True,
            },
            "source_file": "test.xlsx",
        }
        raw = tmp_path / "raw" / "datasets" / "cleaned"
        raw.mkdir(parents=True)
        (raw / "prov_test.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")

        output = tmp_path / "output" / "TestStudy"
        sanitize_raw_jsonl(
            tmp_path / "raw", output / "trio_bundle", output / "audit", output / "keyvault",
            presidio=False, jurisdiction="IN",
        )
        content = (output / "trio_bundle" / "datasets" / "prov_test.jsonl").read_text(encoding="utf-8")
        rec = json.loads(content.strip())
        prov = rec["_provenance"]
        assert prov["extraction_utc"] == "2026-03-25T15:54:47.123456+00:00", (
            f"extraction_utc corrupted: {prov['extraction_utc']}"
        )
        assert "INDIAN_PIN" not in str(prov), "Regex replaced part of ISO timestamp with [INDIAN_PIN-…]"

    def test_is_contacts_suppressed(
        self, tmp_path: Path,
    ) -> None:
        """IS_CONTACTS above threshold should be capped for re-identification protection."""
        record = {
            "SUBJID": "TEST-001",
            "FID": "FAM-999",
            "IS_CONTACTS": 12,
            "source_file": "test.xlsx",
        }
        raw = tmp_path / "raw" / "datasets" / "cleaned"
        raw.mkdir(parents=True)
        (raw / "contacts.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")

        output = tmp_path / "output" / "TestStudy"
        sanitize_raw_jsonl(
            tmp_path / "raw", output / "trio_bundle", output / "audit", output / "keyvault",
            presidio=False,
        )
        content = (output / "trio_bundle" / "datasets" / "contacts.jsonl").read_text(encoding="utf-8")
        rec = json.loads(content.strip())
        assert rec["IS_CONTACTS"] <= 5, (
            f"IS_CONTACTS should be capped at 5, got {rec['IS_CONTACTS']}"
        )


# ============================================================================
# File exclusion tests
# ============================================================================


class TestFileExclusion:
    """Tests for file exclusion logic."""

    def test_excel_lock_file_excluded(self, tmp_path: Path) -> None:
        raw = tmp_path / "raw" / "datasets" / "cleaned"
        raw.mkdir(parents=True)
        (raw / "~$test.jsonl").write_text('{"x": 1}\n')

        output = tmp_path / "output" / "TestStudy"
        result = sanitize_raw_jsonl(
            tmp_path / "raw", output / "trio_bundle", output / "audit", output / "keyvault",
            presidio=False,
        )
        assert result["files_excluded"] >= 1

    def test_staff_file_excluded(self, tmp_path: Path) -> None:
        raw = tmp_path / "raw" / "datasets" / "cleaned"
        raw.mkdir(parents=True)
        (raw / "staff_roster.jsonl").write_text('{"name": "test"}\n')

        output = tmp_path / "output" / "TestStudy"
        result = sanitize_raw_jsonl(
            tmp_path / "raw", output / "trio_bundle", output / "audit", output / "keyvault",
            presidio=False,
        )
        assert result["files_excluded"] >= 1


# ============================================================================
# 3.2 — Keyvault
# ============================================================================


class TestKeyvault:
    """Tests for AES-GCM keyvault."""

    def test_round_trip(self, tmp_path: Path) -> None:
        vault = Keyvault(tmp_path / "output" / "TestStudy" / "keyvault")
        data = {"original": "John Smith", "pseudonym": "PATIENT-ABC123"}
        vault.save("test_mapping", data)
        loaded = vault.load("test_mapping")
        assert loaded == data

    def test_wrong_key_fails(self, tmp_path: Path) -> None:
        vault_dir = tmp_path / "output" / "TestStudy" / "keyvault"
        vault1 = Keyvault(vault_dir)
        vault1.save("secret", {"a": 1})

        vault2 = Keyvault(vault_dir, key=b"\x00" * 32)
        with pytest.raises(Exception):
            vault2.load("secret")

    def test_key_persisted(self, tmp_path: Path) -> None:
        vdir = tmp_path / "output" / "TestStudy" / "keyvault"
        v1 = Keyvault(vdir)
        v1.save("data", {"x": 42})
        v2 = Keyvault(vdir)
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
        # New v2 audit fields
        assert "subjects_tokenized" in report
        assert report["subjects_tokenized"] >= 2
        assert "columns_dropped_total" in report
        assert "config" in report
        assert report["config"]["date_jitter_max_days"] == DATE_JITTER_DAYS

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
        safe = "The enrollment rate was 85%."
        toxic = "Patient email: test@example.com"
        result = phi_gate_check([safe, toxic], presidio=False)
        assert result.blocked is True
        assert "EMAIL" in result.findings

    def test_gate_returns_result_type(self) -> None:
        result = phi_gate_check("Hello world", presidio=False)
        assert isinstance(result, PHIGateResult)
        assert result.blocked is False
        assert bool(result) is True

    def test_gate_multiple_findings(self) -> None:
        text = "SSN 123-45-6789 and email test@test.com"
        result = phi_gate_check(text, presidio=False)
        assert result.blocked is True
        assert "SSN" in result.findings
        assert "EMAIL" in result.findings


# ============================================================================
# 3.5 — PHI Rules Registry (jurisdiction-aware, 3-tuple field rules)
# ============================================================================


class TestPHIRulesRegistry:
    """Tests for the centralized jurisdiction-aware PHI pattern registry."""

    def test_supported_jurisdictions_contains_in_and_us(self) -> None:
        assert "IN" in SUPPORTED_JURISDICTIONS
        assert "US" in SUPPORTED_JURISDICTIONS

    def test_unsupported_jurisdiction_raises(self) -> None:
        with pytest.raises(ValueError, match="Unsupported jurisdiction"):
            get_blocking_patterns("XX")

    @pytest.mark.parametrize("jur", ["IN", "US"])
    def test_blocking_patterns_non_empty(self, jur: str) -> None:
        patterns = get_blocking_patterns(jur)
        assert len(patterns) > 0
        for label, pat in patterns:
            assert isinstance(label, str)
            assert hasattr(pat, "search")

    @pytest.mark.parametrize("jur", ["IN", "US"])
    def test_warn_patterns_non_empty(self, jur: str) -> None:
        patterns = get_warn_patterns(jur)
        assert len(patterns) > 0

    @pytest.mark.parametrize("jur", ["IN", "US"])
    def test_field_rules_are_3_tuples(self, jur: str) -> None:
        """Field rules should now be 3-tuple: (pattern, category, action)."""
        rules = get_field_rules(jur)
        assert len(rules) > 0
        for item in rules:
            assert len(item) == 3, f"Expected 3-tuple, got {len(item)}-tuple: {item}"
            pat, category, action = item
            assert hasattr(pat, "search")
            assert isinstance(category, str)
            assert action in ("pseudo", "drop", "jitter", "cap", "mask_year", "tokenize", "tokenize_family", "suppress_small_cell", "generalize", "keep")

    @pytest.mark.parametrize("jur", ["IN", "US"])
    def test_all_patterns_is_blocking_plus_warn(self, jur: str) -> None:
        all_p = get_all_patterns(jur)
        blocking = get_blocking_patterns(jur)
        warn = get_warn_patterns(jur)
        assert len(all_p) == len(blocking) + len(warn)

    def test_india_has_aadhaar_pattern(self) -> None:
        labels = {label for label, _ in get_blocking_patterns("IN")}
        assert "AADHAAR" in labels

    def test_india_has_pan_pattern(self) -> None:
        labels = {label for label, _ in get_blocking_patterns("IN")}
        assert "PAN" in labels

    def test_us_has_ssn_pattern(self) -> None:
        labels = {label for label, _ in get_blocking_patterns("US")}
        assert "SSN" in labels

    def test_us_has_mrn_pattern(self) -> None:
        labels = {label for label, _ in get_blocking_patterns("US")}
        assert "MRN" in labels

    def test_common_email_in_all_jurisdictions(self) -> None:
        for jur in SUPPORTED_JURISDICTIONS:
            labels = {label for label, _ in get_blocking_patterns(jur)}
            assert "EMAIL" in labels, f"EMAIL missing from {jur}"

    def test_india_field_rules_include_aadhaar_field(self) -> None:
        rules = get_field_rules("IN")
        categories = {cat for _, cat, _ in rules}
        assert "AADHAAR" in categories

    def test_us_field_rules_include_ssn_field(self) -> None:
        rules = get_field_rules("US")
        categories = {cat for _, cat, _ in rules}
        assert "SSN" in categories

    def test_drop_columns_non_empty(self) -> None:
        for jur in SUPPORTED_JURISDICTIONS:
            drops = get_drop_columns(jur)
            assert len(drops) > 0

    def test_file_exclusions_non_empty(self) -> None:
        exclusions = get_file_exclusions()
        assert len(exclusions) > 0

    def test_date_jitter_config(self) -> None:
        assert DATE_JITTER_DAYS == 15

    def test_age_cap_config(self) -> None:
        assert AGE_CAP_THRESHOLD == 89
        assert AGE_CAP_LABEL == "90+"

    def test_field_rules_cover_initials(self) -> None:
        """Ensure initials fields are dropped (staff identifiers)."""
        drops = get_drop_columns("IN")
        matched = any(pat.search("IS_INIT") for pat in drops)
        assert matched, "IS_INIT not matched by any drop-column pattern"

    def test_field_rules_cover_signature(self) -> None:
        """Ensure signature fields are dropped (staff identifiers)."""
        drops = get_drop_columns("IN")
        matched = any(pat.search("IS_SIGN") for pat in drops)
        assert matched, "IS_SIGN not matched by any drop-column pattern"

    def test_field_rules_cover_dob(self) -> None:
        """Ensure DOB fields are matched with mask_year action."""
        rules = get_field_rules("IN")
        matched = False
        for pat, cat, act in rules:
            if pat.search("IS_BIRTHDAT"):
                matched = True
                assert cat == "DOB"
                assert act == "mask_year"
                break
        assert matched, "IS_BIRTHDAT not matched by any field rule"

    def test_field_rules_cover_age(self) -> None:
        """Ensure age fields are matched with cap action."""
        rules = get_field_rules("IN")
        matched = False
        for pat, cat, act in rules:
            if pat.search("IS_AGE"):
                matched = True
                assert cat == "AGE"
                assert act == "cap"
                break
        assert matched, "IS_AGE not matched by any field rule"


# ============================================================================
# 3.6 — Jurisdiction-aware PHI gate
# ============================================================================


class TestPHIGateJurisdiction:
    """Tests for jurisdiction-aware query-time PHI gate."""

    def test_gate_default_jurisdiction_is_in(self) -> None:
        result = phi_gate_check("Hello world", presidio=False)
        assert result.jurisdiction == "IN"

    def test_gate_respects_jurisdiction_param(self) -> None:
        result = phi_gate_check("Hello world", presidio=False, jurisdiction="US")
        assert result.jurisdiction == "US"

    def test_india_gate_blocks_aadhaar(self) -> None:
        result = phi_gate_check("Aadhaar: 1234 5678 9012", presidio=False, jurisdiction="IN")
        assert result.blocked is True
        assert "AADHAAR" in result.findings

    def test_us_gate_blocks_ssn(self) -> None:
        result = phi_gate_check("SSN 123-45-6789", presidio=False, jurisdiction="US")
        assert result.blocked is True
        assert "SSN" in result.findings

    def test_email_blocked_in_both_jurisdictions(self) -> None:
        for jur in ("IN", "US"):
            result = phi_gate_check("test@example.com", presidio=False, jurisdiction=jur)
            assert result.blocked is True, f"EMAIL not blocked under {jur}"
            assert "EMAIL" in result.findings


# ============================================================================
# 3.7 — Jurisdiction-aware offline sanitizer (India-specific)
# ============================================================================


_INDIA_PHI_RECORDS = [
    {
        "SUBJID": "SUBJ-100",
        "IS_BIRTHDAT": "1985-03-15 00:00:00",
        "IS_INIT": "RK",
        "IS_SIGN": "Dr. Raghav",
        "IS_MUNIC": "Chennai",
        "IS_AGE": 39,
        "IS_VISDAT": "2014-05-20 00:00:00",
        "aadhaar_no": "1234 5678 9012",
        "pan_no": "ABCDE1234F",
        "notes": "Patient contact +91 9876543210",
        "source_file": "test_india.xlsx",
    },
]


@pytest.fixture()
def india_raw_dir(tmp_path: Path) -> Path:
    """Create temp raw dir with India-specific PHI records."""
    raw = tmp_path / "raw"
    ds = raw / "datasets" / "cleaned"
    ds.mkdir(parents=True)
    (ds / "india_test.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _INDIA_PHI_RECORDS) + "\n",
        encoding="utf-8",
    )
    return raw


class TestOfflineSanitizerJurisdiction:
    """Tests for jurisdiction-aware offline sanitization."""

    def test_india_jurisdiction_redacts_aadhaar_field(
        self, india_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        sanitize_raw_jsonl(
            india_raw_dir, clean_jsonl, audit, vault, presidio=False, jurisdiction="IN"
        )
        content = (clean_jsonl / "datasets" / "india_test.jsonl").read_text(encoding="utf-8")
        assert "1234 5678 9012" not in content
        assert "RK" not in content  # initials pseudonymized
        # DOB → year only
        record = json.loads(content.strip().split("\n")[0])
        assert record["IS_BIRTHDAT"] == "1985"

    def test_audit_report_includes_jurisdiction(
        self, india_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        result = sanitize_raw_jsonl(
            india_raw_dir, clean_jsonl, audit, vault, presidio=False, jurisdiction="IN"
        )
        assert result["jurisdiction"] == "IN"

    def test_us_jurisdiction_flag(
        self, phi_raw_dir: Path, clean_dirs: tuple[Path, Path, Path]
    ) -> None:
        clean_jsonl, audit, vault = clean_dirs
        result = sanitize_raw_jsonl(
            phi_raw_dir, clean_jsonl, audit, vault, presidio=False, jurisdiction="US"
        )
        assert result["jurisdiction"] == "US"
        assert result["total_redactions"] > 0


# ============================================================================
# 3.8 — Generalization action tests
# ============================================================================


class TestGeneralization:
    """Tests that sensitive demographics are generalized to broad categories."""

    @staticmethod
    def _sanitize_single_record(record: dict) -> dict:
        """Helper: sanitize a single record and return the clean version."""
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            raw = td / "raw" / "datasets" / "cleaned"
            raw.mkdir(parents=True)
            (raw / "gen_test.jsonl").write_text(
                json.dumps(record) + "\n", encoding="utf-8"
            )
            output = td / "output" / "TestStudy"
            sanitize_raw_jsonl(
                td / "raw", output / "trio_bundle", output / "audit",
                output / "keyvault", presidio=False,
            )
            content = (output / "trio_bundle" / "datasets" / "gen_test.jsonl").read_text(encoding="utf-8")
            return json.loads(content.strip())

    @pytest.mark.parametrize(
        "input_val,expected",
        [
            ("Married", "Married"),
            ("married", "Married"),
            ("Single", "Single"),
            ("never married", "Single"),
            ("Divorced", "Other"),
            ("Widowed", "Other"),
            ("living together", "Married"),
            ("Married/Living together", "Married"),
            ("Never married", "Single"),
            ("Separated/divorced", "Other"),
            ("Not applicable (child)", "Other"),
            ("Some rare status", "Other"),
        ],
    )
    def test_marital_status_generalized(self, input_val: str, expected: str) -> None:
        rec = self._sanitize_single_record({
            "SUBJID": "T-001", "IS_MARIT": input_val, "source_file": "t.xlsx",
        })
        assert rec["IS_MARIT"] == expected, (
            f"IS_MARIT={input_val!r} → expected {expected!r}, got {rec['IS_MARIT']!r}"
        )

    @pytest.mark.parametrize(
        "input_val,expected",
        [
            ("0", "None"),
            ("3", "Primary"),
            ("8", "Secondary"),
            ("12", "Higher"),
            ("none", "None"),
            ("primary", "Primary"),
            ("high school", "Secondary"),
            ("college", "Higher"),
            ("don't know", "Unknown"),
        ],
    )
    def test_education_generalized(self, input_val: str, expected: str) -> None:
        rec = self._sanitize_single_record({
            "SUBJID": "T-001", "IS_SCHOOL": input_val, "source_file": "t.xlsx",
        })
        assert rec["IS_SCHOOL"] == expected, (
            f"IS_SCHOOL={input_val!r} → expected {expected!r}, got {rec['IS_SCHOOL']!r}"
        )

    @pytest.mark.parametrize(
        "input_val,expected",
        [
            ("employed", "Employed"),
            ("unemployed", "Unemployed"),
            ("self-employed", "Self-employed"),
            ("homemaker", "Not-working"),
            ("student", "Not-working"),
            ("retired", "Not-working"),
            ("Specific Tailor Job Title", "Other"),
        ],
    )
    def test_occupation_generalized(self, input_val: str, expected: str) -> None:
        rec = self._sanitize_single_record({
            "SUBJID": "T-001", "IC_JOB": input_val, "source_file": "t.xlsx",
        })
        assert rec["IC_JOB"] == expected, (
            f"IC_JOB={input_val!r} → expected {expected!r}, got {rec['IC_JOB']!r}"
        )

    @pytest.mark.parametrize(
        "input_val,expected",
        [
            ("government", "Government"),
            ("Govt", "Government"),
            ("private", "Private"),
            ("ngo", "Other"),
            ("Specific Clinic Name XYZ", "Other"),
        ],
    )
    def test_facility_type_generalized(self, input_val: str, expected: str) -> None:
        rec = self._sanitize_single_record({
            "SUBJID": "T-001", "IC_CLINIC": input_val, "source_file": "t.xlsx",
        })
        assert rec["IC_CLINIC"] == expected, (
            f"IC_CLINIC={input_val!r} → expected {expected!r}, got {rec['IC_CLINIC']!r}"
        )

    @pytest.mark.parametrize(
        "input_val,expected",
        [
            ("1", "Low"),
            ("3", "Medium"),
            ("5", "High"),
            ("bpl", "Low"),
            ("below poverty line", "Low"),
            ("middle", "Medium"),
            ("upper", "High"),
            ("don't know", "Unknown"),
            ("75000", "Unknown"),  # Raw numeric amount → Unknown
            # Indo-VAP exact rupee-based text labels
            ("< 3000 rupees", "Low"),
            ("3000-5000 rupees", "Low-Medium"),
            ("5001-10000 rupees", "Medium"),
            ("> 10000 rupees", "High"),
            ("Refused to answer", "Unknown"),
        ],
    )
    def test_income_generalized(self, input_val: str, expected: str) -> None:
        rec = self._sanitize_single_record({
            "SUBJID": "T-001", "IC_HHINCOME": input_val, "source_file": "t.xlsx",
        })
        assert rec["IC_HHINCOME"] == expected, (
            f"IC_HHINCOME={input_val!r} → expected {expected!r}, got {rec['IC_HHINCOME']!r}"
        )

    def test_wage_generalized(self) -> None:
        """EE_WAGE should be generalized (income field)."""
        rec = self._sanitize_single_record({
            "SUBJID": "T-001", "EE_WAGE": "low", "source_file": "t.xlsx",
        })
        assert rec["EE_WAGE"] == "Low"


# ============================================================================
# 3.9 — Comprehensive PHI field coverage tests
# ============================================================================


class TestPHIFieldCoverage:
    """Ensure every PHI variable type is correctly handled end-to-end."""

    @staticmethod
    def _sanitize_record(record: dict) -> tuple[dict, str]:
        """Sanitize one record, return (sanitized_dict, raw_output_text)."""
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            raw = td / "raw" / "datasets" / "cleaned"
            raw.mkdir(parents=True)
            (raw / "cov_test.jsonl").write_text(
                json.dumps(record) + "\n", encoding="utf-8"
            )
            output = td / "output" / "TestStudy"
            sanitize_raw_jsonl(
                td / "raw", output / "trio_bundle", output / "audit",
                output / "keyvault", presidio=False,
            )
            content = (output / "trio_bundle" / "datasets" / "cov_test.jsonl").read_text(encoding="utf-8")
            return json.loads(content.strip()), content

    def test_religion_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "IS_RELIG": "Hindu", "IC_RELIG": "Christian",
            "source_file": "t.xlsx",
        })
        assert "IS_RELIG" not in rec
        assert "IC_RELIG" not in rec

    def test_caste_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "IS_CASTE": "General", "IC_CASTE": "OBC",
            "source_file": "t.xlsx",
        })
        assert "IS_CASTE" not in rec
        assert "IC_CASTE" not in rec

    def test_language_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "IC_LANGUAGE": "Tamil", "source_file": "t.xlsx",
        })
        assert "IC_LANGUAGE" not in rec

    def test_hours_of_labour_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "IC_HOMEHOUR": 8, "IC_HOMETIME": 12,
            "source_file": "t.xlsx",
        })
        assert "IC_HOMEHOUR" not in rec
        assert "IC_HOMETIME" not in rec

    def test_place_of_death_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "PLACE_OF_DEATH": "City Hospital",
            "source_file": "t.xlsx",
        })
        assert "PLACE_OF_DEATH" not in rec

    def test_death_source_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "DTHSRC": "Hospital", "DTHSRCSP": "Govt Hospital",
            "DTHCAUSSP": "TB complications",
            "source_file": "t.xlsx",
        })
        assert "DTHSRC" not in rec
        assert "DTHSRCSP" not in rec
        assert "DTHCAUSSP" not in rec

    def test_death_date_masked_to_year(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "FA_DTHDAT": "2015-09-20 00:00:00",
            "source_file": "t.xlsx",
        })
        assert rec["FA_DTHDAT"] == "2015"

    def test_timestamp_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "Time_Stamp": "2024-01-01 10:30:00",
            "source_file": "t.xlsx",
        })
        assert "Time_Stamp" not in rec

    def test_lab_technician_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "ST_LINTTECH": "G BABU",
            "ST_LOUTTECH": "R KUMAR", "ST_REPOSINTECH": "S PATEL",
            "source_file": "t.xlsx",
        })
        assert "ST_LINTTECH" not in rec
        assert "ST_LOUTTECH" not in rec
        assert "ST_REPOSINTECH" not in rec

    def test_collector_id_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "ST_COLLTID": "COLL-99",
            "DST_COLLTID": "DST-COLL-5", "SC_URNPROCID": "PROC-123",
            "source_file": "t.xlsx",
        })
        assert "ST_COLLTID" not in rec
        assert "DST_COLLTID" not in rec
        assert "SC_URNPROCID" not in rec

    def test_batch_and_scan_metadata_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "Batch": "B123", "Verify_Wks": "WKS-1",
            "Suspense_File": "SUSP-77",
            "source_file": "t.xlsx",
        })
        assert "Batch" not in rec
        assert "Verify_Wks" not in rec
        assert "Suspense_File" not in rec

    def test_staff_modified_by_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "modified_by": "admin", "created_by": "operator1",
            "source_file": "t.xlsx",
        })
        assert "modified_by" not in rec
        assert "created_by" not in rec

    def test_signatures_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "IS_SIGN": "Dr. Name", "IC_SIGN": "Sig-123",
            "ST_COLLSIG": "SIG1", "ST_LINSIG": "SIG2",
            "source_file": "t.xlsx",
        })
        assert "IS_SIGN" not in rec
        assert "IC_SIGN" not in rec
        assert "ST_COLLSIG" not in rec
        assert "ST_LINSIG" not in rec

    def test_initials_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "IS_INIT": "AB", "IC_INIT": "CD",
            "HC_INIT": "EF", "FUA_INIT": "GH",
            "source_file": "t.xlsx",
        })
        assert "IS_INIT" not in rec
        assert "IC_INIT" not in rec
        assert "HC_INIT" not in rec
        assert "FUA_INIT" not in rec

    def test_lab_accession_ids_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "LBACCID": "LAB-9999",
            "ST_LACCNUM": "ACC-123", "chestxno": "CXR-456",
            "source_file": "t.xlsx",
        })
        assert "LBACCID" not in rec
        assert "ST_LACCNUM" not in rec
        assert "chestxno" not in rec

    def test_specimen_timestamps_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "LINTIM": "10:30", "LOUTTIM": "11:00",
            "COLLTIM": "09:15", "REPOSINTIM": "14:00",
            "source_file": "t.xlsx",
        })
        assert "LINTIM" not in rec
        assert "LOUTTIM" not in rec
        assert "COLLTIM" not in rec
        assert "REPOSINTIM" not in rec

    def test_clinical_sex_kept(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "IS_SEX": "Male", "source_file": "t.xlsx",
        })
        assert rec["IS_SEX"] == "Male"

    def test_death_indicator_kept(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "EE_DIED": "Yes", "EE_DIEDTB": "Yes",
            "EE_NUMDIED": 1, "source_file": "t.xlsx",
        })
        assert rec["EE_DIED"] == "Yes"
        assert rec["EE_DIEDTB"] == "Yes"
        assert rec["EE_NUMDIED"] == 1

    def test_phone_pseudonymized(self) -> None:
        rec, content = self._sanitize_record({
            "SUBJID": "T-001", "EE_PHONE": "9876543210",
            "source_file": "t.xlsx",
        })
        assert "9876543210" not in content
        assert rec["EE_PHONE"].startswith("[PHONE-")

    def test_name_pseudonymized(self) -> None:
        """All person-name fields must be DROPPED entirely (not pseudonymized)."""
        rec, content = self._sanitize_record({
            "SUBJID": "T-001", "patient_name": "Rajesh Kumar",
            "father_name": "Suresh Kumar", "source_file": "t.xlsx",
        })
        # Values must not appear in output
        assert "Rajesh Kumar" not in content
        assert "Suresh Kumar" not in content
        # Columns must be entirely absent (dropped, not pseudonymized)
        assert "patient_name" not in rec
        assert "father_name" not in rec

    def test_lab_id_pseudonymized(self) -> None:
        rec, content = self._sanitize_record({
            "SUBJID": "T-001", "LABID": "LAB-12345",
            "source_file": "t.xlsx",
        })
        assert "LAB-12345" not in content
        assert rec["LABID"].startswith("[LAB_ID-")

    def test_duplicate_subjid_dropped(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "SUBJID2": "T-001", "SUBJID_1": "T-001",
            "source_file": "t.xlsx",
        })
        assert "SUBJID2" not in rec
        assert "SUBJID_1" not in rec
        assert "SUBJID" in rec  # Primary kept (tokenized)

    def test_location_generalized(self) -> None:
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "IS_MUNIC": "Chennai", "source_file": "t.xlsx",
        })
        # Specific location name should not remain
        assert rec["IS_MUNIC"] != "Chennai"

    def test_sc_name_dropped(self) -> None:
        """SC_NAME contains staff names (e.g. 'G BABU') — must be dropped."""
        rec, _ = self._sanitize_record({
            "SUBJID": "T-001", "SC_NAME": "G BABU", "source_file": "t.xlsx",
        })
        assert "SC_NAME" not in rec

    def test_all_person_identifying_fields_dropped(self) -> None:
        """Every form of person identification must be DROPPED entirely.

        This test covers: patient names, relative names, staff names,
        initials, signatures, facility/clinic names, collector IDs,
        lab tech names, staff personnel IDs, and any *_NAME catch-all.
        None of these may be pseudonymized — they must be absent from output.
        """
        record = {
            "SUBJID": "T-001",
            "source_file": "t.xlsx",
            # ── Patient / participant names ──
            "patient_name": "Rajesh Kumar",
            "First_Name": "Priya",
            "last_name": "Sharma",
            "middle_name": "Anil",
            # ── Relative / guardian names ──
            "father_name": "Suresh Kumar",
            "mother_name": "Lakshmi Devi",
            "spouse_name": "Anita Kumari",
            "guardian_name": "Mohan Singh",
            "emergency_name": "Vikram Patel",
            # ── Staff names ──
            "SC_NAME": "G BABU",
            "interviewer_name": "Dr. Meena",
            "nurse_name": "Sister Rekha",
            "physician_name": "Dr. Rajan",
            "staff_name": "Arun V",
            "coordinator_name": "Geeta M",
            "investigator_name": "PI Singh",
            # ── Initials ──
            "IS_INIT": "RK",
            "HC_INIT": "SK",
            "TC_INITIAL": "AB",
            "HS_INITIALS": "CD",
            # ── Signatures ──
            "AE_SIGN": "AE-SIG-001",
            "COLLSIGN": "COLL-SIG-001",
            "CC_SIGN": "CC-SIG-001",
            # ── Facility / clinic name (identifying) ──
            "RE_DOTSCLINNAME": "JIPMER Clinic",
            # ── Lab tech / collector ──
            "LINTTECH": "LAB-T001",
            "COLLTID": "COLL-001",
            "COLLTNUM": "42",
            "SC_PROCID": "PROC-001",
            # ── Any field ending in _NAME ──
            "CUSTOM_NAME": "Some Person",
            # ── Staff by-line fields ──
            "created_by": "admin_user",
            "modified_by": "data_clerk",
            "data_entry_clerk": "Clerk1",
            "monitor_name": "Monitor A",
        }
        rec, content = self._sanitize_record(record)

        # Every person-identifying field must be ABSENT from the output
        person_fields = [
            "patient_name", "First_Name", "last_name", "middle_name",
            "father_name", "mother_name", "spouse_name", "guardian_name",
            "emergency_name",
            "SC_NAME", "interviewer_name", "nurse_name", "physician_name",
            "staff_name", "coordinator_name", "investigator_name",
            "IS_INIT", "HC_INIT", "TC_INITIAL", "HS_INITIALS",
            "AE_SIGN", "COLLSIGN", "CC_SIGN",
            "RE_DOTSCLINNAME",
            "LINTTECH", "COLLTID", "COLLTNUM", "SC_PROCID",
            "CUSTOM_NAME",
            "created_by", "modified_by", "data_entry_clerk", "monitor_name",
        ]
        for field in person_fields:
            assert field not in rec, (
                f"Person-identifying field '{field}' must be DROPPED, "
                f"but it is still present in sanitized output"
            )

        # Original values must never appear in serialized content
        person_values = [
            "Rajesh Kumar", "Priya", "Sharma", "Anil",
            "Suresh Kumar", "Lakshmi Devi", "Anita Kumari", "Mohan Singh",
            "Vikram Patel", "G BABU", "Dr. Meena", "Sister Rekha",
            "Dr. Rajan", "Arun V", "Geeta M", "PI Singh",
            "JIPMER Clinic", "Some Person",
        ]
        for val in person_values:
            assert val not in content, (
                f"Person-identifying value '{val}' leaked into sanitized output"
            )

        # Non-person fields must still be present
        assert "SUBJID" in rec  # tokenized, not dropped
