"""Exhaustive edge-case tests for Indian PHI/PII detection and sanitization.

Validates PHI gate (online) and PHI sanitizer (offline) against every major
Indian identifier type per:
  * **IT Act 2000 / IT (Reasonable Security Practices) Rules 2011**
  * **Digital Personal Data Protection Act (DPDPA) 2023**
  * **Aadhaar (Targeted Delivery of Financial and Other Subsidies, Benefits
    and Services) Act 2016**

Identifier types tested:
  1. Aadhaar (12 digits — space, dash, and no-separator variants)
  2. PAN (Permanent Account Number — AAAAA9999A)
  3. EPIC / Voter ID (ABC1234567)
  4. Indian Driving Licence (state code + RTO + year + serial)
  5. Indian Passport (letter + 7 digits)
  6. Indian Mobile / Phone (+91, 0-prefix, bare 10-digit)
  7. Indian PIN Code (6-digit postal)
  8. Email addresses (various TLDs)
  9. IP addresses (v4)
  10. SSN (also appears in Indian clinical datasets shared with US sites)
  11. MRN (Medical Record Number)
  12. ISO dates (YYYY-MM-DD and YYYY-MM-DD HH:MM:SS)
  13. Titled person names (Dr., Mr., Mrs., Ms., Prof.)
  14. Two-word capitalized names (warn-only)
  15. M/D/Y dates (warn-only)
  16. Numeric IDs ≥ 8 digits (warn-only)
  17. Ration card numbers (warn-only, 10-12 digits)
  18. Field-name-aware detection (aadhaar_no, pan_number, voter_id, etc.)
  19. Embedded PHI in free-text notes
  20. Mixed PHI (multiple types in single string)

Each test verifies:
  * PHI gate **blocks** (for blocking-tier patterns) or **warns** (for warn-tier)
  * PHI sanitizer **redacts** the value and replaces with pseudonym tag
  * No raw PHI leaks into clean output
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.security.phi_gate import phi_gate_check
from scripts.security.phi_sanitizer import sanitize_raw_jsonl

# ============================================================================
# Helper: run sanitizer on a single dataset record and return clean content
# ============================================================================


def _sanitize_record_text(
    tmp_path: Path,
    record: dict,
    filename: str = "test.jsonl",
) -> str:
    """Write one raw record, sanitize it, and return the clean JSONL text.

    The sanitizer now enforces output-zone boundaries for clean, audit, and
    keyvault artifacts, so this helper writes those paths under
    ``tmp_path/output/...``.
    """
    raw = tmp_path / "raw"
    ds = raw / "datasets" / "cleaned"
    ds.mkdir(parents=True, exist_ok=True)
    (ds / filename).write_text(json.dumps(record) + "\n", encoding="utf-8")

    output_root = tmp_path / "output" / "TestStudy"
    clean_jsonl = output_root / "trio_bundle"
    audit = output_root / "audit"
    vault = output_root / "keyvault"

    sanitize_raw_jsonl(
        raw,
        clean_jsonl,
        audit,
        vault,
        presidio=False,
        jurisdiction="IN",
    )
    return (clean_jsonl / "datasets" / filename).read_text(encoding="utf-8")


# ============================================================================
# 1. AADHAAR — 12-digit UID (space, dash, no-separator variants)
# ============================================================================


class TestAadhaarEdgeCases:
    """Aadhaar numbers in all common formatting variants."""

    @pytest.mark.parametrize(
        "aadhaar,desc",
        [
            ("1234 5678 9012", "space-separated"),
            ("1234-5678-9012", "dash-separated"),
            ("123456789012", "no separator"),
            ("9876 5432 1098", "high first digit, space"),
            ("9876-5432-1098", "high first digit, dash"),
            ("987654321098", "high first digit, no sep"),
            ("2345 6789 0123", "mixed digits, space"),
        ],
        ids=lambda x: x if isinstance(x, str) and len(x) < 30 else "",
    )
    def test_gate_blocks_aadhaar(self, aadhaar: str, desc: str) -> None:
        result = phi_gate_check(f"Patient UID: {aadhaar}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"Aadhaar ({desc}) {aadhaar!r} not blocked"
        assert "AADHAAR" in result.findings

    def test_gate_blocks_aadhaar_in_sentence(self) -> None:
        text = "Enrolled with Aadhaar number 4567 8901 2345 at site 3."
        result = phi_gate_check(text, presidio=False, jurisdiction="IN")
        assert result.blocked is True
        assert "AADHAAR" in result.findings

    def test_sanitizer_redacts_aadhaar_field(self, tmp_path: Path) -> None:
        record = {
            "aadhaar_no": "1234 5678 9012",
            "notes": "Standard enrollment",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "1234 5678 9012" not in content
        assert "1234" not in content  # no partial leak

    def test_sanitizer_redacts_aadhaar_dash_field(self, tmp_path: Path) -> None:
        record = {
            "uid_no": "9876-5432-1098",
            "notes": "Verified",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "9876-5432-1098" not in content

    def test_sanitizer_redacts_aadhaar_embedded_in_notes(self, tmp_path: Path) -> None:
        record = {
            "notes": "Subject enrolled with UID 5678 9012 3456 at clinic",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "5678 9012 3456" not in content


# ============================================================================
# 2. PAN — Permanent Account Number (AAAAA9999A)
# ============================================================================


class TestPANEdgeCases:
    """PAN numbers in various formats."""

    @pytest.mark.parametrize(
        "pan",
        [
            "ABCDE1234F",
            "ZZZZZ9999Z",
            "AABCP1234R",  # Company PAN (4th char = C)
            "AAGPH5678Q",  # HUF PAN (4th char = H)
            "ABJPK9012L",  # Individual PAN (4th char = P)
        ],
    )
    def test_gate_blocks_pan(self, pan: str) -> None:
        result = phi_gate_check(f"PAN: {pan}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"PAN {pan!r} not blocked"
        assert "PAN" in result.findings

    def test_gate_blocks_pan_in_sentence(self) -> None:
        text = "Tax returns filed under PAN ABJPK9012L for FY 2023-24."
        result = phi_gate_check(text, presidio=False, jurisdiction="IN")
        assert result.blocked is True
        assert "PAN" in result.findings

    def test_sanitizer_redacts_pan_field(self, tmp_path: Path) -> None:
        record = {
            "pan_number": "ABCDE1234F",
            "notes": "Enrollment form",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "ABCDE1234F" not in content

    def test_sanitizer_redacts_pan_embedded_in_notes(self, tmp_path: Path) -> None:
        record = {
            "notes": "Submitted PAN ABJPK9012L at registration",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "ABJPK9012L" not in content


# ============================================================================
# 3. EPIC / Voter ID (ABC1234567)
# ============================================================================


class TestVoterIDEdgeCases:
    """EPIC / Voter ID patterns."""

    @pytest.mark.parametrize(
        "voter_id",
        [
            "ABC1234567",
            "ZZZ9999999",
            "XYZ0000001",
            "MNO5678901",
        ],
    )
    def test_gate_blocks_voter_id(self, voter_id: str) -> None:
        result = phi_gate_check(f"Voter ID: {voter_id}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"Voter ID {voter_id!r} not blocked"
        assert "EPIC_VOTER_ID" in result.findings

    def test_sanitizer_redacts_voter_id_field(self, tmp_path: Path) -> None:
        record = {
            "voter_id": "ABC1234567",
            "notes": "Verified voter ID at site",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "ABC1234567" not in content


# ============================================================================
# 4. Indian Driving Licence (XX00 YYYY NNNNNNN)
# ============================================================================


class TestIndianDLEdgeCases:
    """Indian driving licence in various state formats."""

    @pytest.mark.parametrize(
        "dl,desc",
        [
            ("KA0120141234567", "Karnataka, no space"),
            ("MH0220201234567", "Maharashtra, no space"),
            ("DL0420191234567", "Delhi, no space"),
            ("TN0120181234567", "Tamil Nadu, no space"),
            ("KA01 20141234567", "Karnataka, space after RTO"),
        ],
    )
    def test_gate_blocks_indian_dl(self, dl: str, desc: str) -> None:
        result = phi_gate_check(f"DL number: {dl}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"Indian DL ({desc}) {dl!r} not blocked"
        assert "INDIAN_DL" in result.findings

    def test_sanitizer_redacts_dl_field(self, tmp_path: Path) -> None:
        record = {
            "driving_licence_no": "KA0120141234567",
            "notes": "Valid DL presented",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "KA0120141234567" not in content


# ============================================================================
# 5. Indian Passport (Letter + 7 digits)
# ============================================================================


class TestIndianPassportEdgeCases:
    """Indian passport number patterns."""

    @pytest.mark.parametrize(
        "passport",
        [
            "J1234567",  # J-series
            "K9876543",  # K-series
            "L5678901",  # L-series
            "M0000001",  # M-series
            "A1234567",  # Older A-series
        ],
    )
    def test_gate_blocks_passport(self, passport: str) -> None:
        result = phi_gate_check(f"Passport: {passport}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"Passport {passport!r} not blocked"
        assert "INDIAN_PASSPORT" in result.findings

    def test_sanitizer_redacts_passport_field(self, tmp_path: Path) -> None:
        record = {
            "passport_number": "J1234567",
            "notes": "International travel history",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "J1234567" not in content

    def test_sanitizer_redacts_passport_in_notes(self, tmp_path: Path) -> None:
        record = {
            "notes": "Subject passport K9876543 verified at enrollment",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "K9876543" not in content


# ============================================================================
# 6. Indian Mobile / Phone
# ============================================================================


class TestIndianPhoneEdgeCases:
    """Indian phone numbers in all common formats."""

    @pytest.mark.parametrize(
        "phone,desc",
        [
            ("+91 9876543210", "with +91 space"),
            ("+919876543210", "with +91 no space"),
            ("+91-9876543210", "with +91 dash"),
            ("9876543210", "bare 10-digit"),
            ("8765432109", "starts with 8"),
            ("7654321098", "starts with 7"),
            ("6543210987", "starts with 6"),
        ],
    )
    def test_gate_blocks_indian_phone(self, phone: str, desc: str) -> None:
        result = phi_gate_check(f"Contact: {phone}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"Phone ({desc}) {phone!r} not blocked"
        # Should match either INDIAN_PHONE or PHONE
        assert any(f in result.findings for f in ("INDIAN_PHONE", "PHONE")), (
            f"Phone ({desc}) not detected: findings={result.findings}"
        )

    def test_gate_blocks_phone_in_sentence(self) -> None:
        text = "Emergency contact: call +91-9876543210 after hours."
        result = phi_gate_check(text, presidio=False, jurisdiction="IN")
        assert result.blocked is True

    def test_sanitizer_redacts_phone_field(self, tmp_path: Path) -> None:
        record = {
            "mobile_number": "+91 9876543210",
            "notes": "Primary contact",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "9876543210" not in content

    def test_sanitizer_redacts_phone_in_notes(self, tmp_path: Path) -> None:
        record = {
            "notes": "Reach patient at 8765432109 for follow-up",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "8765432109" not in content


# ============================================================================
# 7. Indian PIN Code (6-digit postal code)
# ============================================================================


class TestIndianPINCodeEdgeCases:
    """Indian PIN codes — 6 digits starting with 1-9."""

    @pytest.mark.parametrize(
        "pin,desc",
        [
            ("560001", "Bangalore"),
            ("110001", "New Delhi"),
            ("400001", "Mumbai"),
            ("600001", "Chennai"),
            ("700001", "Kolkata"),
            ("500001", "Hyderabad"),
        ],
    )
    def test_gate_blocks_pin(self, pin: str, desc: str) -> None:
        result = phi_gate_check(f"PIN code: {pin}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"PIN ({desc}) {pin!r} not blocked"
        assert "INDIAN_PIN" in result.findings

    def test_sanitizer_redacts_pin_field(self, tmp_path: Path) -> None:
        record = {
            "pin_code": "560001",
            "notes": "Residential address in Bangalore",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "560001" not in content


# ============================================================================
# 8. Email Addresses
# ============================================================================


class TestEmailEdgeCases:
    """Email addresses in various formats."""

    @pytest.mark.parametrize(
        "email",
        [
            "user@example.com",
            "first.last@hospital.co.in",
            "patient123@gmail.com",
            "dr.kumar@aiims.gov.in",
            "test+tag@domain.org",
            "user_name@sub.domain.ac.in",
        ],
    )
    def test_gate_blocks_email(self, email: str) -> None:
        result = phi_gate_check(f"Contact: {email}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"Email {email!r} not blocked"
        assert "EMAIL" in result.findings

    def test_sanitizer_redacts_email_in_notes(self, tmp_path: Path) -> None:
        record = {
            "notes": "Send reports to dr.kumar@aiims.gov.in",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "dr.kumar@aiims.gov.in" not in content


# ============================================================================
# 9. IP Addresses (v4)
# ============================================================================


class TestIPAddressEdgeCases:
    """IPv4 addresses."""

    @pytest.mark.parametrize(
        "ip",
        [
            "192.168.1.100",
            "10.0.0.1",
            "172.16.0.1",
            "203.0.113.50",
        ],
    )
    def test_gate_blocks_ip(self, ip: str) -> None:
        result = phi_gate_check(f"Server: {ip}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"IP {ip!r} not blocked"
        assert "IP" in result.findings


# ============================================================================
# 10. SSN (cross-border clinical datasets)
# ============================================================================


class TestSSNEdgeCases:
    """SSN patterns (appear in India-US multi-site datasets)."""

    @pytest.mark.parametrize(
        "ssn",
        [
            "123-45-6789",
            "987-65-4321",
            "000-12-3456",
        ],
    )
    def test_gate_blocks_ssn_in_india_jurisdiction(self, ssn: str) -> None:
        result = phi_gate_check(f"SSN: {ssn}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"SSN {ssn!r} not blocked under IN"
        assert "SSN" in result.findings


# ============================================================================
# 11. MRN (Medical Record Number)
# ============================================================================


class TestMRNEdgeCases:
    """Medical Record Number patterns."""

    @pytest.mark.parametrize(
        "mrn_text",
        [
            "MRN: 12345678",
            "MRN-87654321",
            "MRN:12345678",
            "mrn 9876543210",
            "MRN 123456",
        ],
    )
    def test_gate_blocks_mrn(self, mrn_text: str) -> None:
        result = phi_gate_check(mrn_text, presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"MRN {mrn_text!r} not blocked"
        assert "MRN" in result.findings


# ============================================================================
# 12. ISO Dates (clinical timestamps)
# ============================================================================


class TestISODateEdgeCases:
    """ISO date patterns — PHI because clinical dates can re-identify subjects."""

    @pytest.mark.parametrize(
        "date_str",
        [
            "2024-01-15",
            "1990-12-31",
            "2014-07-24 00:00:00",
            "2023-06-15 14:30:00",
        ],
    )
    def test_gate_blocks_iso_date(self, date_str: str) -> None:
        result = phi_gate_check(f"Visit date: {date_str}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"ISO date {date_str!r} not blocked"
        assert "DATE_ISO" in result.findings

    def test_sanitizer_redacts_clinical_date_field(self, tmp_path: Path) -> None:
        record = {
            "IS_BIRTHDAT": "1990-05-15 00:00:00",
            "VISDAT": "2024-01-15 00:00:00",
            "notes": "Standard visit",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "1990-05-15" not in content
        assert "2024-01-15" not in content


# ============================================================================
# 13. Titled Person Names (Dr., Mr., Mrs., Ms., Prof.)
# ============================================================================


class TestTitledNameEdgeCases:
    """Person names with honorific prefixes."""

    @pytest.mark.parametrize(
        "name",
        [
            "Dr. Kumar",
            "Mr. Patel",
            "Mrs. Sharma",
            "Ms. Gupta",
            "Prof. Singh",
            "Dr. Rajesh Kumar",
            "Mr. Amit Verma",
            "Dr Priya",  # without period
        ],
    )
    def test_gate_blocks_titled_names(self, name: str) -> None:
        result = phi_gate_check(f"Reviewed by {name}", presidio=False, jurisdiction="IN")
        assert result.blocked is True, f"Titled name {name!r} not blocked"
        assert "PERSON_NAME_PREFIX" in result.findings

    def test_sanitizer_redacts_titled_name_in_notes(self, tmp_path: Path) -> None:
        record = {
            "notes": "Dr. Rajesh Kumar reviewed the patient on ward rounds",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "Rajesh Kumar" not in content


# ============================================================================
# 14. Two-word Capitalized Names (warn-only)
# ============================================================================


class TestPersonNameWarnEdgeCases:
    """Two-word capitalized names — warn tier (not blocking)."""

    @pytest.mark.parametrize(
        "name",
        [
            "Rajesh Kumar",
            "Priya Sharma",
            "Amit Patel",
            "Sita Devi",
        ],
    )
    def test_gate_warns_on_person_name(self, name: str) -> None:
        result = phi_gate_check(name, presidio=False, jurisdiction="IN")
        assert "PERSON_NAME" in result.findings, f"Person name {name!r} not in findings"

    def test_sanitizer_redacts_person_name_in_notes(self, tmp_path: Path) -> None:
        """Sanitizer uses ALL patterns (blocking + warn), so names are redacted."""
        record = {
            "notes": "Refer to Rajesh Kumar for follow-up care",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "Rajesh Kumar" not in content


# ============================================================================
# 15. M/D/Y Dates (warn-only)
# ============================================================================


class TestMDYDateEdgeCases:
    """M/D/Y date patterns — warn tier."""

    @pytest.mark.parametrize(
        "date_str",
        [
            "01/15/2024",
            "7/30/2014",
            "12/31/99",
            "1/1/2023",
        ],
    )
    def test_gate_warns_on_mdy_date(self, date_str: str) -> None:
        result = phi_gate_check(f"Date: {date_str}", presidio=False, jurisdiction="IN")
        assert "DATE_MDY" in result.findings

    def test_sanitizer_redacts_mdy_date_in_notes(self, tmp_path: Path) -> None:
        record = {
            "notes": "Patient visit on 01/15/2024 at site 3",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "01/15/2024" not in content


# ============================================================================
# 16. Numeric IDs ≥ 8 digits (warn-only)
# ============================================================================


class TestNumericIDEdgeCases:
    """Bare numeric IDs of 8-10 digits — warn tier."""

    @pytest.mark.parametrize(
        "numeric_id",
        [
            "12345678",
            "9876543210",
            "00001111222",
        ],
    )
    def test_gate_warns_on_numeric_id(self, numeric_id: str) -> None:
        result = phi_gate_check(f"ID: {numeric_id}", presidio=False, jurisdiction="IN")
        # Should appear in findings (either as NUMERIC_ID or AADHAAR depending on length)
        assert len(result.findings) > 0, f"Numeric ID {numeric_id!r} produced no findings"


# ============================================================================
# 17. Ration Card Numbers (warn-only, 10-12 digits)
# ============================================================================


class TestRationCardEdgeCases:
    """Ration card numbers — India warn tier."""

    @pytest.mark.parametrize(
        "rc_num",
        [
            "1234567890",  # 10 digits
            "12345678901",  # 11 digits
            "123456789012",  # 12 digits
        ],
    )
    def test_gate_warns_on_ration_card(self, rc_num: str) -> None:
        result = phi_gate_check(f"Ration card: {rc_num}", presidio=False, jurisdiction="IN")
        assert len(result.findings) > 0, f"Ration card {rc_num!r} produced no findings"


# ============================================================================
# 18. Field-Name-Aware Detection
# ============================================================================


class TestFieldNameAwareDetection:
    """Sanitizer must detect PHI based on field names, not just values."""

    @pytest.mark.parametrize(
        "field_name,value,should_not_contain",
        [
            ("aadhaar_no", "1234 5678 9012", "1234 5678 9012"),
            ("aadhar", "987654321098", "987654321098"),
            ("uid_no", "1111 2222 3333", "1111 2222 3333"),
            ("pan_no", "ABCDE1234F", "ABCDE1234F"),
            ("pan_number", "ZZZZZ9999Z", "ZZZZZ9999Z"),
            ("voter_id", "ABC1234567", "ABC1234567"),
            ("epic_no", "XYZ9876543", "XYZ9876543"),
            ("driving_licence_no", "KA0120141234567", "KA0120141234567"),
            ("dl_number", "MH0220201234567", "MH0220201234567"),
            ("passport_no", "J1234567", "J1234567"),
            ("mobile_no", "+91 9876543210", "9876543210"),
            ("phone_number", "8765432109", "8765432109"),
            ("contact_no", "7654321098", "7654321098"),
            ("pin_code", "560001", "560001"),
            ("father_name", "Ramesh Kumar", "Ramesh Kumar"),
            ("mother_name", "Sita Devi", "Sita Devi"),
            ("spouse_name", "Priya Sharma", "Priya Sharma"),
        ],
    )
    def test_sanitizer_redacts_by_field_name(
        self,
        tmp_path: Path,
        field_name: str,
        value: str,
        should_not_contain: str,
    ) -> None:
        record = {
            field_name: value,
            "notes": "Standard enrollment",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path / field_name, record)
        assert should_not_contain not in content, (
            f"Field {field_name!r} value {value!r} leaked into clean output"
        )

    @pytest.mark.parametrize(
        "field_name,category",
        [
            ("caste", "SENSITIVE_CATEGORY"),
            ("tribe", "SENSITIVE_CATEGORY"),
            ("community", "SENSITIVE_CATEGORY"),
            ("religion", "SENSITIVE_CATEGORY"),
        ],
    )
    def test_sanitizer_redacts_sensitive_category_fields(
        self, tmp_path: Path, field_name: str, category: str
    ) -> None:
        """Caste, tribe, community, religion are sensitive personal data under DPDPA."""
        record = {
            field_name: "Test Value",
            "notes": "Enrollment form",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path / field_name, record)
        assert "Test Value" not in content, (
            f"Sensitive field {field_name!r} value leaked into clean output"
        )

    @pytest.mark.parametrize(
        "field_name",
        [
            "IS_BIRTHDAT",
            "VISDAT",
            "ICFDT",
            "COMPDAT",
            "TBTXDT",
            "ENRDT",
            "SCRDT",
            "RANDDT",
            "DTHDAT",
            "ONSDT",
            "ENDDT",
            "ADMDT",
            "DISDT",
            "RXSTDT",
            "RXENDT",
            "FOLDT",
        ],
    )
    def test_sanitizer_redacts_clinical_date_fields(self, tmp_path: Path, field_name: str) -> None:
        """All clinical date fields must be pseudonymized."""
        record = {
            field_name: "2014-07-24 00:00:00",
            "notes": "Standard visit record",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path / field_name, record)
        assert "2014-07-24" not in content, (
            f"Clinical date field {field_name!r} value leaked into clean output"
        )

    def test_sanitizer_redacts_subject_id(self, tmp_path: Path) -> None:
        """SUBJID must always be tokenized (sequential token, not pseudonymized)."""
        record = {
            "SUBJID": "SUBJ-IN-001",
            "notes": "Enrolled",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        parsed = json.loads(content.strip())
        # Sequential tokenization produces SUBJ-NNNN tokens
        assert parsed["SUBJID"].startswith("SUBJ-"), (
            f"Expected sequential token (SUBJ-NNNN), got {parsed['SUBJID']!r}"
        )
        assert parsed["SUBJID"] != "SUBJ-IN-001", "Original subject ID leaked"

    def test_sanitizer_redacts_initials(self, tmp_path: Path) -> None:
        """Patient initials (IS_INIT) must be pseudonymized."""
        record = {
            "IS_INIT": "RK",
            "notes": "Standard enrollment",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert "RK" not in json.loads(content.strip()).get("IS_INIT", ""), (
            "Initials not pseudonymized"
        )

    def test_sanitizer_keeps_location_fields(self, tmp_path: Path) -> None:
        """Location fields are generalized to broad categories to prevent re-identification.

        Per the updated phi_rules.py policy, location fields (municipality,
        city, district, village, etc.) are generalized to remove specific
        location names that could identify individuals in small populations.
        """
        for field in ("IS_MUNIC", "city", "district", "village", "taluk", "panchayat"):
            record = {
                field: "Bangalore",
                "notes": "Patient location",
                "source_file": "test.xlsx",
            }
            content = _sanitize_record_text(tmp_path / field, record)
            parsed = json.loads(content.strip())
            # Specific location name must NOT survive — generalized to "Other"
            assert parsed.get(field) != "Bangalore", (
                f"Location field {field!r} should be generalized, not preserved as-is"
            )


# ============================================================================
# 19. Embedded PHI in Free-Text Notes
# ============================================================================


class TestEmbeddedPHIInNotes:
    """PHI embedded within free-text clinical notes."""

    @pytest.mark.parametrize(
        "notes,phi_fragment",
        [
            (
                "Subject with Aadhaar 1234 5678 9012 enrolled at site 3",
                "1234 5678 9012",
            ),
            (
                "PAN ABCDE1234F verified at registration desk",
                "ABCDE1234F",
            ),
            (
                "Call patient at +91-9876543210 for results",
                "9876543210",
            ),
            (
                "Send report to test.user@hospital.co.in",
                "test.user@hospital.co.in",
            ),
            (
                "Dr. Rajesh Kumar performed the procedure",
                "Rajesh Kumar",
            ),
            (
                "Follow-up on 2024-01-15 at clinic",
                "2024-01-15",
            ),
            (
                "Passport J1234567 presented for identity verification",
                "J1234567",
            ),
            (
                "Patient from PIN 560001 area",
                "560001",
            ),
            (
                "Server logs at 192.168.1.100 contain records",
                "192.168.1.100",
            ),
            (
                "MRN: 12345678 admitted to ICU",
                "12345678",
            ),
        ],
    )
    def test_sanitizer_redacts_embedded_phi(
        self, tmp_path: Path, notes: str, phi_fragment: str
    ) -> None:
        record = {
            "notes": notes,
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path / phi_fragment[:8], record)
        assert phi_fragment not in content, f"Embedded PHI {phi_fragment!r} leaked in notes"


# ============================================================================
# 20. Mixed PHI (multiple types in single string)
# ============================================================================


class TestMixedPHI:
    """Multiple PHI types in a single string — all must be caught."""

    def test_gate_blocks_mixed_phi(self) -> None:
        text = (
            "Patient Dr. Kumar (Aadhaar 1234 5678 9012, PAN ABCDE1234F) "
            "reachable at +91-9876543210 or dr.kumar@hospital.co.in"
        )
        result = phi_gate_check(text, presidio=False, jurisdiction="IN")
        assert result.blocked is True
        # Should detect at least Aadhaar, PAN, phone, email, and titled name
        expected_types = {"AADHAAR", "PAN", "EMAIL"}
        found = set(result.findings)
        missing = expected_types - found
        assert not missing, f"Missing PHI types in mixed scan: {missing}"

    def test_sanitizer_redacts_all_mixed_phi(self, tmp_path: Path) -> None:
        record = {
            "SUBJID": "SUBJ-MIX-001",
            "aadhaar_no": "1234 5678 9012",
            "pan_number": "ABCDE1234F",
            "mobile_no": "+91 9876543210",
            "IS_BIRTHDAT": "1985-03-15 00:00:00",
            "IS_MUNIC": "Chennai",
            "IS_INIT": "RK",
            "notes": "Dr. Kumar enrolled patient at site 3, email: test@clinic.com",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)

        # These PHI values must be redacted/tokenized/masked
        for phi in [
            "SUBJ-MIX-001",
            "1234 5678 9012",
            "ABCDE1234F",
            "9876543210",
            "1985-03-15",
            "test@clinic.com",
        ]:
            assert phi not in content, f"Mixed PHI {phi!r} leaked into clean output"

        # Location fields are generalized (specific names removed)
        parsed = json.loads(content.strip())
        assert parsed.get("IS_MUNIC") != "Chennai", (
            "Location field IS_MUNIC should be generalized, not preserved as-is"
        )

    def test_gate_blocks_evidence_chunks_with_mixed_phi(self) -> None:
        """Gate scans multiple evidence chunks — PHI in ANY chunk should block."""
        chunks = [
            "The enrollment rate for the study was 85%.",
            "Subject enrolled with Aadhaar 4567 8901 2345 at Bangalore site.",
            "No adverse events reported in week 1.",
        ]
        result = phi_gate_check(chunks, presidio=False, jurisdiction="IN")
        assert result.blocked is True
        assert "AADHAAR" in result.findings


# ============================================================================
# 21. Safe Text (no false positives on legitimate clinical queries)
# ============================================================================


class TestSafeTextNoFalsePositives:
    """Legitimate clinical queries must NOT be blocked."""

    @pytest.mark.parametrize(
        "query",
        [
            "What is the enrollment rate?",
            "How many patients completed the study?",
            "Show adverse event summary",
            "What variables are in the dataset?",
            "Describe the primary endpoint",
            "List all treatment arms",
            "What is the sample size?",
            "Show baseline demographics",
            "Compare treatment vs placebo outcomes",
            "What is the inclusion criteria?",
        ],
    )
    def test_safe_clinical_queries_not_blocked(self, query: str) -> None:
        result = phi_gate_check(query, presidio=False, jurisdiction="IN")
        assert result.blocked is False, (
            f"Safe query {query!r} was incorrectly blocked. Findings: {result.findings}"
        )


# ============================================================================
# 22. Boundary / Corner Cases
# ============================================================================


class TestBoundaryCornerCases:
    """Edge cases that test regex boundary accuracy."""

    def test_aadhaar_not_triggered_by_short_digits(self) -> None:
        """8-digit numbers should NOT match Aadhaar (needs 12)."""
        result = phi_gate_check("ID: 12345678", presidio=False, jurisdiction="IN")
        assert "AADHAAR" not in result.findings

    def test_pan_not_triggered_by_random_alphanumeric(self) -> None:
        """Random 10-char strings that don't match PAN format should not block as PAN."""
        result = phi_gate_check("Code: AB1234CDEF", presidio=False, jurisdiction="IN")
        assert "PAN" not in result.findings

    def test_pin_six_digits_starting_with_zero_not_matched(self) -> None:
        """PIN codes start with 1-9; 0XXXXX should not match INDIAN_PIN."""
        result = phi_gate_check("Code: 012345", presidio=False, jurisdiction="IN")
        assert "INDIAN_PIN" not in result.findings

    def test_indian_phone_five_digit_not_matched(self) -> None:
        """5-digit numbers should not match Indian phone."""
        result = phi_gate_check("Count: 98765", presidio=False, jurisdiction="IN")
        assert "INDIAN_PHONE" not in result.findings

    def test_multiple_aadhaar_in_same_text(self) -> None:
        """Two Aadhaar numbers in same text — both should be detected."""
        text = "UID1: 1234 5678 9012 and UID2: 9876-5432-1098"
        result = phi_gate_check(text, presidio=False, jurisdiction="IN")
        assert result.blocked is True
        assert "AADHAAR" in result.findings

    def test_gate_handles_empty_string(self) -> None:
        result = phi_gate_check("", presidio=False, jurisdiction="IN")
        assert result.blocked is False
        assert len(result.findings) == 0

    def test_gate_handles_empty_list(self) -> None:
        result = phi_gate_check([], presidio=False, jurisdiction="IN")
        assert result.blocked is False

    def test_gate_case_insensitive_jurisdiction(self) -> None:
        r1 = phi_gate_check("test", presidio=False, jurisdiction="in")
        r2 = phi_gate_check("test", presidio=False, jurisdiction="IN")
        assert r1.jurisdiction == r2.jurisdiction == "IN"

    def test_sanitizer_empty_notes_no_crash(self, tmp_path: Path) -> None:
        """Empty string values should not cause errors."""
        record = {
            "notes": "",
            "SUBJID": "",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        # Should complete without error
        assert content is not None

    def test_sanitizer_unicode_notes_no_crash(self, tmp_path: Path) -> None:
        """Unicode text (Hindi, Tamil, etc.) should not cause errors."""
        record = {
            "notes": "रोगी ने दवा ली। நோயாளி மருந்து எடுத்தார்.",
            "source_file": "test.xlsx",
        }
        content = _sanitize_record_text(tmp_path, record)
        assert content is not None
