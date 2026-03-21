"""Tests for humanized chunking in clean_chunker.py.

Covers the three retrieval-quality fixes:
  Fix 1: _record_to_natural_language produces readable text
  Fix 2: generate_form_summary_chunks creates structural chunks
  Fix 3: load_field_map_from_dictionary loads labels from dictionary JSONL
"""

from __future__ import annotations

import json

import pytest

# ---------------------------------------------------------------------------
# Fix 1: _record_to_natural_language
# ---------------------------------------------------------------------------


class TestRecordToNaturalLanguage:
    """_record_to_natural_language should produce human-readable text."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from scripts.vector_db.clean_chunker import _record_to_natural_language

        self.fn = _record_to_natural_language

    def test_empty_record_returns_empty(self):
        assert self.fn({}) == ""

    def test_basic_humanization_with_hardcoded_map(self):
        record = {"SUBJID": "PAT-001", "RE_TBDIAG": 1, "RE_CXR": 0}
        text = self.fn(record)
        assert "Patient PAT-001" in text
        assert "TB diagnosis at recontact" in text
        assert "Chest X-ray done" in text
        # Raw field codes should NOT appear as labels
        assert "RE_TBDIAG:" not in text
        assert "RE_CXR:" not in text

    def test_prefix_stripping_for_unknown_fields(self):
        """Fields not in _FIELD_MAP should still have prefixes stripped."""
        record = {"HC_NEWFIELD": "value1"}
        text = self.fn(record)
        assert "Newfield" in text
        assert "HC_NEWFIELD:" not in text

    def test_skips_internal_metadata_keys(self):
        record = {
            "SUBJID": "PAT-001",
            "__sheet__": "Sheet1",
            "__table__": "Table1",
            "__source_file__": "file.xlsx",
            "source_file": "data.xlsx",
            "_provenance": "something",
            "RE_CXR": 1,
        }
        text = self.fn(record)
        assert "Sheet1" not in text
        assert "Table1" not in text
        assert "data.xlsx" not in text
        assert "Chest X-ray done" in text

    def test_skips_none_and_empty_values(self):
        record = {"SUBJID": "PAT-001", "RE_CXR": None, "RE_TBDIAG": ""}
        text = self.fn(record)
        assert "Patient PAT-001" in text
        assert "Chest X-ray" not in text
        assert "TB diagnosis" not in text

    def test_custom_field_map_override(self):
        """Extended field_map should be used for fields not in _FIELD_MAP."""
        record = {"CUSTOM_FIELD": "hello"}
        custom_map = {"CUSTOM_FIELD": "My Custom Label"}
        text = self.fn(record, field_map=custom_map)
        assert "My Custom Label: hello" in text

    def test_float_formatting(self):
        record = {"RE_SIGN": 2.62}
        text = self.fn(record)
        assert "2.62" in text

    def test_bool_formatting(self):
        record = {"TB_FEVER": True}
        text = self.fn(record)
        assert "Yes" in text

    def test_dict_value_flattened(self):
        record = {"nested": {"a": 1, "b": 2}}
        text = self.fn(record)
        assert "a: 1" in text
        assert "b: 2" in text

    def test_list_value_joined(self):
        record = {"items": ["x", "y", "z"]}
        text = self.fn(record)
        assert "x, y, z" in text

    def test_long_string_truncated(self):
        record = {"big_field": "A" * 600}
        text = self.fn(record)
        assert "..." in text
        # Should be truncated to ~500 chars
        assert len(text) < 600


# ---------------------------------------------------------------------------
# Fix 3: load_field_map_from_dictionary
# ---------------------------------------------------------------------------


class TestLoadFieldMapFromDictionary:
    """load_field_map_from_dictionary should parse dictionary JSONL."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from scripts.vector_db.clean_chunker import (
            _FIELD_MAP,
            load_field_map_from_dictionary,
        )

        self.fn = load_field_map_from_dictionary
        self.hardcoded_map = _FIELD_MAP

    def test_missing_dir_returns_hardcoded_only(self, tmp_path):
        result = self.fn(tmp_path / "nonexistent")
        # Should contain at least the hardcoded entries
        for key in self.hardcoded_map:
            assert key in result
            assert result[key] == self.hardcoded_map[key]

    def test_loads_from_dictionary_jsonl(self, tmp_path):
        """Should extract Question Short Name → Question mappings."""
        sub = tmp_path / "tblTest"
        sub.mkdir()
        records = [
            {
                "Question Short Name (Databank Fieldname)": "MY_VAR",
                "Question": "My custom variable",
                "Type": "text",
            },
            {
                "Question Short Name (Databank Fieldname)": "OTHER_VAR",
                "Question": "Another variable",
                "Type": "integer",
            },
        ]
        jsonl_file = sub / "test_table.jsonl"
        jsonl_file.write_text(
            "\n".join(json.dumps(r) for r in records) + "\n",
            encoding="utf-8",
        )

        result = self.fn(tmp_path)
        assert "MY_VAR" in result
        assert result["MY_VAR"] == "My custom variable"
        assert "OTHER_VAR" in result
        assert result["OTHER_VAR"] == "Another variable"

    def test_hardcoded_takes_precedence(self, tmp_path):
        """Hardcoded _FIELD_MAP entries should NOT be overwritten."""
        sub = tmp_path / "tblOverride"
        sub.mkdir()
        records = [
            {
                "Question Short Name (Databank Fieldname)": "IC_AGE",
                "Question": "Wrong label from dictionary",
            },
        ]
        jsonl_file = sub / "override.jsonl"
        jsonl_file.write_text(json.dumps(records[0]) + "\n", encoding="utf-8")

        result = self.fn(tmp_path)
        # Hardcoded "Age" should win over "Wrong label from dictionary"
        assert result["IC_AGE"] == "Age"

    def test_skips_records_without_required_fields(self, tmp_path):
        sub = tmp_path / "tblBad"
        sub.mkdir()
        records = [
            {"Question Short Name (Databank Fieldname)": "", "Question": "Empty name"},
            {"Question Short Name (Databank Fieldname)": "GOOD_VAR", "Question": ""},
            {"Question Short Name (Databank Fieldname)": "VALID", "Question": "Valid label"},
        ]
        jsonl_file = sub / "bad.jsonl"
        jsonl_file.write_text(
            "\n".join(json.dumps(r) for r in records) + "\n",
            encoding="utf-8",
        )

        result = self.fn(tmp_path)
        assert "VALID" in result
        assert result["VALID"] == "Valid label"
        # Empty name/question records should be skipped
        assert "" not in result
        assert "GOOD_VAR" not in result

    def test_handles_malformed_json_gracefully(self, tmp_path):
        sub = tmp_path / "tblMalformed"
        sub.mkdir()
        jsonl_file = sub / "bad.jsonl"
        jsonl_file.write_text(
            "not valid json\n"
            + json.dumps(
                {
                    "Question Short Name (Databank Fieldname)": "GOOD",
                    "Question": "Survived",
                }
            )
            + "\n",
            encoding="utf-8",
        )

        result = self.fn(tmp_path)
        assert "GOOD" in result
        assert result["GOOD"] == "Survived"


