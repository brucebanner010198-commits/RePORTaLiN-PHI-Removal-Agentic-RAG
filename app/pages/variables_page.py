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
