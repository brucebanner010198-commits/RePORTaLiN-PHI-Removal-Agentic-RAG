"""
Login Page — delegates to ``app.components.auth.AuthManager``.

All user credentials live in ``config/users.json`` (SHA-256 hashed passwords).
"""

import streamlit as st

from app.components.auth import render_login_form


def render_login_page():
    """Render the login page."""
    render_login_form()

    st.markdown("---")

    with st.expander("ℹ️ About User Roles"):
        st.markdown("""
        ### User Roles

        **Admin** — Full administrative access including user management and audit logs.

        **Data Analyst** — Full access to analysis features, code execution, raw schema, and exports.

        **Clinician** — Q&A access only. Cannot view raw schema (Variable Guardrail). Limited exports.
        """)

    with st.expander("🔐 Security Notice"):
        st.markdown("""
        - All sessions are ephemeral (no persistent storage of queries)
        - On logout or timeout, all temporary files are securely deleted
        - Credentials are managed in `config/users.json`
        - For institutional deployments, SSO / LDAP integration is recommended
        """)
