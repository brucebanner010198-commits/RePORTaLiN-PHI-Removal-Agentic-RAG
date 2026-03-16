"""Tests for Phase 1 study intake and source selection.

Covers:
- 1.1 default study detection
- 1.2 ZIP upload intake
- 1.3 strict raw-tree validation
- 1.4 existing study collision detection
- 1.5 merge / skip handling
- 1.6 final validated handoff
"""

from __future__ import annotations

import shutil
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from scripts.intake.study_validator import (
    accept_new_study,
    apply_merge,
    apply_skip,
    detect_conflict,
    detect_valid_studies,
    extract_zip_to_staging,
    get_default_study,
    run_upload_intake,
    save_uploaded_zip,
    select_default_study,
    validate_extracted_tree,
)

# ── Helpers ───────────────────────────────────────────────────────────────


def _make_valid_study(base: Path, name: str = "TestStudy") -> Path:
    """Create a minimal valid study tree and return its path."""
    study = base / name
    (study / "datasets").mkdir(parents=True)
    (study / "annotated_pdfs").mkdir(parents=True)
    (study / "data_dictionary").mkdir(parents=True)
    # Add a sample file so directories aren't empty
    (study / "datasets" / "sample.csv").write_text("a,b\n1,2\n")
    return study


def _make_study_zip(name: str = "TestStudy") -> bytes:
    """Return a valid study ZIP as bytes."""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{name}/datasets/sample.csv", "a,b\n1,2\n")
        zf.writestr(f"{name}/annotated_pdfs/form.pdf", b"%PDF-fake")
        zf.writestr(f"{name}/data_dictionary/dict.xlsx", b"FAKE_EXCEL")
    return buf.getvalue()


def _make_invalid_zip_no_root() -> bytes:
    """ZIP with Trio folders at top level (no study root wrapper)."""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("datasets/sample.csv", "a,b\n1,2\n")
        zf.writestr("annotated_pdfs/form.pdf", b"%PDF-fake")
        zf.writestr("data_dictionary/dict.xlsx", b"FAKE_EXCEL")
    return buf.getvalue()


def _make_invalid_zip_missing_folder(name: str = "BadStudy") -> bytes:
    """ZIP missing annotated_pdfs/."""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{name}/datasets/sample.csv", "a,b\n1,2\n")
        zf.writestr(f"{name}/data_dictionary/dict.xlsx", b"FAKE_EXCEL")
    return buf.getvalue()


def _make_multi_root_zip() -> bytes:
    """ZIP with two top-level study directories."""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("StudyA/datasets/a.csv", "x\n1\n")
        zf.writestr("StudyB/datasets/b.csv", "y\n2\n")
    return buf.getvalue()


# ── 1.1 Default study detection ──────────────────────────────────────────


