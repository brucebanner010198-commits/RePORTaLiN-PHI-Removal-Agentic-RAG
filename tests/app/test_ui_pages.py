"""Tests for Phase 8: Streamlit UI pages (structural + contract).

§8 Acceptance:
  * UI never reads files directly; uses API only.
  * UI stays minimal and consistent.

These tests verify the source code of the UI pages to ensure
no direct file I/O or imports of pipeline internals.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

UI_ROOT = Path(__file__).resolve().parent.parent.parent / "app" / "pages"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_imports(filepath: Path) -> set[str]:
    """Return all top-level import module names from a Python file."""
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
    return filepath.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Structural: UI must not import pipeline internals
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
    "open(",  # raw file I/O
    "Path(",  # pathlib file access (except for project root in main)
    ".read_text(",  # file reading
    ".read_bytes(",
    "json.load(",  # file-based json (json.loads from API response is fine)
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

    def test_uses_httpx_or_requests(self, imports: set[str]) -> None:
        assert "httpx" in imports or "requests" in imports, (
            "Chat page must use HTTP client for API calls"
        )

    def test_no_direct_file_reads(self, source: str) -> None:
        for pat in FORBIDDEN_PATTERNS:
            assert pat not in source, f"chat_page.py contains forbidden pattern: {pat}"

    def test_calls_post_query(self, source: str) -> None:
        assert "/query" in source, "Chat page must call POST /query"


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

    def test_uses_httpx_or_requests(self, imports: set[str]) -> None:
        assert "httpx" in imports or "requests" in imports

    def test_no_direct_file_reads(self, source: str) -> None:
        for pat in FORBIDDEN_PATTERNS:
            assert pat not in source, f"variables_page.py contains forbidden pattern: {pat}"

    def test_calls_variables_endpoints(self, source: str) -> None:
        assert "/variables/search" in source
        assert "/variables/" in source


class TestMainNavigation:
    def test_variables_page_in_nav(self) -> None:
        main_src = (UI_ROOT.parent / "main.py").read_text(encoding="utf-8")
        assert "📋 Variables" in main_src, "Variables page must be in sidebar navigation"

    def test_chat_page_route(self) -> None:
        main_src = (UI_ROOT.parent / "main.py").read_text(encoding="utf-8")
        assert "render_chat_page" in main_src, "main.py must route to render_chat_page"

    def test_variables_page_route(self) -> None:
        main_src = (UI_ROOT.parent / "main.py").read_text(encoding="utf-8")
        assert "render_variables_page" in main_src, "main.py must route to render_variables_page"
