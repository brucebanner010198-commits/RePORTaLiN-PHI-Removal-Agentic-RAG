"""Tests for Phase 4: Variable Registry Builder.

Acceptance criteria (main.instructions.md §4):
  * Registry is built deterministically from Trio JSONL fixtures.
  * Dictionary variables have in_dictionary=True with label/type populated.
  * Dataset columns have in_dataset=True.
  * PDF-mentioned variables have in_pdf=True.
  * Output is sorted by variable name.
  * Output file is valid JSONL at output/{study}/clean/variables/variables.jsonl.
  * Rich variables.json is written alongside variables.jsonl with full provenance.
  * Variables present in all three sources have all flags True.
  * Unknown/extra tokens do not pollute the registry beyond heuristic captures.
  * Rich metadata fields (description, allowed_values, notes) are present.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.variables.registry_builder import build_variable_registry

# ============================================================================
# Fixtures — minimal Trio JSONL matching golden fixture schema
# ============================================================================

_DICT_RECORDS = [
    {
        "Variable": "SUBJID",
        "Label": "Subject Identifier",
        "Type": "char",
        "Table": "Enrollment",
        "__sheet__": "Enrollment",
        "__table__": "Enrollment_table",
    },
    {
        "Variable": "AGE",
        "Label": "Age at Enrollment",
        "Type": "num",
        "Table": "Enrollment",
        "__sheet__": "Enrollment",
        "__table__": "Enrollment_table",
    },
    {
        "Variable": "SEX",
        "Label": "Sex",
        "Type": "char",
        "Table": "Enrollment",
        "__sheet__": "Enrollment",
        "__table__": "Enrollment_table",
    },
    {
        "Variable": "ENROLLDT",
        "Label": "Enrollment Date",
        "Type": "date",
        "Table": "Enrollment",
        "__sheet__": "Enrollment",
        "__table__": "Enrollment_table",
    },
    {
        "Variable": "SITE",
        "Label": "Study Site",
        "Type": "char",
        "Table": "Enrollment",
        "__sheet__": "Enrollment",
        "__table__": "Enrollment_table",
    },
]

_DATASET_RECORDS = [
    {
        "SUBJID": "SUBJ-001",
        "AGE": 45,
        "SEX": "M",
        "ENROLLDT": "2024-01-15",
        "SITE": "Site_A",
        "source_file": "test_enrollment.xlsx",
    },
    {
        "SUBJID": "SUBJ-002",
        "AGE": 62,
        "SEX": "F",
        "ENROLLDT": "2024-02-20",
        "SITE": "Site_B",
        "source_file": "test_enrollment.xlsx",
    },
]

_PDF_TEXT = (
    "CRF-ENR: Enrollment Form\n"
    "Section: Demographics\n"
    "SUBJID: Subject Identifier (text, required)\n"
    "AGE: Age at enrollment in years (numeric, required)\n"
    "SEX: Sex of subject Male / Female (coded, required)\n"
    "Section: Study Information\n"
    "ENROLLDT: Date of enrollment (date, required)\n"
    "SITE: Study site identifier (text, required)"
)

_PDF_RECORDS = [
    {
        "source": "CRF-ENR_Enrollment.pdf",
        "text": _PDF_TEXT,
        "metadata": {"source_type": "pdf"},
    },
]


@pytest.fixture()
def trio_dirs(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Create minimal Trio JSONL directories matching golden fixture schema."""
    dict_dir = tmp_path / "dictionary" / "Enrollment"
    dict_dir.mkdir(parents=True)
    (dict_dir / "Enrollment_table.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _DICT_RECORDS) + "\n",
        encoding="utf-8",
    )

    dataset_dir = tmp_path / "dataset"
    dataset_dir.mkdir(parents=True)
    (dataset_dir / "test_enrollment.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _DATASET_RECORDS) + "\n",
        encoding="utf-8",
    )

    pdf_dir = tmp_path / "pdf"
    pdf_dir.mkdir(parents=True)
    (pdf_dir / "CRF-ENR_Enrollment.jsonl").write_text(
        "\n".join(json.dumps(r) for r in _PDF_RECORDS) + "\n",
        encoding="utf-8",
    )

    output_dir = tmp_path / "variables"
    return dict_dir.parent, dataset_dir, pdf_dir, output_dir


