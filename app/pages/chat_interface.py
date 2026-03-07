"""
Chat Interface

Main Q&A chat interface with streaming responses and citations.
"""

import asyncio
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def render_chat_interface():
    """Render the chat interface page."""

    st.title("💬 Chat with RePORTaLiN")

    # Header with session info
    col1, col2, col3 = st.columns([2, 1, 1])

    with col1:
        st.caption(f"🤖 Using: {st.session_state.llm_provider} / {st.session_state.llm_model}")

    with col2:
        if st.button("🗑️ Clear Chat", use_container_width=True):
            st.session_state.messages = []
            st.rerun()

    with col3:
        if st.button("📥 Export Chat", use_container_width=True):
            export_chat()

    st.markdown("---")

    # Chat container
    chat_container = st.container()

    # Display chat history
    with chat_container:
        for message in st.session_state.messages:
            render_message(message)

    # Input area
    st.markdown("---")

    # Query input
    query = st.chat_input("Ask a question about your clinical data...", key="chat_input")

    if query:
        # Add user message
        user_message = {"role": "user", "content": query, "timestamp": datetime.now().isoformat()}
        st.session_state.messages.append(user_message)

        # Generate response
        with st.spinner("Thinking..."):
            response = generate_response(query)

        # Add assistant message
        assistant_message = {
            "role": "assistant",
            "content": response.get("answer", "I couldn't generate a response."),
            "citations": response.get("citations", []),
            "confidence": response.get("confidence", "unknown"),
            "timestamp": datetime.now().isoformat(),
        }
        st.session_state.messages.append(assistant_message)

        st.rerun()

    # Quick actions
    render_quick_actions()


def render_message(message: dict[str, Any]):
    """Render a single chat message."""

    role = message.get("role", "user")
    content = message.get("content", "")

    if role == "user":
        with st.chat_message("user", avatar="👤"):
            st.markdown(content)

    elif role == "assistant":
        with st.chat_message("assistant", avatar="🤖"):
            st.markdown(content)

            # Show citations if available
            citations = message.get("citations", [])
            if citations:
                with st.expander(f"📚 Sources ({len(citations)})"):
                    for i, citation in enumerate(citations, 1):
                        source = citation.get("source", "Unknown")
                        text = citation.get("text", "")[:200]
                        score = citation.get("score", 0)

                        st.markdown(f"**[{i}] {source}**")
                        st.caption(f"{text}...")
                        st.progress(min(score, 1.0), text=f"Relevance: {score:.2f}")
                        st.markdown("---")

            # Show confidence
            confidence = message.get("confidence", "unknown")
            if confidence != "unknown":
                confidence_color = {"high": "🟢", "medium": "🟡", "low": "🔴"}.get(confidence, "⚪")
                st.caption(f"{confidence_color} Confidence: {confidence}")

    elif role == "system":
        with st.chat_message("assistant", avatar="ℹ️"):
            st.info(content)


def generate_response(query: str) -> dict[str, Any]:
    """Generate a response using the RAG pipeline.

    Args:
        query: User's question

    Returns:
        Dict with answer, citations, and confidence
    """
    try:
        # Check if RAG is initialized
        if st.session_state.rag_graph is None:
            # Initialize RAG (lazy loading)
            init_rag()

        # If still None, use mock response
        if st.session_state.rag_graph is None:
            return generate_mock_response(query)

        # Run RAG pipeline
        result = run_rag_query(query)
        return result

    except Exception as e:
        st.error(f"Error generating response: {e}")
        return {
            "answer": f"I encountered an error while processing your question: {str(e)}",
            "citations": [],
            "confidence": "low",
        }


def init_rag():
    """Initialize the RAG pipeline (lazy loading)."""
    try:
        # Try to import and initialize RAG components
        from scripts.llm.adapter_factory import create_adapter
        from scripts.rag import RAGGraph
        from scripts.vector_db.hybrid_retriever import HybridRetriever

        # Create adapter based on session configuration
        provider = st.session_state.llm_provider
        adapter = create_adapter(provider=provider)

        # Create retriever
        global_index = st.session_state.global_index_path
        if global_index and Path(global_index).exists():
            retriever = HybridRetriever.load(global_index)
        else:
            retriever = None

        # Create RAG graph
        rag_graph = RAGGraph(retriever=retriever, llm_adapter=adapter)

        st.session_state.rag_graph = rag_graph
        st.session_state.retriever = retriever
        st.session_state.llm_adapter = adapter

    except ImportError as e:
        st.warning(f"RAG components not fully available: {e}")
        st.session_state.rag_graph = None
    except Exception as e:
        st.warning(f"Could not initialize RAG: {e}")
        st.session_state.rag_graph = None


def run_rag_query(query: str) -> dict[str, Any]:
    """Run a query through the RAG pipeline.

    Args:
        query: User's question

    Returns:
        Dict with answer, citations, and confidence
    """
    try:
        rag_graph = st.session_state.rag_graph

        # Run the graph
        result = asyncio.run(rag_graph.aquery(query))

        return {
            "answer": result.get("answer", "No answer generated."),
            "citations": result.get("sources", []),
            "confidence": result.get("confidence", "medium"),
        }

    except Exception:
        return generate_mock_response(query)


