"""Study intake engine — detection, ZIP validation, conflict handling, and handoff.

This module implements the Phase 1 study intake pipeline:

1. **Default study detection** — enumerate valid studies under ``data/raw/``
2. **ZIP upload intake** — save and extract uploads into ``output/session_tmp/``
3. **Strict raw-tree validation** — enforce the Trio folder contract
4. **Collision detection** — compare uploaded study against existing studies
5. **Merge / skip handling** — safe resolution of conflicts
6. **Validated handoff** — produce one authoritative study identifier

Architecture invariants
-----------------------
* Raw data lives exclusively under ``data/raw/{STUDY}/``
* Temporary intake staging uses ``output/session_tmp/``
* No processed artifacts are written into ``data/``
"""

from __future__ import annotations

import logging
import shutil
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

logger = logging.getLogger("reportalin.intake")

# ── Expected raw-tree sub-folders ─────────────────────────────────────────

REQUIRED_SUBFOLDERS: tuple[str, ...] = ("datasets", "annotated_pdfs", "data_dictionary")
"""Every valid study root must contain each of these directories."""


# ── Data classes ──────────────────────────────────────────────────────────


@dataclass
class StudyInfo:
    """Represents a validated study in ``data/raw/``."""

    name: str
    path: Path
    has_datasets: bool = False
    has_pdfs: bool = False
    has_dictionary: bool = False

    @property
    def is_valid(self) -> bool:
        return self.has_datasets and self.has_pdfs and self.has_dictionary


@dataclass
class ValidationResult:
    """Outcome of validating an extracted ZIP tree."""

    valid: bool
    study_name: str | None = None
    study_root: Path | None = None
    errors: list[str] = field(default_factory=list)


@dataclass
class ConflictResult:
    """Outcome of collision detection between uploaded and existing study."""

    has_conflict: bool
    existing_study: StudyInfo | None = None
    overlapping_dirs: list[str] = field(default_factory=list)
    message: str = ""


@dataclass
class IntakeResult:
    """Final outcome of the intake pipeline."""

    success: bool
    study_name: str | None = None
    study_path: Path | None = None
    action: Literal["default", "uploaded", "merged", "skipped", "error"] = "error"
    message: str = ""


# ── 1.1  Default study detection ─────────────────────────────────────────


