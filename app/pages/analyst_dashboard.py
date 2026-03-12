"""
Analyst Dashboard

Data visualization and analysis interface.

Security invariant:
    The Data Explorer **only** reads from the *clean zone*
    (``output/clean/jsonl/{study}/datasets/cleaned/``).  Raw / unsanitised data
    is never surfaced through this page.  A path-traversal guard rejects any
    resolved path that escapes the clean-zone root.
"""

from datetime import datetime
from pathlib import Path

import streamlit as st

import config  # isort: skip


# ---------------------------------------------------------------------------
# Path-traversal guard
# ---------------------------------------------------------------------------


def _safe_resolve(candidate: Path, allowed_root: Path) -> Path:
    """Resolve *candidate* and verify it lives under *allowed_root*.

    Raises ``PermissionError`` if the resolved path escapes the sandbox.
    """
    resolved = candidate.resolve()
    if not str(resolved).startswith(str(allowed_root.resolve())):
        raise PermissionError(
            f"Access denied: {resolved} is outside the clean zone ({allowed_root.resolve()})"
        )
    return resolved


def render_analyst_dashboard():
    """Render the analyst dashboard page."""

    st.title("📊 Analyst Dashboard")

    # Check role access
    if st.session_state.user_role == "clinician":
        st.warning("⚠️ Limited access: Some features are restricted for clinicians.")

    # Tabs for different analysis types
    tab1, tab2, tab3, tab4 = st.tabs(
        ["📁 Data Explorer", "📈 Visualizations", "🔍 Query Builder", "📤 Exports"]
    )

    with tab1:
        render_data_explorer()

    with tab2:
        render_visualizations()

    with tab3:
        render_query_builder()

    with tab4:
        render_exports()


def render_data_explorer():
    """Render the data explorer tab.

    Security: Only reads **clean-zone** JSONL files that have already been
    de-identified by the PHI pipeline.  Raw Excel/CSV source files are never
    loaded here.
    """

    st.subheader("Data Explorer")

    st.markdown("""
    Explore your de-identified datasets from the **clean zone**.
    Raw source files are not accessible through this interface.
    """)

    # ── Resolve the clean-zone datasets directory ────────────────────────
    clean_root = Path(config.CLEAN_JSONL_DIR)
    datasets_dir = clean_root / config.STUDY_NAME / "datasets" / "cleaned"

    if not datasets_dir.exists():
        st.info(
            "📁 No clean-zone data found.  "
            "Run the extraction & de-identification pipeline first, "
            "or go to the Setup Wizard to configure data sources."
        )
        return

    # ── Discover JSONL files (safe-resolved against clean root) ──────────
    try:
        jsonl_files = sorted(_safe_resolve(p, clean_root) for p in datasets_dir.glob("*.jsonl"))
    except PermissionError as exc:
        st.error(f"🔒 {exc}")
        return

    if not jsonl_files:
        st.info("No de-identified JSONL datasets found in the clean zone.")
        return

    st.markdown("### Available Datasets (clean zone)")

    # Dataset selection
    selected_file = st.selectbox(
        "Select Dataset",
        options=jsonl_files,
        format_func=lambda x: x.stem,
    )

    if selected_file:
        try:
            import pandas as pd

            # ── Load de-identified JSONL ─────────────────────────────
            with st.spinner("Loading dataset…"):
                df = pd.read_json(selected_file, lines=True)

            # Show info
            col1, col2, col3 = st.columns(3)
            col1.metric("Rows", len(df))
            col2.metric("Columns", len(df.columns))
            col3.metric("Size", f"{selected_file.stat().st_size / 1024:.1f} KB")

            # Data preview
            st.markdown("### Data Preview")
            st.dataframe(df.head(100), use_container_width=True)

            # Column info (analyst / admin only)
            if st.session_state.user_role in ("analyst", "admin"):
                with st.expander("📋 Column Information"):
                    col_info = pd.DataFrame(
                        {
                            "Column": df.columns,
                            "Type": df.dtypes.astype(str),
                            "Non-Null": df.notna().sum(),
                            "Unique": df.nunique(),
                        }
                    )
                    st.dataframe(col_info, use_container_width=True)
            else:
                st.caption("🔒 Column details restricted for clinicians")

        except PermissionError as exc:
            st.error(f"🔒 {exc}")
        except Exception as e:
            st.error(f"Error loading dataset: {e}")