class TestDefaultStudyDetection:
    def test_detects_valid_study(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Indo-VAP")

        studies = detect_valid_studies(raw)
        assert len(studies) == 1
        assert studies[0].name == "Indo-VAP"
        assert studies[0].is_valid

    def test_ignores_incomplete_study(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        incomplete = raw / "BadStudy"
        (incomplete / "datasets").mkdir(parents=True)
        # Missing annotated_pdfs and data_dictionary

        studies = detect_valid_studies(raw)
        assert len(studies) == 0

    def test_ignores_hidden_dirs(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, ".hidden_study")

        studies = detect_valid_studies(raw)
        assert len(studies) == 0

    def test_ignores_system_dirs(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, ".DS_Store")

        studies = detect_valid_studies(raw)
        assert len(studies) == 0

    def test_returns_sorted(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Zebra")
        _make_valid_study(raw, "Alpha")

        studies = detect_valid_studies(raw)
        names = [s.name for s in studies]
        assert names == ["Alpha", "Zebra"]

    def test_empty_raw_dir(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        assert detect_valid_studies(raw) == []

    def test_nonexistent_raw_dir(self, tmp_path: Path):
        assert detect_valid_studies(tmp_path / "nope") == []

    def test_get_default_study(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Indo-VAP")

        default = get_default_study(raw)
        assert default is not None
        assert default.name == "Indo-VAP"

    def test_get_default_study_none(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        assert get_default_study(raw) is None


# ── 1.2 ZIP upload intake ────────────────────────────────────────────────


class TestZipUploadIntake:
    def test_save_uploaded_zip(self, tmp_path: Path):
        zip_bytes = _make_study_zip()
        zip_path = save_uploaded_zip(zip_bytes, tmp_path, session_id="s1")

        assert zip_path.exists()
        assert zip_path.name == "upload.zip"
        assert zip_path.parent.name == "s1"

    def test_extract_zip(self, tmp_path: Path):
        zip_bytes = _make_study_zip("MyStudy")
        zip_path = save_uploaded_zip(zip_bytes, tmp_path, session_id="s2")
        extract_dir = extract_zip_to_staging(zip_path, tmp_path, session_id="s2")

        assert extract_dir.is_dir()
        assert (extract_dir / "MyStudy" / "datasets" / "sample.csv").exists()

    def test_extract_bad_zip(self, tmp_path: Path):
        staging = tmp_path / "bad"
        staging.mkdir()
        bad_path = staging / "upload.zip"
        bad_path.write_bytes(b"THIS IS NOT A ZIP")

        with pytest.raises(zipfile.BadZipFile):
            extract_zip_to_staging(bad_path, tmp_path, session_id="bad")

    def test_extract_path_traversal(self, tmp_path: Path):
        """ZIP with path-traversal entry must be rejected."""
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../../etc/passwd", "root:x:0:0")
        zip_bytes = buf.getvalue()
        zip_path = save_uploaded_zip(zip_bytes, tmp_path, session_id="pt")

        with pytest.raises(ValueError, match="path-traversal"):
            extract_zip_to_staging(zip_path, tmp_path, session_id="pt")


# ── 1.3 Strict raw-tree validation ──────────────────────────────────────


class TestRawTreeValidation:
    def test_valid_tree(self, tmp_path: Path):
        study = _make_valid_study(tmp_path, "Good")
        # simulate extraction layout: extraction_root/StudyName/...
        extract = tmp_path / "extract"
        extract.mkdir()
        shutil.copytree(study, extract / "Good")

        result = validate_extracted_tree(extract)
        assert result.valid
        assert result.study_name == "Good"
        assert result.study_root == extract / "Good"

    def test_empty_archive(self, tmp_path: Path):
        extract = tmp_path / "empty"
        extract.mkdir()

        result = validate_extracted_tree(extract)
        assert not result.valid
        assert "empty" in result.errors[0].lower()

    def test_multiple_roots_rejected(self, tmp_path: Path):
        extract = tmp_path / "multi"
        extract.mkdir()
        (extract / "A" / "datasets").mkdir(parents=True)
        (extract / "B" / "datasets").mkdir(parents=True)

        result = validate_extracted_tree(extract)
        assert not result.valid
        assert "multiple" in result.errors[0].lower()

    def test_missing_subfolder(self, tmp_path: Path):
        extract = tmp_path / "miss"
        extract.mkdir()
        study = extract / "Partial"
        (study / "datasets").mkdir(parents=True)
        (study / "annotated_pdfs").mkdir(parents=True)
        # data_dictionary/ missing

        result = validate_extracted_tree(extract)
        assert not result.valid
        assert "data_dictionary" in result.errors[0]

    def test_trio_at_top_level_rejected(self, tmp_path: Path):
        extract = tmp_path / "flat"
        extract.mkdir()
        (extract / "datasets").mkdir()
        (extract / "annotated_pdfs").mkdir()
        (extract / "data_dictionary").mkdir()

        result = validate_extracted_tree(extract)
        assert not result.valid
        assert "study-root directory" in result.errors[0].lower()

    def test_macosx_artifact_ignored(self, tmp_path: Path):
        extract = tmp_path / "mac"
        extract.mkdir()
        _make_valid_study(extract, "Study")
        (extract / "__MACOSX").mkdir()

        result = validate_extracted_tree(extract)
        assert result.valid
        assert result.study_name == "Study"

    def test_nonexistent_dir(self, tmp_path: Path):
        result = validate_extracted_tree(tmp_path / "nope")
        assert not result.valid


# ── 1.4 Collision detection ──────────────────────────────────────────────


class TestCollisionDetection:
    def test_no_conflict(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        result = detect_conflict("NewStudy", raw)
        assert not result.has_conflict

    def test_conflict_detected(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Indo-VAP")

        result = detect_conflict("Indo-VAP", raw)
        assert result.has_conflict
        assert result.existing_study is not None
        assert result.existing_study.name == "Indo-VAP"
        assert "datasets" in result.overlapping_dirs

    def test_conflict_message(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Study")

        result = detect_conflict("Study", raw)
        assert "already exists" in result.message


# ── 1.5 Merge / skip handling ────────────────────────────────────────────


class TestMergeSkip:
    def test_skip_cleans_staging(self, tmp_path: Path):
        staging = tmp_path / "staging"
        staging.mkdir()
        (staging / "somefile.zip").write_bytes(b"test")

        result = apply_skip(staging)
        assert result.success
        assert result.action == "skipped"
        assert not staging.exists()

    def test_skip_nonexistent_staging(self, tmp_path: Path):
        result = apply_skip(tmp_path / "nope")
        assert result.success

    def test_merge_additive(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Study")

        # Staged upload has a new file in datasets/
        staged = tmp_path / "staged" / "Study"
        (staged / "datasets").mkdir(parents=True)
        (staged / "annotated_pdfs").mkdir(parents=True)
        (staged / "data_dictionary").mkdir(parents=True)
        (staged / "datasets" / "new_file.csv").write_text("x,y\n3,4\n")

        result = apply_merge(
            staged_study_root=staged,
            raw_data_dir=raw,
            study_name="Study",
            staging_dir=tmp_path / "staged",
        )

        assert result.success
        assert result.action == "merged"
        # Original file preserved
        assert (raw / "Study" / "datasets" / "sample.csv").exists()
        # New file added
        assert (raw / "Study" / "datasets" / "new_file.csv").exists()
        # Staging cleaned up
        assert not (tmp_path / "staged").exists()

    def test_merge_collision_aborts(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Study")

        # Staged upload has a file with the SAME name
        staged = tmp_path / "staged" / "Study"
        (staged / "datasets").mkdir(parents=True)
        (staged / "annotated_pdfs").mkdir(parents=True)
        (staged / "data_dictionary").mkdir(parents=True)
        (staged / "datasets" / "sample.csv").write_text("DIFFERENT,CONTENT\n")

        result = apply_merge(
            staged_study_root=staged,
            raw_data_dir=raw,
            study_name="Study",
            staging_dir=tmp_path / "staged",
        )

        assert not result.success
        assert result.action == "error"
        assert "overwritten" in result.message

    def test_merge_preserves_existing_on_collision(self, tmp_path: Path):
        """On collision, original file must not be modified."""
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Study")
        original_content = (raw / "Study" / "datasets" / "sample.csv").read_text()

        staged = tmp_path / "staged" / "Study"
        (staged / "datasets").mkdir(parents=True)
        (staged / "annotated_pdfs").mkdir(parents=True)
        (staged / "data_dictionary").mkdir(parents=True)
        (staged / "datasets" / "sample.csv").write_text("OVERWRITE?\n")

        apply_merge(staged, raw, "Study", tmp_path / "staged")

        # Original file is untouched
        assert (raw / "Study" / "datasets" / "sample.csv").read_text() == original_content


# ── 1.6 Validated handoff ────────────────────────────────────────────────


class TestValidatedHandoff:
    def test_accept_new_study(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()

        staged_root = tmp_path / "staged" / "Fresh"
        (staged_root / "datasets").mkdir(parents=True)
        (staged_root / "annotated_pdfs").mkdir(parents=True)
        (staged_root / "data_dictionary").mkdir(parents=True)
        (staged_root / "datasets" / "data.csv").write_text("col\n1\n")

        result = accept_new_study(
            staged_study_root=staged_root,
            raw_data_dir=raw,
            study_name="Fresh",
            staging_dir=tmp_path / "staged",
        )

        assert result.success
        assert result.action == "uploaded"
        assert (raw / "Fresh" / "datasets" / "data.csv").exists()
        # Staging cleaned
        assert not (tmp_path / "staged").exists()

    def test_accept_existing_fails(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Exists")

        staged = tmp_path / "staged" / "Exists"
        (staged / "datasets").mkdir(parents=True)
        (staged / "annotated_pdfs").mkdir(parents=True)
        (staged / "data_dictionary").mkdir(parents=True)

        result = accept_new_study(staged, raw, "Exists", tmp_path / "staged")
        assert not result.success
        assert "already exists" in result.message.lower()

    def test_select_default_study(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Default")

        studies = detect_valid_studies(raw)
        result = select_default_study(studies[0])
        assert result.success
        assert result.action == "default"
        assert result.study_name == "Default"


# ── run_upload_intake (integration) ──────────────────────────────────────


class TestRunUploadIntake:
    def test_valid_upload_no_conflict(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        tmp_dir = tmp_path / "session_tmp"
        tmp_dir.mkdir()

        zip_bytes = _make_study_zip("Brand-New")
        validation, conflict, staging = run_upload_intake(zip_bytes, raw, tmp_dir, session_id="t1")

        assert validation.valid
        assert validation.study_name == "Brand-New"
        assert conflict is not None
        assert not conflict.has_conflict

    def test_valid_upload_with_conflict(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        _make_valid_study(raw, "Indo-VAP")
        tmp_dir = tmp_path / "session_tmp"
        tmp_dir.mkdir()

        zip_bytes = _make_study_zip("Indo-VAP")
        validation, conflict, staging = run_upload_intake(zip_bytes, raw, tmp_dir, session_id="t2")

        assert validation.valid
        assert conflict is not None
        assert conflict.has_conflict

    def test_invalid_zip_bytes(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        tmp_dir = tmp_path / "session_tmp"
        tmp_dir.mkdir()

        validation, conflict, staging = run_upload_intake(
            b"NOT-A-ZIP", raw, tmp_dir, session_id="t3"
        )

        assert not validation.valid
        assert "not a valid ZIP" in validation.errors[0]

    def test_invalid_structure(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir()
        tmp_dir = tmp_path / "session_tmp"
        tmp_dir.mkdir()

        zip_bytes = _make_invalid_zip_missing_folder("BadStudy")
        validation, conflict, staging = run_upload_intake(zip_bytes, raw, tmp_dir, session_id="t4")

        assert not validation.valid
        assert conflict is None

    def test_no_processed_artifacts_in_data(self, tmp_path: Path):
        """Ensure no output/processed files are written inside data/."""
        raw = tmp_path / "raw"
        raw.mkdir()

        tmp_dir = tmp_path / "session_tmp"
        tmp_dir.mkdir()

        zip_bytes = _make_study_zip("Safe")
        run_upload_intake(zip_bytes, raw, tmp_dir, session_id="t5")

        # Nothing should exist in data dir except raw/ and session_tmp/
        for child in tmp_path.iterdir():
            if child.name not in ("raw", "session_tmp") and child.is_dir():
                assert child.name in ("raw", "session_tmp"), (
                    f"Unexpected directory in data area: {child.name}"
                )