def detect_valid_studies(raw_data_dir: str | Path) -> list[StudyInfo]:
    """Return all valid studies under *raw_data_dir*.

    A study is valid when its directory contains **all** of:
    ``datasets/``, ``annotated_pdfs/``, ``data_dictionary/``.

    Parameters
    ----------
    raw_data_dir:
        Absolute path to ``data/raw/``.

    Returns
    -------
    list[StudyInfo]
        Sorted alphabetically by study name.  May be empty.
    """
    raw = Path(raw_data_dir)
    if not raw.is_dir():
        return []

    exclude = {".backup", ".DS_Store", "output", "__pycache__"}
    studies: list[StudyInfo] = []

    for entry in sorted(raw.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name.startswith(".") or entry.name in exclude:
            continue

        info = StudyInfo(
            name=entry.name,
            path=entry,
            has_datasets=(entry / "datasets").is_dir(),
            has_pdfs=(entry / "annotated_pdfs").is_dir(),
            has_dictionary=(entry / "data_dictionary").is_dir(),
        )
        if info.is_valid:
            studies.append(info)

    return studies


def get_default_study(raw_data_dir: str | Path) -> StudyInfo | None:
    """Return the first valid study (alphabetically), or ``None``."""
    studies = detect_valid_studies(raw_data_dir)
    return studies[0] if studies else None


# ── 1.2  ZIP upload intake ───────────────────────────────────────────────


def save_uploaded_zip(
    zip_bytes: bytes,
    session_tmp_dir: str | Path,
    *,
    session_id: str | None = None,
) -> Path:
    """Persist *zip_bytes* to a unique staging directory.

    The ZIP file is saved (not yet extracted) under::

        output/session_tmp/{session_id}/upload.zip

    Returns the path to the saved ZIP file.
    """
    session_id = session_id or uuid.uuid4().hex[:12]
    staging = Path(session_tmp_dir) / session_id
    staging.mkdir(parents=True, exist_ok=True)

    zip_path = staging / "upload.zip"
    zip_path.write_bytes(zip_bytes)
    logger.info("Saved uploaded ZIP (%d bytes) → %s", len(zip_bytes), zip_path)
    return zip_path


def extract_zip_to_staging(
    zip_path: str | Path,
    session_tmp_dir: str | Path,
    *,
    session_id: str | None = None,
) -> Path:
    """Extract a ZIP archive into a unique staging directory.

    Extraction target::

        output/session_tmp/{session_id}/extracted/

    Returns the extraction root directory.

    Raises
    ------
    zipfile.BadZipFile
        If the file is not a valid ZIP archive.
    ValueError
        If the ZIP contains path-traversal entries.
    """
    zip_path = Path(zip_path)
    session_id = session_id or uuid.uuid4().hex[:12]
    extract_dir = Path(session_tmp_dir) / session_id / "extracted"
    extract_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        # Security: reject path-traversal entries
        for member in zf.namelist():
            resolved = (extract_dir / member).resolve()
            if not str(resolved).startswith(str(extract_dir.resolve())):
                raise ValueError(f"ZIP contains a path-traversal entry: {member!r}")
        zf.extractall(extract_dir)

    logger.info("Extracted ZIP → %s", extract_dir)
    return extract_dir


# ── 1.3  Strict raw-tree validation ─────────────────────────────────────


def validate_extracted_tree(extract_dir: str | Path) -> ValidationResult:
    """Validate the extracted ZIP contents against the expected Trio structure.

    Expected layout inside the extraction directory::

        {STUDY_NAME}/
            datasets/
            annotated_pdfs/
            data_dictionary/

    The function tolerates:
    * A single study root at the top level
    * __MACOSX or .DS_Store artifacts (ignored)

    It rejects:
    * Empty archives
    * Archives with multiple study roots
    * Archives missing any of the three required subdirectories
    * Archives where the Trio folders sit at the top level without a study root
    """
    root = Path(extract_dir)
    if not root.is_dir():
        return ValidationResult(valid=False, errors=["Extraction directory does not exist."])

    # Filter out OS artifacts
    ignore = {"__MACOSX", ".DS_Store", "._.DS_Store"}
    top_entries = [
        e for e in root.iterdir() if e.name not in ignore and not e.name.startswith("._")
    ]

    if not top_entries:
        return ValidationResult(valid=False, errors=["The ZIP archive is empty."])

    # ── Case A: single directory at top level → candidate study root ──
    top_dirs = [e for e in top_entries if e.is_dir()]

    # If the required folders sit at top-level directly (no study-root wrapper)
    top_dir_names = {d.name for d in top_dirs}
    if top_dir_names >= set(REQUIRED_SUBFOLDERS):
        # Trio folders are at root level — we'll use directory name as study
        # This is ambiguous; derive name from the ZIP or reject
        return ValidationResult(
            valid=False,
            errors=[
                "The study folders (datasets/, annotated_pdfs/, data_dictionary/) "
                "were found at the top level of the ZIP, but a study-root directory "
                "is required.  Expected structure:\n\n"
                "  YourStudyName/\n"
                "    ├── datasets/\n"
                "    ├── annotated_pdfs/\n"
                "    └── data_dictionary/\n\n"
                "Please wrap the three folders inside a single study directory and re-upload."
            ],
        )

    if len(top_dirs) == 0:
        return ValidationResult(
            valid=False,
            errors=["The ZIP does not contain any directories.  Expected a study root folder."],
        )

    if len(top_dirs) > 1:
        names = ", ".join(sorted(d.name for d in top_dirs))
        return ValidationResult(
            valid=False,
            errors=[
                f"The ZIP contains multiple top-level directories ({names}).  "
                "Only one study root is allowed per upload."
            ],
        )

    study_root = top_dirs[0]
    study_name = study_root.name

    # Check required sub-folders inside the study root
    missing = []
    for sub in REQUIRED_SUBFOLDERS:
        if not (study_root / sub).is_dir():
            missing.append(sub)

    if missing:
        missing_str = ", ".join(f"{s}/" for s in missing)
        return ValidationResult(
            valid=False,
            study_name=study_name,
            study_root=study_root,
            errors=[
                f"The study '{study_name}' is missing required folders: {missing_str}.\n\n"
                "Expected structure:\n"
                f"  {study_name}/\n"
                "    ├── datasets/\n"
                "    ├── annotated_pdfs/\n"
                "    └── data_dictionary/"
            ],
        )

    return ValidationResult(valid=True, study_name=study_name, study_root=study_root)


# ── 1.4  Existing study collision detection ──────────────────────────────


def detect_conflict(
    study_name: str,
    raw_data_dir: str | Path,
) -> ConflictResult:
    """Check whether *study_name* collides with an existing study.

    Compares:
    * study name (case-sensitive directory match)
    * presence of overlapping key sub-directories

    Returns a :class:`ConflictResult` describing the overlap.
    """
    existing_path = Path(raw_data_dir) / study_name
    if not existing_path.is_dir():
        return ConflictResult(has_conflict=False, message="No existing study with this name.")

    # Build StudyInfo for the existing study
    existing = StudyInfo(
        name=study_name,
        path=existing_path,
        has_datasets=(existing_path / "datasets").is_dir(),
        has_pdfs=(existing_path / "annotated_pdfs").is_dir(),
        has_dictionary=(existing_path / "data_dictionary").is_dir(),
    )

    overlapping = [sub for sub in REQUIRED_SUBFOLDERS if (existing_path / sub).is_dir()]

    return ConflictResult(
        has_conflict=True,
        existing_study=existing,
        overlapping_dirs=overlapping,
        message=(
            f"A study named '{study_name}' already exists under data/raw/.  "
            f"Overlapping directories: {', '.join(overlapping) or 'none'}."
        ),
    )


# ── 1.5  Merge / skip handling ──────────────────────────────────────────


def apply_skip(
    staging_dir: str | Path,
) -> IntakeResult:
    """Skip the uploaded study — clean up staging and return no-op."""
    staging = Path(staging_dir)
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
        logger.info("Skip: cleaned up staging directory %s", staging)

    return IntakeResult(
        success=True,
        action="skipped",
        message="Upload skipped. The existing study was preserved unchanged.",
    )


def apply_merge(
    staged_study_root: str | Path,
    raw_data_dir: str | Path,
    study_name: str,
    staging_dir: str | Path,
) -> IntakeResult:
    """Merge uploaded study into the existing raw location.

    Merge rules (conservative):
    * For each of the three required sub-folders, copy new files into the
      existing folder.  Existing files with the same name are **not**
      overwritten — the merge is additive only.
    * If any file collision is detected the merge is aborted and an error
      is surfaced rather than silently overwriting.

    After a successful merge the staging directory is cleaned up.
    """
    src = Path(staged_study_root)
    dest = Path(raw_data_dir) / study_name
    staging = Path(staging_dir)

    collisions: list[str] = []

    for sub in REQUIRED_SUBFOLDERS:
        src_sub = src / sub
        dest_sub = dest / sub
        if not src_sub.is_dir():
            continue
        dest_sub.mkdir(parents=True, exist_ok=True)

        for src_file in src_sub.rglob("*"):
            if not src_file.is_file():
                continue
            rel = src_file.relative_to(src_sub)
            dest_file = dest_sub / rel
            if dest_file.exists():
                collisions.append(f"{sub}/{rel}")

    if collisions:
        collision_list = "\n  ".join(collisions[:20])
        extra = f"\n  … and {len(collisions) - 20} more" if len(collisions) > 20 else ""
        return IntakeResult(
            success=False,
            study_name=study_name,
            study_path=dest,
            action="error",
            message=(
                f"Merge aborted — {len(collisions)} file(s) would be overwritten:\n"
                f"  {collision_list}{extra}\n\n"
                "To proceed, either rename conflicting files in the upload "
                "or choose 'Skip' to keep the existing study."
            ),
        )

    # No collisions — perform additive merge
    for sub in REQUIRED_SUBFOLDERS:
        src_sub = src / sub
        dest_sub = dest / sub
        if not src_sub.is_dir():
            continue
        dest_sub.mkdir(parents=True, exist_ok=True)

        for src_file in src_sub.rglob("*"):
            if src_file.is_file():
                rel = src_file.relative_to(src_sub)
                dest_file = dest_sub / rel
                dest_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dest_file)

    # Clean up staging
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)

    logger.info("Merge complete for study '%s'", study_name)
    return IntakeResult(
        success=True,
        study_name=study_name,
        study_path=dest,
        action="merged",
        message=f"Study '{study_name}' merged successfully into data/raw/{study_name}/.",
    )