def render_visualizations():
    """Render the visualizations tab."""

    st.subheader("Data Visualizations")

    st.markdown("""
    Generate visualizations from your data using natural language prompts.
    """)

    # Visualization type
    viz_type = st.selectbox(
        "Visualization Type",
        options=[
            "Distribution Plot",
            "Bar Chart",
            "Line Chart",
            "Scatter Plot",
            "Heatmap",
            "Custom (describe below)",
        ],
    )

    # Natural language prompt
    viz_prompt = st.text_area(
        "Describe the visualization you want",
        placeholder="e.g., 'Show the distribution of age by gender' or 'Plot enrollment over time'",
        height=100,
    )

    col1, col2 = st.columns([1, 3])

    with col1:
        generate_viz = st.button("🎨 Generate", type="primary", use_container_width=True)

    if generate_viz and viz_prompt:
        with st.spinner("Generating visualization..."):
            # Demo visualization
            render_demo_visualization(viz_type, viz_prompt)

    # Show existing artifacts
    st.markdown("---")
    st.markdown("### Generated Visualizations")

    artifacts = st.session_state.get("artifacts", [])
    viz_artifacts = [a for a in artifacts if a.get("type") == "visualization"]

    if viz_artifacts:
        for artifact in viz_artifacts:
            with st.expander(f"📊 {artifact.get('name', 'Visualization')}"):
                st.image(artifact.get("data"), use_column_width=True)
                st.caption(f"Generated: {artifact.get('timestamp', 'Unknown')}")
    else:
        st.caption("No visualizations generated yet.")


def render_demo_visualization(viz_type: str, prompt: str):
    """Render a demo visualization.

    Args:
        viz_type: Type of visualization
        prompt: User's prompt
    """
    import numpy as np

    try:
        import matplotlib
        import matplotlib.pyplot as plt

        matplotlib.use("Agg")

        # Create demo figure
        fig, ax = plt.subplots(figsize=(10, 6))

        if viz_type == "Distribution Plot":
            data = np.random.normal(45, 15, 500)
            ax.hist(data, bins=30, edgecolor="black", alpha=0.7)
            ax.set_xlabel("Age")
            ax.set_ylabel("Count")
            ax.set_title(f"Distribution Plot\n{prompt[:50]}...")

        elif viz_type == "Bar Chart":
            categories = ["Index Case", "HHC", "Control"]
            values = [150, 450, 200]
            ax.bar(categories, values, color=["#1f77b4", "#ff7f0e", "#2ca02c"])
            ax.set_ylabel("Count")
            ax.set_title(f"Bar Chart\n{prompt[:50]}...")

        elif viz_type == "Line Chart":
            x = np.arange(12)
            y = np.cumsum(np.random.randint(10, 50, 12))
            ax.plot(x, y, marker="o", linewidth=2)
            ax.set_xlabel("Month")
            ax.set_ylabel("Cumulative Enrollment")
            ax.set_title(f"Line Chart\n{prompt[:50]}...")

        elif viz_type == "Scatter Plot":
            x = np.random.uniform(20, 70, 100)
            y = x * 0.5 + np.random.normal(0, 10, 100)
            ax.scatter(x, y, alpha=0.6)
            ax.set_xlabel("Age")
            ax.set_ylabel("Follow-up Days")
            ax.set_title(f"Scatter Plot\n{prompt[:50]}...")

        elif viz_type == "Heatmap":
            data = np.random.rand(5, 5)
            im = ax.imshow(data, cmap="YlOrRd")
            ax.set_xticks(range(5))
            ax.set_yticks(range(5))
            ax.set_xticklabels(["Mon", "Tue", "Wed", "Thu", "Fri"])
            ax.set_yticklabels(["Week 1", "Week 2", "Week 3", "Week 4", "Week 5"])
            plt.colorbar(im, ax=ax)
            ax.set_title(f"Heatmap\n{prompt[:50]}...")

        else:
            # Custom - just show a placeholder
            ax.text(
                0.5,
                0.5,
                f"Custom Visualization\n\n{prompt}",
                ha="center",
                va="center",
                fontsize=12,
                wrap=True,
            )
            ax.set_xlim(0, 1)
            ax.set_ylim(0, 1)
            ax.axis("off")

        plt.tight_layout()

        # Display
        st.pyplot(fig)

        # Add to artifacts
        import io

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=150)
        buf.seek(0)

        artifact = {
            "type": "visualization",
            "name": f"{viz_type}: {prompt[:30]}...",
            "data": buf.getvalue(),
            "timestamp": datetime.now().isoformat(),
        }

        if "artifacts" not in st.session_state:
            st.session_state.artifacts = []
        st.session_state.artifacts.append(artifact)

        st.success("✅ Visualization generated and saved to artifacts!")

        plt.close(fig)

    except ImportError:
        st.warning("Matplotlib not available. Run: uv sync")
    except Exception as e:
        st.error(f"Error generating visualization: {e}")