def generate_mock_response(query: str) -> dict[str, Any]:
    """Generate a mock response for demo/testing.

    Args:
        query: User's question

    Returns:
        Mock response dict
    """
    # Simple keyword-based mock responses
    query_lower = query.lower()

    if "tb" in query_lower or "tuberculosis" in query_lower:
        return {
            "answer": """Based on the study protocols, TB (Tuberculosis) diagnosis involves several key steps:

1. **Initial Screening**: TST (Tuberculin Skin Test) or IGRA (Interferon-Gamma Release Assay)
2. **Confirmation**: Sputum smear microscopy and culture
3. **Additional Testing**: Chest X-ray, HIV testing

The Indo-VAP study follows WHO guidelines for TB diagnosis with specific adaptations for household contacts.

*Note: This is a demo response. Connect to a real LLM for accurate answers.*""",
            "citations": [
                {
                    "source": "10_TST_screening_v1.0.pdf",
                    "text": "TST screening protocol for TB diagnosis...",
                    "score": 0.92,
                },
                {
                    "source": "11_IGRA_v1.0.pdf",
                    "text": "IGRA testing procedures and interpretation...",
                    "score": 0.88,
                },
            ],
            "confidence": "high",
        }

    elif "igra" in query_lower:
        return {
            "answer": """IGRA (Interferon-Gamma Release Assay) is a blood test used to detect TB infection:

- **Types**: QuantiFERON-TB Gold and T-SPOT.TB
- **Advantages**: Single visit, no return visit needed, not affected by BCG vaccination
- **Interpretation**: Positive, negative, or indeterminate results

*Note: This is a demo response. Connect to a real LLM for accurate answers.*""",
            "citations": [
                {
                    "source": "11_IGRA_v1.0.pdf",
                    "text": "IGRA testing protocol details...",
                    "score": 0.95,
                },
            ],
            "confidence": "high",
        }

    elif "follow" in query_lower or "follow-up" in query_lower:
        return {
            "answer": """The study includes two follow-up forms:

1. **Follow-up A (12A)**: Regular follow-up assessments
2. **Follow-up B (12B)**: Extended follow-up protocol

These track participant status, symptoms, and treatment outcomes over time.

*Note: This is a demo response. Connect to a real LLM for accurate answers.*""",
            "citations": [
                {
                    "source": "12A_Follow-up_A_v1.0.pdf",
                    "text": "Follow-up A procedures...",
                    "score": 0.90,
                },
                {
                    "source": "12B_Follow-up_B_v1.0.pdf",
                    "text": "Follow-up B procedures...",
                    "score": 0.85,
                },
            ],
            "confidence": "medium",
        }

    else:
        return {
            "answer": f"""I received your question: "{query}"

To provide accurate answers, I need to be connected to the RAG pipeline with your clinical data indexed.

**To enable full functionality:**
1. Ensure the global index is built (`scripts/vector_db/ingest_pdfs.py`)
2. Configure a valid LLM provider in settings
3. Check that all required dependencies are installed

*Note: This is a demo response. The actual system will search your indexed documents and provide evidence-based answers with citations.*""",
            "citations": [],
            "confidence": "low",
        }


def render_quick_actions():
    """Render quick action buttons."""

    st.markdown("### 💡 Quick Questions")

    col1, col2, col3 = st.columns(3)

    quick_questions = [
        "What is the TB screening protocol?",
        "How is IGRA interpreted?",
        "What are the follow-up procedures?",
        "List all specimen types collected",
        "What are the eligibility criteria?",
        "Describe the consent process",
    ]

    for i, question in enumerate(quick_questions):
        col = [col1, col2, col3][i % 3]
        with col:
            if st.button(question, key=f"quick_{i}", use_container_width=True):
                # Add to chat
                user_message = {
                    "role": "user",
                    "content": question,
                    "timestamp": datetime.now().isoformat(),
                }
                st.session_state.messages.append(user_message)

                # Generate response
                response = generate_response(question)

                assistant_message = {
                    "role": "assistant",
                    "content": response.get("answer", ""),
                    "citations": response.get("citations", []),
                    "confidence": response.get("confidence", "unknown"),
                    "timestamp": datetime.now().isoformat(),
                }
                st.session_state.messages.append(assistant_message)

                st.rerun()


def export_chat():
    """Export chat history to file."""

    if not st.session_state.messages:
        st.warning("No messages to export.")
        return

    # Create export content
    export_lines = [
        "# RePORTaLiN Chat Export",
        f"# Exported: {datetime.now().isoformat()}",
        f"# Provider: {st.session_state.llm_provider}",
        f"# Model: {st.session_state.llm_model}",
        "",
        "---",
        "",
    ]

    for msg in st.session_state.messages:
        role = msg.get("role", "unknown").upper()
        content = msg.get("content", "")
        timestamp = msg.get("timestamp", "")

        export_lines.append(f"## {role} [{timestamp}]")
        export_lines.append("")
        export_lines.append(content)
        export_lines.append("")

        # Add citations
        citations = msg.get("citations", [])
        if citations:
            export_lines.append("### Sources:")
            for i, cite in enumerate(citations, 1):
                export_lines.append(f"- [{i}] {cite.get('source', 'Unknown')}")
            export_lines.append("")

        export_lines.append("---")
        export_lines.append("")

    export_text = "\n".join(export_lines)

    # Offer download
    st.download_button(
        label="📥 Download Chat History",
        data=export_text,
        file_name=f"chat_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md",
        mime="text/markdown",
    )
