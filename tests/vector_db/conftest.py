"""Pytest configuration for vector_db tests."""

import sys
from pathlib import Path

import pytest

# Add project root to path
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))


@pytest.fixture
def sample_documents():
    """Sample documents for testing."""
    return [
        "Patient presents with persistent cough and TB-LAM positive result.",
        "Chest X-ray shows normal findings, no pulmonary abnormalities.",
        "IGRA test result: positive. Patient referred for further evaluation.",
        "Household contact (HHC) screening completed. All contacts enrolled.",
        "Follow-up visit scheduled. TB treatment compliance verified.",
    ]


@pytest.fixture
def sample_ids():
    """Sample document IDs."""
    return ["doc_001", "doc_002", "doc_003", "doc_004", "doc_005"]


@pytest.fixture
def sample_metadata():
    """Sample document metadata."""
    return [
        {"source": "clinical_notes", "form_type": "diagnosis"},
        {"source": "radiology", "form_type": "imaging"},
        {"source": "laboratory", "form_type": "test_result"},
        {"source": "screening", "form_type": "enrollment"},
        {"source": "clinical_notes", "form_type": "follow_up"},
    ]


@pytest.fixture
def medical_queries():
    """Sample medical queries for testing retrieval."""
    return [
        "TB-LAM positive diagnosis",
        "chest X-ray findings",
        "IGRA test result",
        "household contact screening",
        "treatment compliance",
    ]
