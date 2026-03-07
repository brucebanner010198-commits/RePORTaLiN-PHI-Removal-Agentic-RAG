#!/usr/bin/env python3
"""Verify v2.0 dependencies are installed correctly."""


def verify_dependencies():
    """Verify all required dependencies are installed."""
    errors = []

    # Core dependencies
    try:
        import faiss

        print("✅ faiss-cpu: installed")
    except ImportError as e:
        errors.append(f"❌ faiss-cpu: {e}")

    try:
        import rank_bm25

        print("✅ rank_bm25: installed")
    except ImportError as e:
        errors.append(f"❌ rank_bm25: {e}")

    try:
        import langgraph

        print("✅ langgraph: installed")
    except ImportError as e:
        errors.append(f"❌ langgraph: {e}")

    try:
        import sentence_transformers

        print(f"✅ sentence_transformers: {sentence_transformers.__version__}")
    except ImportError as e:
        errors.append(f"❌ sentence_transformers: {e}")

    try:
        import streamlit

        print(f"✅ streamlit: {streamlit.__version__}")
    except ImportError as e:
        errors.append(f"❌ streamlit: {e}")

    try:
        import llama_cpp

        print("✅ llama-cpp-python: installed")
    except ImportError as e:
        errors.append(f"❌ llama-cpp-python: {e}")

    try:
        import numpy

        print(f"✅ numpy: {numpy.__version__}")
    except ImportError as e:
        errors.append(f"❌ numpy: {e}")

    try:
        import pandas

        print(f"✅ pandas: {pandas.__version__}")
    except ImportError as e:
        errors.append(f"❌ pandas: {e}")

    if errors:
        print("\n⚠️  Some dependencies failed:")
        for err in errors:
            print(f"  {err}")
        return False
    else:
        print("\n✅ All core dependencies installed successfully!")
        return True


if __name__ == "__main__":
    verify_dependencies()