# ---------------------------------------------------------------------------
# Fix 2: generate_form_summary_chunks
# ---------------------------------------------------------------------------


class TestGenerateFormSummaryChunks:
    """generate_form_summary_chunks should produce structural chunks."""

    @pytest.fixture(autouse=True)
    def _import(self):
        from scripts.vector_db.clean_chunker import generate_form_summary_chunks

        self.fn = generate_form_summary_chunks

    def test_empty_input_returns_empty(self):
        assert self.fn({}) == []

    def test_generates_one_chunk_per_file(self):
        fields = {
            "datasets/cleaned/101_HHC_Recontact.jsonl": {
                "SUBJID",
                "RE_TBDIAG",
                "RE_CXR",
            },
            "datasets/cleaned/8_CXR.jsonl": {
                "SUBJID",
                "CXR_D",
                "CXR_RES",
            },
        }
        chunks = self.fn(fields)
        assert len(chunks) == 2

    def test_chunk_metadata(self):
        fields = {
            "datasets/cleaned/101_HHC_Recontact.jsonl": {
                "SUBJID",
                "RE_TBDIAG",
                "RE_CXR",
            },
        }
        chunks = self.fn(fields)
        assert len(chunks) == 1
        chunk = chunks[0]
        assert chunk.source_type == "form_summary"
        assert chunk.record_index == -1
        assert chunk.source_file == "datasets/cleaned/101_HHC_Recontact.jsonl"
        assert chunk.chunk_seq == 0
        assert len(chunk.chunk_id) == 16

    def test_summary_text_contains_form_name(self):
        fields = {
            "datasets/cleaned/101_HHC_Recontact.jsonl": {
                "RE_TBDIAG",
                "RE_CXR",
            },
        }
        chunks = self.fn(fields)
        text = chunks[0].text
        assert "101 HHC Recontact" in text

    def test_summary_text_contains_variable_count(self):
        fields = {
            "datasets/cleaned/test.jsonl": {"VAR_A", "VAR_B", "VAR_C"},
        }
        chunks = self.fn(fields)
        text = chunks[0].text
        assert "3 variables" in text

    def test_summary_uses_humanized_labels(self):
        field_map = {"RE_TBDIAG": "TB diagnosis at recontact"}
        fields = {
            "datasets/cleaned/test.jsonl": {"RE_TBDIAG"},
        }
        chunks = self.fn(fields, field_map=field_map)
        text = chunks[0].text
        assert "TB diagnosis at recontact (RE_TBDIAG)" in text

    def test_skips_internal_fields(self):
        fields = {
            "datasets/cleaned/test.jsonl": {
                "SUBJID",
                "__sheet__",
                "__table__",
                "__source_file__",
                "_provenance",
                "Time_Stamp",
                "RE_TBDIAG",
            },
        }
        chunks = self.fn(fields)
        text = chunks[0].text
        # Only RE_TBDIAG should appear (SUBJID and all __ fields are skipped)
        assert "1 variables" in text
        assert "__sheet__" not in text
        assert "SUBJID" not in text

    def test_deterministic_chunk_ids(self):
        """Same input should always produce the same chunk ID."""
        fields = {
            "datasets/cleaned/test.jsonl": {"RE_TBDIAG", "RE_CXR"},
        }
        chunks_a = self.fn(fields)
        chunks_b = self.fn(fields)
        assert chunks_a[0].chunk_id == chunks_b[0].chunk_id

    def test_skips_files_with_only_internal_fields(self):
        fields = {
            "datasets/cleaned/test.jsonl": {
                "SUBJID",
                "__sheet__",
                "Time_Stamp",
            },
        }
        chunks = self.fn(fields)
        assert chunks == []


