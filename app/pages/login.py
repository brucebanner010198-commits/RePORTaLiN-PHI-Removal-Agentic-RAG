"""
Login Page

Simple authentication for RePORTaLiN.
For production, integrate with institutional SSO or streamlit-authenticator.
"""

import streamlit as st
import hashlib
from typing import Optional, Tuple


# Demo credentials (in production, use proper auth)
DEMO_USERS = {
    "data_scientist": {
        "password_hash": hashlib.sha256("demo123".encode()).hexdigest(),
        "role": "data_scientist",
        "name": "Demo Data Scientist"
    },
    "clinician": {
        "password_hash": hashlib.sha256("demo123".encode()).hexdigest(),
        "role": "clinician",
        "name": "Demo Clinician"
    },
    "admin": {
        "password_hash": hashlib.sha256("admin123".encode()).hexdigest(),
        "role": "data_scientist",
        "name": "Admin User"
    }
}


def verify_credentials(username: str, password: str) -> Tuple[bool, Optional[dict]]:
    """Verify username and password.

    Returns:
        Tuple of (success, user_info)
    """
    if username not in DEMO_USERS:
        return False, None

    user = DEMO_USERS[username]
    password_hash = hashlib.sha256(password.encode()).hexdigest()

    if password_hash == user["password_hash"]:
        return True, user

    return False, None


def render_login_page():
    """Render the login page."""

    st.title("🔐 Login to RePORTaLiN")

    st.markdown("""
    Please enter your credentials to access the system.

    > **Demo Accounts:**
    > - Username: `data_scientist` / Password: `demo123`
    > - Username: `clinician` / Password: `demo123`
    """)

    # Login form
    with st.form("login_form"):
        username = st.text_input("Username", placeholder="Enter your username")
        password = st.text_input("Password", type="password", placeholder="Enter your password")

        col1, col2 = st.columns([1, 3])
        with col1:
            submit = st.form_submit_button("Login", type="primary", use_container_width=True)

        if submit:
            if not username or not password:
                st.error("Please enter both username and password.")
            else:
                success, user_info = verify_credentials(username, password)

                if success:
                    # Set session state
                    st.session_state.authenticated = True
                    st.session_state.username = username
                    st.session_state.user_role = user_info["role"]

                    st.success(f"Welcome, {user_info['name']}!")
                    st.rerun()
                else:
                    st.error("Invalid username or password.")

    # Info section
    st.markdown("---")

    with st.expander("ℹ️ About User Roles"):
        st.markdown("""
        ### User Roles

        **Data Scientist**
        - Full access to all features
        - Can view data dictionary schema
        - Can run analyst agent
        - Can export all artifacts

        **Clinician**
        - Q&A access only
        - Cannot view raw schema (Variable Guardrail)
        - Can view visualizations
        - Limited export capabilities
        """)

    with st.expander("🔐 Security Notice"):
        st.markdown("""
        ### Security Information

        - All sessions are ephemeral (no persistent storage of queries)
        - Session data is encrypted in transit
        - On logout or timeout, all temporary files are securely deleted
        - For institutional deployments, SSO integration is recommended
        """)
