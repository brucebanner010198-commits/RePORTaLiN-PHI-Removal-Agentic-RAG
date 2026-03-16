"""Study Intake Page — Phase 1 entry point for study selection and upload.

Provides:
* Selection of an existing default study detected under ``data/raw/``
* ZIP upload with progress, extraction, strict validation, and conflict resolution
* Clean UX with a "details" toggle for verbose status messages
"""

from __future__ import annotations

import shutil
from pathlib import Path

import streamlit as st

from scripts.intake.study_validator import (
    ConflictResult,
    IntakeResult,
    ValidationResult,
    accept_new_study,
    apply_merge,
    apply_skip,
    detect_valid_studies,
    run_upload_intake,
    select_default_study,
)

# ── Paths (use config constants) ─────────────────────────────────────────
# We import lazily to stay compatible with test environments that may not
# have the full config module on sys.path.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_RAW_DATA_DIR = _PROJECT_ROOT / "data" / "raw"
_SESSION_TMP_DIR = _PROJECT_ROOT / "output" / "session_tmp"


def _raw_dir() -> Path:
    """Return the raw-data directory, preferring the ``config`` constant."""
    try:
        import config

        return Path(config.RAW_DATA_DIR)
    except Exception:
        return _RAW_DATA_DIR


def _tmp_dir() -> Path:
    """Return the session-tmp directory, preferring the ``config`` constant."""
    try:
        import config

        return Path(config.SESSION_TMP_DIR)
    except Exception:
        return _SESSION_TMP_DIR


# ── Session-state keys ───────────────────────────────────────────────────

_K_INTAKE_DONE = "intake_complete"
_K_ACTIVE_STUDY = "active_study_name"
_K_ACTIVE_PATH = "active_study_path"
_K_INTAKE_ACTION = "intake_action"

# Upload sub-flow keys
_K_VALIDATION = "_intake_validation"
_K_CONFLICT = "_intake_conflict"
_K_STAGING = "_intake_staging_dir"
_K_SHOW_DETAILS = "_intake_show_details"
_K_UPLOAD_PHASE = "_intake_upload_phase"  # "idle" | "validated" | "conflict"