def render_query_builder():
    """Render the query builder tab."""

    st.subheader("Natural Language Query Builder")

    # Check role
    if st.session_state.user_role == "clinician":
        st.warning("🔒 Query Builder is not available for clinicians.")
        return

    st.markdown("""
    Describe the data query you want to run in natural language.
    The system will generate the appropriate code.
    """)

    # Query input
    query = st.text_area(
        "Describe your query",
        placeholder="e.g., 'Show me all participants older than 50 with positive IGRA results'",
        height=100,
    )

    col1, col2 = st.columns([1, 3])

    with col1:
        run_query = st.button("🔍 Generate Query", type="primary", use_container_width=True)

    if run_query and query:
        with st.spinner("Generating query..."):
            # Demo query generation
            st.markdown("### Generated Code")

            demo_code = f"""# Generated query for: {query[:50]}...
import pandas as pd

# Load de-identified dataset from clean zone
df = pd.read_json("output/clean/jsonl/Indo-VAP/datasets/cleaned/2A_ICBaseline.jsonl", lines=True)

# Filter based on your criteria
# (This is a demo - actual implementation would parse your query)
result = df.head(10)

# Display results
print(f"Found {{len(result)}} records")
result
"""
            st.code(demo_code, language="python")

            st.info(
                "⚠️ This is a demo. The actual Analyst Agent will generate executable code based on your query."
            )


def render_exports():
    """Render the exports tab."""

    st.subheader("Export Session Data")

    st.markdown("""
    Export your session artifacts including chat history, visualizations, and generated files.
    """)

    # Export options
    col1, col2 = st.columns(2)

    with col1:
        st.markdown("### Chat History")
        if st.session_state.messages:
            st.success(f"✅ {len(st.session_state.messages)} messages available")

            if st.button("📥 Export Chat (Markdown)", use_container_width=True):
                export_chat_markdown()
        else:
            st.caption("No chat messages to export")

    with col2:
        st.markdown("### Visualizations")
        artifacts = st.session_state.get("artifacts", [])
        viz_count = len([a for a in artifacts if a.get("type") == "visualization"])

        if viz_count > 0:
            st.success(f"✅ {viz_count} visualizations available")

            if st.button("📥 Export All (ZIP)", use_container_width=True):
                export_all_zip()
        else:
            st.caption("No visualizations to export")

    # Session summary
    st.markdown("---")
    st.markdown("### Session Summary")

    summary_data = {
        "User": st.session_state.username,
        "Role": st.session_state.user_role,
        "LLM Provider": st.session_state.llm_provider,
        "Model": st.session_state.llm_model,
        "Messages": len(st.session_state.messages),
        "Artifacts": len(st.session_state.get("artifacts", [])),
        "Session Start": st.session_state.get("session_start", "Unknown"),
    }

    for key, value in summary_data.items():
        st.text(f"{key}: {value}")


def export_chat_markdown():
    """Export chat history as Markdown."""

    export_lines = [
        "# RePORTaLiN Session Export",
        f"Exported: {datetime.now().isoformat()}",
        f"User: {st.session_state.username}",
        "",
        "---",
        "",
    ]

    for msg in st.session_state.messages:
        role = msg.get("role", "unknown").upper()
        content = msg.get("content", "")
        export_lines.append(f"## {role}")
        export_lines.append(content)
        export_lines.append("")

    export_text = "\n".join(export_lines)

    st.download_button(
        label="📥 Download Markdown",
        data=export_text,
        file_name=f"session_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md",
        mime="text/markdown",
    )


def export_all_zip():
    """Export all session data as ZIP."""

    import io
    import zipfile

    # Create ZIP in memory
    zip_buffer = io.BytesIO()

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        # Add chat history
        chat_content = "\n".join(
            [
                f"{msg.get('role', 'unknown').upper()}: {msg.get('content', '')}"
                for msg in st.session_state.messages
            ]
        )
        zf.writestr("chat_history.txt", chat_content)

        # Add visualizations
        for i, artifact in enumerate(st.session_state.get("artifacts", [])):
            if artifact.get("type") == "visualization":
                zf.writestr(f"visualizations/viz_{i + 1}.png", artifact.get("data", b""))

        # Add session info
        session_info = f"""Session Export
User: {st.session_state.username}
Role: {st.session_state.user_role}
Provider: {st.session_state.llm_provider}
Model: {st.session_state.llm_model}
Exported: {datetime.now().isoformat()}
"""
        zf.writestr("session_info.txt", session_info)

    zip_buffer.seek(0)

    st.download_button(
        label="📥 Download ZIP",
        data=zip_buffer.getvalue(),
        file_name=f"session_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip",
        mime="application/zip",
    )