# ---------------------------------------------------------------------------
# Integration: chunk_trio uses humanized text + summaries
# ---------------------------------------------------------------------------


class TestChunkTrioHumanization:
    """chunk_trio should produce humanized chunks and form summaries."""

    @pytest.fixture()
    def trio_dirs(self, tmp_path):
        """Create a minimal Trio directory structure under output/."""
        # Must be under output/ for zone guards
        output_dir = tmp_path / "output" / "TestStudy" / "trio_bundle"
        datasets_dir = output_dir / "datasets"
        pdf_dir = output_dir / "pdf_extractions"
        dict_dir = output_dir / "data_dictionary_mappings"

        datasets_dir.mkdir(parents=True)
        pdf_dir.mkdir(parents=True)
        dict_dir.mkdir(parents=True)

        # Write dataset records
        records = [
            {"SUBJID": "PAT-001", "RE_TBDIAG": 1, "RE_CXR": 0, "RE_SEEKCARE": 1},
            {"SUBJID": "PAT-002", "RE_TBDIAG": 0, "RE_CXR": 1, "RE_SEEKCARE": 0},
        ]
        ds_file = datasets_dir / "101_HHC_Recontact.jsonl"
        ds_file.write_text(
            "\n".join(json.dumps(r) for r in records) + "\n",
            encoding="utf-8",
        )

        # Write dictionary records
        dict_sub = dict_dir / "tblTest"
        dict_sub.mkdir()
        dict_records = [
            {
                "Question Short Name (Databank Fieldname)": "RE_SEEKCARENA",
                "Question": "Reason care not sought",
                "Type": "text",
            },
        ]
        dict_file = dict_sub / "test_table.jsonl"
        dict_file.write_text(
            "\n".join(json.dumps(r) for r in dict_records) + "\n",
            encoding="utf-8",
        )

        return datasets_dir, pdf_dir, dict_dir

    def test_chunk_trio_produces_humanized_text(self, trio_dirs, monkeypatch):
        """Record chunks should have humanized labels, not raw field codes."""
        from scripts.vector_db.clean_chunker import chunk_trio

        # Patch zone guards since we're using tmp_path
        monkeypatch.setattr("scripts.vector_db.clean_chunker.assert_not_raw", lambda _: None)
        monkeypatch.setattr("scripts.vector_db.clean_chunker.assert_output_zone", lambda _: None)

        datasets_dir, pdf_dir, dict_dir = trio_dirs
        chunks = chunk_trio(datasets_dir, pdf_dir, dict_dir)

        # Should have record chunks + form summary chunks
        record_chunks = [c for c in chunks if c.source_type == "dataset"]
        summary_chunks = [c for c in chunks if c.source_type == "form_summary"]

        assert len(record_chunks) >= 2
        assert len(summary_chunks) >= 1

        # Check humanization in record chunks
        first_text = record_chunks[0].text
        assert "Patient PAT-001" in first_text
        assert "TB diagnosis at recontact" in first_text
        assert "Chest X-ray done" in first_text
        # Raw codes should not be used as labels
        assert "RE_TBDIAG:" not in first_text

        # Check summary chunk
        summary = summary_chunks[0]
        assert "101 HHC Recontact" in summary.text
        assert "variables" in summary.text

    def test_chunk_trio_loads_dictionary_field_map(self, trio_dirs, monkeypatch):
        """Dictionary-derived labels should appear in chunks."""
        from scripts.vector_db.clean_chunker import chunk_trio

        monkeypatch.setattr("scripts.vector_db.clean_chunker.assert_not_raw", lambda _: None)
        monkeypatch.setattr("scripts.vector_db.clean_chunker.assert_output_zone", lambda _: None)

        datasets_dir, pdf_dir, dict_dir = trio_dirs

        # Add a record with RE_SEEKCARENA which is in the dictionary
        records = [
            {"SUBJID": "PAT-003", "RE_SEEKCARENA": "No clinic nearby"},
        ]
        ds_file = datasets_dir / "102_Extra.jsonl"
        ds_file.write_text(json.dumps(records[0]) + "\n", encoding="utf-8")

        chunks = chunk_trio(datasets_dir, pdf_dir, dict_dir)

        # Find the chunk for PAT-003
        pat3_chunks = [c for c in chunks if "PAT-003" in c.text]
        assert len(pat3_chunks) >= 1
        assert "Reason care not sought" in pat3_chunks[0].text
