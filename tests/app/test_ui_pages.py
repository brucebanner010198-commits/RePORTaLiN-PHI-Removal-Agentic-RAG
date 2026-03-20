"""UI page-structure tests for the active RePORTaLiN Streamlit runtime.

These tests verify the current architectural contract for the UI layer:
- Streamlit pages must call the API, not pipeline internals
- UI pages must not perform direct file I/O for study/runtime data
- Variable search is integrated into the chat page sidebar
- The variables_page module remains API-backed and clean

Why this shape is correct:
- The UI boundary should remain thin and API-driven.
- Structural tests are appropriate here because these checks are about imports
  and source-level architecture, not rendered widget behavior.
- The test contract must match the live app layout.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

UI_ROOT = Path(__file__).resolve().parent.parent.parent / "app" / "pages"
APP_MAIN = UI_ROOT.parent / "main.py"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_imports(filepath: Path) -> set[str]:
    """Return imported top-level module names from a Python source file."""
    tree = ast.parse(filepath.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module.split(".")[0])
    return modules


def _source_text(filepath: Path) -> str:
    """Return source text for one file."""
    return filepath.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Structural contract: UI must not import pipeline internals directly
# ---------------------------------------------------------------------------

FORBIDDEN_IMPORTS = {
    "faiss",
    "sentence_transformers",
    "pandas",
    "openpyxl",
    "cryptography",
    "presidio_analyzer",
}

FORBIDDEN_PATTERNS = [
    "open(",
    ".read_text(",
    ".read_bytes(",
    "json.load(",
]


class TestChatPageStructure:
    @pytest.fixture()
    def source(self) -> str:
        return _source_text(UI_ROOT / "chat_page.py")

    @pytest.fixture()
    def imports(self) -> set[str]:
        return _get_imports(UI_ROOT / "chat_page.py")

    def test_no_forbidden_imports(self, imports: set[str]) -> None:
        violations = imports & FORBIDDEN_IMPORTS
        assert not violations, f"chat_page.py imports forbidden modules: {violations}"

    def test_uses_http_client(self, imports: set[str]) -> None:
        assert "httpx" in imports or "requests" in imports, (
            "chat_page.py must use an HTTP client for API calls"
        )

    def test_no_direct_file_reads(self, source: str) -> None:
        for pattern in FORBIDDEN_PATTERNS:
            assert pattern not in source, f"chat_page.py contains forbidden pattern: {pattern}"

    def test_calls_query_endpoint(self, source: str) -> None:
        assert "/query" in source, "chat_page.py must call POST /query"

    def test_integrates_variable_search(self, source: str) -> None:
        assert "/variables/search" in source, (
            "chat_page.py must integrate variable search (calls /variables/search)"
        )


class TestVariablesPageStructure:
    @pytest.fixture()
    def source(self) -> str:
        return _source_text(UI_ROOT / "variables_page.py")

    @pytest.fixture()
    def imports(self) -> set[str]:
        return _get_imports(UI_ROOT / "variables_page.py")

    def test_no_forbidden_imports(self, imports: set[str]) -> None:
        violations = imports & FORBIDDEN_IMPORTS
        assert not violations, f"variables_page.py imports forbidden modules: {violations}"

    def test_uses_http_client(self, imports: set[str]) -> None:
        assert "httpx" in imports or "requests" in imports, (
            "variables_page.py must use an HTTP client for API calls"
        )

    def test_no_direct_file_reads(self, source: str) -> None:
        for pattern in FORBIDDEN_PATTERNS:
            assert pattern not in source, f"variables_page.py contains forbidden pattern: {pattern}"

    def test_calls_variables_endpoints(self, source: str) -> None:
        assert "/variables/search" in source
        assert "/variables/" in source


class TestMainNavigation:
    @pytest.fixture()
    def main_source(self) -> str:
        return _source_text(APP_MAIN)

    def test_chat_page_route(self, main_source: str) -> None:
        assert "render_chat_page" in main_source, "main.py must route to render_chat_page"

    def test_settings_page_route(self, main_source: str) -> None:
        assert "render_settings_page" in main_source, "main.py must route to render_settings_page"

    def test_login_page_route(self, main_source: str) -> None:
        assert "render_login_page" in main_source, "main.py must route to render_login_page"

    def test_first_run_setup(self, main_source: str) -> None:
        assert "first_run" in main_source, (
            "main.py must pass first_run=True to render_settings_page for initial LLM setup"
        )


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