def _init_intake_state():
    """Ensure all intake-related session-state keys exist."""
    defaults = {
        _K_INTAKE_DONE: False,
        _K_ACTIVE_STUDY: None,
        _K_ACTIVE_PATH: None,
        _K_INTAKE_ACTION: None,
        _K_VALIDATION: None,
        _K_CONFLICT: None,
        _K_STAGING: None,
        _K_SHOW_DETAILS: False,
        _K_UPLOAD_PHASE: "idle",
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


# ── Public entry point ───────────────────────────────────────────────────


def render_study_intake():
    """Render the study intake / source selection page."""
    _init_intake_state()

    st.title("📂 Study Intake")
    st.markdown("Select an existing study or upload a new study ZIP to get started.")

    # Already completed — show summary
    if st.session_state[_K_INTAKE_DONE]:
        _render_completed_summary()
        return

    tab_default, tab_upload = st.tabs(["📁 Use Existing Study", "📤 Upload Study ZIP"])

    with tab_default:
        _render_default_study_tab()

    with tab_upload:
        _render_upload_tab()


# ── Tab: default study selection ─────────────────────────────────────────


def _render_default_study_tab():
    raw = _raw_dir()
    studies = detect_valid_studies(raw)

    if not studies:
        st.error(
            "**No valid studies found** under `data/raw/`.\n\n"
            "A valid study must contain:\n"
            "- `datasets/`\n"
            "- `annotated_pdfs/`\n"
            "- `data_dictionary/`\n\n"
            "Upload a study ZIP using the **Upload Study ZIP** tab."
        )
        return

    st.success(f"Found **{len(studies)}** valid study(ies).")

    study_names = [s.name for s in studies]
    chosen = st.selectbox("Choose a study", study_names, key="default_study_select")

    selected = next(s for s in studies if s.name == chosen)

    with st.expander("Study details", expanded=False):
        st.markdown(f"**Path:** `{selected.path}`")
        st.markdown(f"- `datasets/` — {'✅' if selected.has_datasets else '❌'}")
        st.markdown(f"- `annotated_pdfs/` — {'✅' if selected.has_pdfs else '❌'}")
        st.markdown(f"- `data_dictionary/` — {'✅' if selected.has_dictionary else '❌'}")

    if st.button("✅ Use this study", type="primary", key="btn_use_default"):
        result = select_default_study(selected)
        _finalise(result)


# ── Tab: ZIP upload ──────────────────────────────────────────────────────


def _render_upload_tab():
    phase = st.session_state[_K_UPLOAD_PHASE]

    if phase == "idle":
        _render_upload_idle()
    elif phase == "validated":
        _render_upload_validated()
    elif phase == "conflict":
        _render_upload_conflict()


def _render_upload_idle():
    st.markdown(
        "Upload a **ZIP file** containing a study in the expected structure:\n\n"
        "```\n"
        "YourStudyName/\n"
        "  ├── datasets/\n"
        "  ├── annotated_pdfs/\n"
        "  └── data_dictionary/\n"
        "```"
    )

    uploaded = st.file_uploader(
        "Choose a ZIP file",
        type=["zip"],
        key="study_zip_upload",
        help="Only .zip files are accepted.",
    )

    if uploaded is not None:
        zip_bytes = uploaded.read()

        with st.spinner("Processing upload…"):
            # Details toggle
            show = st.checkbox("Show details", value=False, key="upload_details_toggle")

            progress = st.progress(0, text="Saving upload…")

            session_id = st.session_state.get("session_id") or "intake"
            raw = _raw_dir()
            tmp = _tmp_dir()

            progress.progress(20, text="Extracting ZIP…")

            validation, conflict, staging = run_upload_intake(
                zip_bytes, raw, tmp, session_id=session_id
            )

            progress.progress(60, text="Validating structure…")

            if show:
                if validation.valid:
                    st.info(f"✅ Study root detected: **{validation.study_name}**")
                else:
                    for err in validation.errors:
                        st.warning(err)

            if not validation.valid:
                progress.progress(100, text="Validation failed.")
                st.error("**Upload rejected.** See details above for the exact issue.")
                # Clean up staging on failure
                if staging and Path(staging).exists():
                    shutil.rmtree(staging, ignore_errors=True)
                return

            # Store results in session state
            st.session_state[_K_VALIDATION] = validation
            st.session_state[_K_CONFLICT] = conflict
            st.session_state[_K_STAGING] = str(staging) if staging else None

            if conflict and conflict.has_conflict:
                progress.progress(100, text="Conflict detected — needs resolution.")
                st.session_state[_K_UPLOAD_PHASE] = "conflict"
                st.rerun()
            else:
                progress.progress(80, text="No conflict — accepting study…")
                # Accept directly
                result = accept_new_study(
                    staged_study_root=validation.study_root,
                    raw_data_dir=raw,
                    study_name=validation.study_name,
                    staging_dir=staging,
                )
                progress.progress(100, text="Done.")
                if result.success:
                    _finalise(result)
                else:
                    st.error(result.message)


def _render_upload_validated():
    """Intermediate state — should not normally be visible; redirect."""
    st.session_state[_K_UPLOAD_PHASE] = "idle"
    st.rerun()


def _render_upload_conflict():
    """User must choose merge or skip."""
    validation: ValidationResult | None = st.session_state.get(_K_VALIDATION)
    conflict: ConflictResult | None = st.session_state.get(_K_CONFLICT)
    staging_str: str | None = st.session_state.get(_K_STAGING)

    if not validation or not conflict or not staging_str:
        st.session_state[_K_UPLOAD_PHASE] = "idle"
        st.rerun()
        return

    study_name = validation.study_name
    staging = Path(staging_str)

    st.warning(f"⚠️ A study named **{study_name}** already exists.")

    with st.expander("Conflict details"):
        st.markdown(conflict.message)
        if conflict.overlapping_dirs:
            st.markdown("**Overlapping directories:**")
            for d in conflict.overlapping_dirs:
                st.markdown(f"- `{d}/`")

    st.markdown("### How do you want to proceed?")

    col1, col2 = st.columns(2)

    with col1:
        if st.button("🔀 Merge (add new files)", key="btn_merge", use_container_width=True):
            raw = _raw_dir()
            result = apply_merge(
                staged_study_root=validation.study_root,
                raw_data_dir=raw,
                study_name=study_name,
                staging_dir=staging,
            )
            if result.success:
                _finalise(result)
            else:
                st.error(result.message)
                # Reset to idle to allow retry
                st.session_state[_K_UPLOAD_PHASE] = "idle"

    with col2:
        if st.button("⏭️ Skip (keep existing)", key="btn_skip", use_container_width=True):
            result = apply_skip(staging)
            _finalise(result)


# ── Finalise ─────────────────────────────────────────────────────────────


def _finalise(result: IntakeResult):
    """Store the intake result in session state and mark intake as complete."""
    st.session_state[_K_INTAKE_DONE] = True
    st.session_state[_K_ACTIVE_STUDY] = result.study_name
    st.session_state[_K_ACTIVE_PATH] = str(result.study_path) if result.study_path else None
    st.session_state[_K_INTAKE_ACTION] = result.action
    # Reset upload sub-flow
    st.session_state[_K_UPLOAD_PHASE] = "idle"
    st.session_state[_K_VALIDATION] = None
    st.session_state[_K_CONFLICT] = None
    st.session_state[_K_STAGING] = None

    st.success(result.message)
    st.rerun()


# ── Completed summary ────────────────────────────────────────────────────


def _render_completed_summary():
    """Show a summary of the accepted study and allow re-selection."""
    name = st.session_state.get(_K_ACTIVE_STUDY, "unknown")
    path = st.session_state.get(_K_ACTIVE_PATH, "—")
    action = st.session_state.get(_K_INTAKE_ACTION, "—")

    action_label = {
        "default": "Selected existing study",
        "uploaded": "Uploaded new study",
        "merged": "Merged into existing study",
        "skipped": "Skipped upload — kept existing",
    }.get(action, action)

    st.success(f"**Active study:** {name}")
    st.markdown(f"- **Action:** {action_label}")
    st.markdown(f"- **Path:** `{path}`")

    st.markdown("---")
    if st.button("🔄 Change study", key="btn_change_study"):
        st.session_state[_K_INTAKE_DONE] = False
        st.session_state[_K_ACTIVE_STUDY] = None
        st.session_state[_K_ACTIVE_PATH] = None
        st.session_state[_K_INTAKE_ACTION] = None
        st.rerun()
