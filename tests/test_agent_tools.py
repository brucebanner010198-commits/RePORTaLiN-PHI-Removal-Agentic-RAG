"""Tests for scripts/rag/agent_tools.py — tool registry and zone enforcement."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.rag.agent_tools import ALL_TOOLS


class TestToolRegistry:
    def test_all_tools_is_list(self) -> None:
        assert isinstance(ALL_TOOLS, list)
        assert len(ALL_TOOLS) == 9

    def test_tools_have_names(self) -> None:
        for tool in ALL_TOOLS:
            assert hasattr(tool, "name")
            assert isinstance(tool.name, str)

    def test_tool_names_unique(self) -> None:
        names = [t.name for t in ALL_TOOLS]
        assert len(names) == len(set(names))

    def test_expected_tool_names(self) -> None:
        names = {t.name for t in ALL_TOOLS}
        expected = {
            "search_variables",
            "get_variable_details",
            "list_forms",
            "get_form_variables",
            "query_dataset",
            "get_dataset_stats",
            "get_study_overview",
            "get_phi_audit_summary",
            "run_python_analysis",
        }
        assert expected == names


class TestGetStudyOverview:
    def test_returns_string(self, monkeypatch_config: Path) -> None:
        import config
        from scripts.rag.agent_tools import get_study_overview

        vf = config.TRIO_BUNDLE_DIR / "variables.json"
        vf.write_text(json.dumps([{"variable_name": "AGE", "description": "Age"}]))

        result = get_study_overview.invoke({})
        assert isinstance(result, str)


class TestGetDatasetStats:
    def test_returns_string(self, monkeypatch_config: Path) -> None:
        from scripts.rag.agent_tools import get_dataset_stats

        result = get_dataset_stats.invoke({})
        assert isinstance(result, str)


class TestSearchVariables:
    def test_returns_string(self, monkeypatch_config: Path) -> None:
        import config
        from scripts.rag.agent_tools import search_variables

        vf = config.TRIO_BUNDLE_DIR / "variables.json"
        vf.write_text(json.dumps([{"variable_name": "AGE", "description": "Age at enrollment"}]))

        result = search_variables.invoke({"query": "age"})
        assert isinstance(result, str)


class TestGetPhiAuditSummary:
    def test_returns_string(self, monkeypatch_config: Path) -> None:
        from scripts.rag.agent_tools import get_phi_audit_summary

        result = get_phi_audit_summary.invoke({})
        assert isinstance(result, str)
