"""Variables explorer page — search + detail via FastAPI backend.

Phase 8.1 (main.instructions.md §8.1):
  * Search variables → GET /variables/search?q=...
  * Detail view → GET /variables/{name}
  * Show presence flags, provenance, warnings.
  * NEVER reads files directly — API only.
"""

from __future__ import annotations

import base64

import httpx
import streamlit as st

API_BASE = st.session_state.get("api_base_url", "http://localhost:8000")


def _auth_headers() -> dict[str, str]:
    """Build Bearer auth header from session credentials."""
    username = st.session_state.get("username", "")
    password = st.session_state.get("password", "")
    if not username:
        return {}
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Bearer {token}"}


def _search_variables(query: str) -> list[dict]:
    try:
        r = httpx.get(
            f"{API_BASE}/variables/search",
            params={"q": query},
            headers=_auth_headers(),
            timeout=30.0,
        )
        r.raise_for_status()
        return r.json().get("results", [])
    except (httpx.HTTPStatusError, httpx.ConnectError):
        st.error("Cannot connect to API.")
        return []


def _get_variable(name: str) -> dict | None:
    try:
        r = httpx.get(
            f"{API_BASE}/variables/{name}",
            headers=_auth_headers(),
            timeout=30.0,
        )
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPStatusError, httpx.ConnectError):
        st.error("Cannot connect to API.")
        return None


def _presence_badge(present: bool) -> str:
    return "✅" if present else "❌"


def render_variables_page() -> None:
    """Render the variable explorer page."""
    st.title("📋 Variable Registry")

    query = st.text_input("Search variables", placeholder="e.g. AGE, SEX, SUBJID...")

    if query:
        results = _search_variables(query)
        if not results:
            st.info("No variables found.")
        else:
            st.caption(f"Found {len(results)} variable(s)")
            for rec in results:
                with st.expander(f"**{rec['variable']}** — {rec.get('label', '')}", expanded=False):
                    col1, col2, col3 = st.columns(3)
                    col1.metric("Dictionary", _presence_badge(rec.get("in_dictionary", False)))
                    col2.metric("Dataset", _presence_badge(rec.get("in_dataset", False)))
                    col3.metric("PDF", _presence_badge(rec.get("in_pdf", False)))

                    if rec.get("type"):
                        st.caption(f"Type: {rec['type']}")
                    if rec.get("table"):
                        st.caption(f"Table: {rec['table']}")

                    warnings = rec.get("warnings", [])
                    if warnings:
                        for w in warnings:
                            st.warning(w)
                    else:
                        st.success("Best case — present in all three sources.")

    st.markdown("---")

    # Direct lookup
    st.subheader("Variable Detail Lookup")
    var_name = st.text_input("Variable name (exact)", placeholder="e.g. AGE", key="var_detail")
    if var_name:
        detail = _get_variable(var_name)
        if detail is None:
            st.error(f"Variable '{var_name}' not found in registry.")
        else:
            st.json(detail)


"""Canonical variables explorer page for the RePORTaLiN Streamlit runtime.

This page provides API-backed variable search and detail lookup through the
FastAPI backend. It renders registry presence flags, labels, types, tables,
and warnings without reading study files directly.

Design rules:
- The page talks to FastAPI only and never reads study/runtime files directly.
- API base URL is read from Streamlit session state on each rerun.
- Auth headers come from the centralized auth component, not raw password state.
- Search and detail views are independent API calls.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from app.components.auth import get_api_auth_header


def _get_api_base_url() -> str:
    """Return the current API base URL from session state."""
    return str(st.session_state.get("api_base_url", "http://localhost:8000")).rstrip("/")


def _search_variables(query: str) -> list[dict[str, Any]]:
    """Call ``GET /variables/search`` and return result records."""
    try:
        response = httpx.get(
            f"{_get_api_base_url()}/variables/search",
            params={"q": query},
            headers=get_api_auth_header(),
            timeout=30.0,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            st.error("API returned invalid search response.")
            return []
        results = payload.get("results", [])
        return results if isinstance(results, list) else []
    except httpx.HTTPStatusError as exc:
        st.error(f"API error: {exc.response.status_code}")
        return []
    except httpx.ConnectError:
        st.error("Cannot connect to API. Is the server running?")
        return []
    except httpx.TimeoutException:
        st.error("Variable search timed out.")
        return []
    except ValueError:
        st.error("API returned invalid JSON.")
        return []


def _get_variable(name: str) -> dict[str, Any] | None:
    """Call ``GET /variables/{name}`` and return the variable detail payload."""
    try:
        response = httpx.get(
            f"{_get_api_base_url()}/variables/{name}",
            headers=get_api_auth_header(),
            timeout=30.0,
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            st.error("API returned invalid variable detail response.")
            return None
        return payload
    except httpx.HTTPStatusError as exc:
        st.error(f"API error: {exc.response.status_code}")
        return None
    except httpx.ConnectError:
        st.error("Cannot connect to API. Is the server running?")
        return None
    except httpx.TimeoutException:
        st.error("Variable lookup timed out.")
        return None
    except ValueError:
        st.error("API returned invalid JSON.")
        return None


def _presence_badge(present: bool) -> str:
    """Return a compact presence marker."""
    return "✅" if present else "❌"


def _render_search_result(rec: dict[str, Any]) -> None:
    """Render one variable search result record."""
    variable = str(rec.get("variable", "UNKNOWN"))
    label = str(rec.get("label", ""))

    with st.expander(f"**{variable}** — {label}", expanded=False):
        col1, col2, col3 = st.columns(3)
        col1.metric("Dictionary", _presence_badge(bool(rec.get("in_dictionary", False))))
        col2.metric("Dataset", _presence_badge(bool(rec.get("in_dataset", False))))
        col3.metric("PDF", _presence_badge(bool(rec.get("in_pdf", False))))

        if rec.get("type"):
            st.caption(f"Type: {rec['type']}")
        if rec.get("table"):
            st.caption(f"Table: {rec['table']}")

        warnings = rec.get("warnings", [])
        if warnings:
            for warning in warnings:
                st.warning(str(warning))
        else:
            st.success("Best case — present in all three sources.")


def render_variables_page() -> None:
    """Render the API-backed variables explorer page."""
    st.title("📋 Variable Registry")

    query = st.text_input("Search variables", placeholder="e.g. AGE, SEX, SUBJID...")

    if query:
        results = _search_variables(query)
        if not results:
            st.info("No variables found.")
        else:
            st.caption(f"Found {len(results)} variable(s)")
            for record in results:
                if isinstance(record, dict):
                    _render_search_result(record)

    st.markdown("---")

    st.subheader("Variable Detail Lookup")
    var_name = st.text_input("Variable name (exact)", placeholder="e.g. AGE", key="var_detail")
    if var_name:
        detail = _get_variable(var_name)
        if detail is None:
            st.error(f"Variable '{var_name}' not found in registry.")
        else:
            st.json(detail)