@pytest.fixture()
def registry(trio_dirs: tuple[Path, Path, Path, Path]) -> list[dict]:
    """Build and return the variable registry."""
    dict_dir, dataset_dir, pdf_dir, output_dir = trio_dirs
    return build_variable_registry(
        dict_dir, dataset_dir, pdf_dir, output_dir, study_name="TestStudy"
    )


# ============================================================================
# Core acceptance tests
# ============================================================================


class TestRegistryBuilder:
    """Phase 4 acceptance tests for the variable registry."""

    def test_output_file_exists(
        self, trio_dirs: tuple[Path, Path, Path, Path], registry: list[dict]
    ) -> None:
        """variables.jsonl is created in output_dir."""
        _, _, _, output_dir = trio_dirs
        out = output_dir / "variables.jsonl"
        assert out.exists(), "variables.jsonl was not created"
        lines = [line for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(lines) == len(registry)

    def test_output_is_valid_jsonl(
        self, trio_dirs: tuple[Path, Path, Path, Path], registry: list[dict]
    ) -> None:
        """Every line in variables.jsonl is valid JSON."""
        _, _, _, output_dir = trio_dirs
        for line in (output_dir / "variables.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                json.loads(line)  # raises on invalid JSON

    def test_sorted_by_variable_name(self, registry: list[dict]) -> None:
        """Registry is sorted alphabetically by variable name."""
        names = [r["variable"] for r in registry]
        assert names == sorted(names), f"Registry not sorted: {names}"

    def test_dictionary_variables_have_labels(self, registry: list[dict]) -> None:
        """Variables from dictionary have in_dictionary=True and non-empty label."""
        dict_vars = {r["variable"]: r for r in registry if r["in_dictionary"]}
        for var_name in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
            assert var_name in dict_vars, f"{var_name} missing from dictionary entries"
            assert dict_vars[var_name]["label"], f"{var_name} has empty label"
            assert dict_vars[var_name]["type"], f"{var_name} has empty type"

    def test_dataset_columns_flagged(self, registry: list[dict]) -> None:
        """All dataset column names have in_dataset=True."""
        ds_vars = {r["variable"] for r in registry if r["in_dataset"]}
        for col in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
            assert col in ds_vars, f"Dataset column {col} missing in_dataset flag"

    def test_pdf_mentions_flagged(self, registry: list[dict]) -> None:
        """Variables mentioned in PDF text have in_pdf=True."""
        pdf_vars = {r["variable"] for r in registry if r["in_pdf"]}
        for var in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
            assert var in pdf_vars, f"PDF-mentioned {var} missing in_pdf flag"

    def test_core_variables_all_three_flags(self, registry: list[dict]) -> None:
        """Core Enrollment variables appear in all three sources."""
        by_name = {r["variable"]: r for r in registry}
        for var in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
            r = by_name[var]
            assert r["in_dictionary"], f"{var} missing in_dictionary"
            assert r["in_dataset"], f"{var} missing in_dataset"
            assert r["in_pdf"], f"{var} missing in_pdf"

    def test_deterministic_output(self, trio_dirs: tuple[Path, Path, Path, Path]) -> None:
        """Two runs produce identical output."""
        dict_dir, dataset_dir, pdf_dir, output_dir = trio_dirs
        run1 = build_variable_registry(dict_dir, dataset_dir, pdf_dir, output_dir)
        out2 = output_dir.parent / "variables2"
        run2 = build_variable_registry(dict_dir, dataset_dir, pdf_dir, out2)
        assert run1 == run2

    def test_source_file_excluded_from_columns(self, registry: list[dict]) -> None:
        """Metadata key 'source_file' must not appear as a variable."""
        names = {r["variable"] for r in registry}
        assert "source_file" not in names

    def test_schema_completeness(self, registry: list[dict]) -> None:
        """Every registry record has all required fields."""
        required = {
            "variable",
            "label",
            "type",
            "table",
            "in_dictionary",
            "in_dataset",
            "in_pdf",
            "description",
            "allowed_values",
            "notes",
        }
        for r in registry:
            missing = required - set(r.keys())
            assert not missing, f"Record {r.get('variable', '?')} missing keys: {missing}"

    def test_rich_metadata_from_dictionary(self, registry: list[dict]) -> None:
        """Dictionary variables have description populated from label."""
        by_name = {r["variable"]: r for r in registry}
        assert by_name["AGE"]["description"] == "Age at Enrollment"
        assert by_name["SUBJID"]["description"] == "Subject Identifier"

    def test_rich_metadata_notes_contain_type(self, registry: list[dict]) -> None:
        """Notes should include type information from the dictionary."""
        by_name = {r["variable"]: r for r in registry}
        assert "Type: num" in (by_name["AGE"]["notes"] or "")
        assert "Type: char" in (by_name["SEX"]["notes"] or "")
        assert "Type: date" in (by_name["ENROLLDT"]["notes"] or "")

    def test_sex_allowed_values_from_pdf(self, registry: list[dict]) -> None:
        """SEX field should pick up Male/Female from PDF text."""
        by_name = {r["variable"]: r for r in registry}
        assert by_name["SEX"]["allowed_values"] == ["Male", "Female"]

    def test_no_form_schema_files_generated(
        self, trio_dirs: tuple[Path, Path, Path, Path], registry: list[dict]
    ) -> None:
        """No separate .schema.json files should be created — they are intermediate only."""
        _, _, _, output_dir = trio_dirs
        schema_files = list(output_dir.rglob("*.schema.json"))
        assert schema_files == [], f"Form schema files should not be persisted: {schema_files}"

    def test_output_json_file_exists(
        self, trio_dirs: tuple[Path, Path, Path, Path], registry: list[dict]
    ) -> None:
        """variables.json is created in output_dir alongside variables.jsonl."""
        _, _, _, output_dir = trio_dirs
        out_json = output_dir / "variables.json"
        assert out_json.exists(), "variables.json was not created"
        data = json.loads(out_json.read_text(encoding="utf-8"))
        assert isinstance(data, dict), "variables.json root must be a JSON object"

    def test_output_json_has_required_top_level_keys(
        self, trio_dirs: tuple[Path, Path, Path, Path], registry: list[dict]
    ) -> None:
        """variables.json has study_name, total_variables, provenance_summary, variables."""
        _, _, _, output_dir = trio_dirs
        data = json.loads((output_dir / "variables.json").read_text(encoding="utf-8"))
        for key in ("study_name", "total_variables", "provenance_summary", "description", "variables"):
            assert key in data, f"Top-level key {key!r} missing from variables.json"

    def test_output_json_study_name(
        self, trio_dirs: tuple[Path, Path, Path, Path], registry: list[dict]
    ) -> None:
        """variables.json carries the study_name from the builder call."""
        _, _, _, output_dir = trio_dirs
        data = json.loads((output_dir / "variables.json").read_text(encoding="utf-8"))
        assert data["study_name"] == "TestStudy"

    def test_output_json_total_variables_matches_registry(
        self, trio_dirs: tuple[Path, Path, Path, Path], registry: list[dict]
    ) -> None:
        """total_variables in variables.json matches the number of registry entries."""
        _, _, _, output_dir = trio_dirs
        data = json.loads((output_dir / "variables.json").read_text(encoding="utf-8"))
        assert data["total_variables"] == len(registry)

    def test_output_json_provenance_summary(
        self, trio_dirs: tuple[Path, Path, Path, Path], registry: list[dict]
    ) -> None:
        """provenance_summary has expected provenance combination keys."""
        _, _, _, output_dir = trio_dirs
        data = json.loads((output_dir / "variables.json").read_text(encoding="utf-8"))
        ps = data["provenance_summary"]
        for key in (
            "in_all_three_sources",
            "dictionary_only",
            "dataset_only",
            "pdf_only",
            "dictionary_and_dataset",
            "dictionary_and_pdf",
            "dataset_and_pdf",
        ):
            assert key in ps, f"Provenance key {key!r} missing"
            assert isinstance(ps[key], int), f"Provenance key {key!r} should be int"

    def test_output_json_variable_entries_have_source_block(
        self, trio_dirs: tuple[Path, Path, Path, Path], registry: list[dict]
    ) -> None:
        """Each variable in variables.json has a source block with provenance."""
        _, _, _, output_dir = trio_dirs
        data = json.loads((output_dir / "variables.json").read_text(encoding="utf-8"))
        for var_name, var_data in data["variables"].items():
            assert "source" in var_data, f"{var_name} missing 'source' block"
            src = var_data["source"]
            for flag in ("in_dictionary", "in_dataset", "in_pdf", "provenance"):
                assert flag in src, f"{var_name}.source missing {flag!r}"

    def test_output_json_core_variables_provenance_all(
        self, trio_dirs: tuple[Path, Path, Path, Path], registry: list[dict]
    ) -> None:
        """Core variables present in all three sources have provenance='all_trio_sources'."""
        _, _, _, output_dir = trio_dirs
        data = json.loads((output_dir / "variables.json").read_text(encoding="utf-8"))
        for var in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
            src = data["variables"][var]["source"]
            assert src["provenance"] == "all_trio_sources", (
                f"{var} should be all_trio_sources, got {src['provenance']}"
            )

    # ...existing code...


# ============================================================================
# Edge cases
# ============================================================================


class TestRegistryEdgeCases:
    """Edge-case and robustness tests."""

    def test_empty_sources(self, tmp_path: Path) -> None:
        """Empty Trio directories produce an empty registry."""
        d, ds, pdf, out = (tmp_path / x for x in ("dict", "dataset", "pdf", "out"))
        for p in (d, ds, pdf):
            p.mkdir(parents=True)
        result = build_variable_registry(d, ds, pdf, out)
        assert result == []
        assert (out / "variables.jsonl").exists()

    def test_dictionary_only(self, tmp_path: Path) -> None:
        """Registry works with dictionary-only input."""
        d = tmp_path / "dict"
        d.mkdir()
        (d / "vars.jsonl").write_text(
            json.dumps({"Variable": "BPDIA", "Label": "Diastolic BP", "Type": "num"}) + "\n",
            encoding="utf-8",
        )
        ds = tmp_path / "ds"
        ds.mkdir()
        pdf = tmp_path / "pdf"
        pdf.mkdir()
        out = tmp_path / "out"
        result = build_variable_registry(d, ds, pdf, out)
        assert len(result) == 1
        assert result[0]["variable"] == "BPDIA"
        assert result[0]["in_dictionary"] is True
        assert result[0]["in_dataset"] is False
        assert result[0]["in_pdf"] is False
        assert result[0]["description"] == "Diastolic BP"
        assert "Type: num" in (result[0]["notes"] or "")

    def test_malformed_jsonl_lines_skipped(self, tmp_path: Path) -> None:
        """Malformed JSONL lines raise VariableRegistryBuilderError."""
        d = tmp_path / "dict"
        d.mkdir()
        (d / "vars.jsonl").write_text(
            "NOT VALID JSON\n"
            + json.dumps({"Variable": "HR", "Label": "Heart Rate", "Type": "num"})
            + "\n",
            encoding="utf-8",
        )
        ds = tmp_path / "ds"
        ds.mkdir()
        pdf = tmp_path / "pdf"
        pdf.mkdir()
        out = tmp_path / "out"
        from scripts.variables.registry_builder import VariableRegistryBuilderError

        with pytest.raises(VariableRegistryBuilderError):
            build_variable_registry(d, ds, pdf, out)

    def test_empty_sources_json_output(self, tmp_path: Path) -> None:
        """Empty Trio directories produce an empty variables.json."""
        d, ds, pdf, out = (tmp_path / x for x in ("dict", "dataset", "pdf", "out"))
        for p in (d, ds, pdf):
            p.mkdir(parents=True)
        build_variable_registry(d, ds, pdf, out)
        assert (out / "variables.json").exists()
        data = json.loads((out / "variables.json").read_text(encoding="utf-8"))
        assert data["total_variables"] == 0
        assert data["variables"] == {}

    def test_dictionary_only_json_provenance(self, tmp_path: Path) -> None:
        """Dictionary-only variables have provenance='dictionary_only'."""
        d = tmp_path / "dict"
        d.mkdir()
        (d / "vars.jsonl").write_text(
            json.dumps({"Variable": "BPDIA", "Label": "Diastolic BP", "Type": "num"}) + "\n",
            encoding="utf-8",
        )
        ds = tmp_path / "ds"
        ds.mkdir()
        pdf = tmp_path / "pdf"
        pdf.mkdir()
        out = tmp_path / "out"
        build_variable_registry(d, ds, pdf, out, study_name="BP_Study")
        data = json.loads((out / "variables.json").read_text(encoding="utf-8"))
        assert data["study_name"] == "BP_Study"
        assert data["variables"]["BPDIA"]["source"]["provenance"] == "dictionary_only"
        assert data["variables"]["BPDIA"]["source"]["in_dictionary"] is True
        assert data["variables"]["BPDIA"]["source"]["in_dataset"] is False
        assert data["variables"]["BPDIA"]["source"]["in_pdf"] is False

    def test_golden_fixtures(self) -> None:
        """Run registry builder against actual golden fixture files."""
        fixtures = Path(__file__).resolve().parent.parent / "fixtures" / "golden"
        dict_dir = fixtures / "dictionary"
        dataset_dir = fixtures / "excel" / "cleaned"
        pdf_dir = fixtures / "pdf" / "original"

        if not dict_dir.exists():
            pytest.skip("Golden fixtures not available")

        import tempfile

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            result = build_variable_registry(
                dict_dir, dataset_dir, pdf_dir, out, study_name="GoldenStudy"
            )

            # Must have at least the 5 core Enrollment variables
            names = {r["variable"] for r in result}
            for v in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
                assert v in names, f"Golden fixture variable {v} missing from registry"

            # All 5 should be in dictionary
            by_name = {r["variable"]: r for r in result}
            for v in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
                assert by_name[v]["in_dictionary"], f"{v} not flagged in_dictionary from golden"

            # Rich metadata should be populated for dictionary vars with labels
            for v in ("SUBJID", "AGE", "SEX", "ENROLLDT", "SITE"):
                rec = by_name[v]
                # description comes from Label — all 5 have Label in golden
                assert rec["description"], f"{v} missing description from golden"
                # notes comes from Type — all 5 have Type in golden
                assert rec["notes"], f"{v} missing notes from golden"
                # All rich metadata keys must exist
                assert "allowed_values" in rec, f"{v} missing allowed_values key"

            # Validate variables.json was also produced
            json_out = out / "variables.json"
            assert json_out.exists(), "variables.json not created for golden fixtures"
            data = json.loads(json_out.read_text(encoding="utf-8"))
            assert data["study_name"] == "GoldenStudy"
            assert data["total_variables"] == len(result)
            assert "SUBJID" in data["variables"]