# ── 1.6  Final validated handoff (new upload, no conflict) ───────────────


def accept_new_study(
    staged_study_root: str | Path,
    raw_data_dir: str | Path,
    study_name: str,
    staging_dir: str | Path,
) -> IntakeResult:
    """Move a validated uploaded study into its final ``data/raw/`` location.

    This is used when there is **no** existing study with the same name.
    After a successful move the staging directory is cleaned up.
    """
    src = Path(staged_study_root)
    dest = Path(raw_data_dir) / study_name

    if dest.exists():
        return IntakeResult(
            success=False,
            study_name=study_name,
            action="error",
            message=f"Destination already exists: {dest}. Use merge flow instead.",
        )

    shutil.copytree(src, dest)

    # Clean up staging
    staging = Path(staging_dir)
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)

    logger.info("Accepted new study '%s' → %s", study_name, dest)
    return IntakeResult(
        success=True,
        study_name=study_name,
        study_path=dest,
        action="uploaded",
        message=f"Study '{study_name}' accepted and stored in data/raw/{study_name}/.",
    )


def select_default_study(study: StudyInfo) -> IntakeResult:
    """Select an already-existing default study for the pipeline."""
    return IntakeResult(
        success=True,
        study_name=study.name,
        study_path=study.path,
        action="default",
        message=f"Using existing study '{study.name}'.",
    )


# ── Convenience: full upload pipeline ────────────────────────────────────


def run_upload_intake(
    zip_bytes: bytes,
    raw_data_dir: str | Path,
    session_tmp_dir: str | Path,
    session_id: str | None = None,
) -> tuple[ValidationResult, ConflictResult | None, Path | None]:
    """Execute phases 1.2 → 1.4 in one call.

    Returns
    -------
    (validation, conflict_or_none, staging_dir_or_none)
        *staging_dir* is the session-specific temp directory that must be
        cleaned up after the user's merge/skip decision.
    """
    sid = session_id or uuid.uuid4().hex[:12]
    staging = Path(session_tmp_dir) / sid

    # 1.2 — save & extract
    zip_path = save_uploaded_zip(zip_bytes, session_tmp_dir, session_id=sid)
    try:
        extract_dir = extract_zip_to_staging(zip_path, session_tmp_dir, session_id=sid)
    except zipfile.BadZipFile:
        return (
            ValidationResult(valid=False, errors=["The uploaded file is not a valid ZIP archive."]),
            None,
            staging,
        )
    except ValueError as exc:
        return (
            ValidationResult(valid=False, errors=[str(exc)]),
            None,
            staging,
        )

    # 1.3 — validate
    validation = validate_extracted_tree(extract_dir)
    if not validation.valid:
        return validation, None, staging

    # 1.4 — conflict detection
    conflict = detect_conflict(validation.study_name, raw_data_dir)  # type: ignore[arg-type]
    return validation, conflict, staging
