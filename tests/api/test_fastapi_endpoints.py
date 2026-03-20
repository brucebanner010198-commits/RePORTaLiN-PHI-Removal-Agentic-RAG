"""Tests for Phase 7: FastAPI endpoints.

Tests the API contract (request/response shapes, status codes, variable search)
using FastAPI TestClient with mocked pipeline.  All protected endpoints are
called with a valid ``Authorization: Bearer <token>`` header.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

# =========================================================================
# Fixtures
# =========================================================================


@pytest.fixture()
def registry_dir(tmp_path: Path) -> Path:
    d = tmp_path / "variables"
    d.mkdir()
    records = [
        {
            "variable": "AGE",
            "label": "Age at Enrollment",
            "type": "num",
            "table": "Enrollment",
            "in_dictionary": True,
            "in_dataset": True,
            "in_pdf": True,
        },
        {
            "variable": "SEX",
            "label": "Sex",
            "type": "char",
            "table": "Enrollment",
            "in_dictionary": True,
            "in_dataset": True,
            "in_pdf": False,
        },
        {
            "variable": "SUBJID",
            "label": "Subject ID",
            "type": "char",
            "table": "Enrollment",
            "in_dictionary": True,
            "in_dataset": False,
            "in_pdf": False,
        },
    ]
    (d / "variables.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\n",
        encoding="utf-8",
    )
    return d


@pytest.fixture()
def users_file(tmp_path: Path) -> Path:
    """Create a temporary users.json with a test user."""
    users = {
        "users": [
            {
                "user_id": "tester",
                "username": "tester",
                "display_name": "Test User",
                "email": "test@test.local",
                "password_hash": hashlib.sha256(b"testpass").hexdigest(),
                "role": "analyst",
            },
        ]
    }
    f = tmp_path / "users.json"
    f.write_text(json.dumps(users))
    return f


def _auth_header() -> dict[str, str]:
    """Build a valid Authorization header for the test user."""
    token = base64.b64encode(b"tester:testpass").decode()
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def client(registry_dir: Path, users_file: Path):
    """TestClient with patched registry path and users file."""
    with (
        patch("scripts.api.app._get_registry_path", return_value=str(registry_dir)),
        patch("scripts.api.app._USERS_FILE", users_file),
    ):
        from scripts.api.app import app

        yield TestClient(app)


# =========================================================================
# Health
# =========================================================================


class TestHealth:
    def test_health(self, client: TestClient) -> None:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"


# =========================================================================
# Variable search
# =========================================================================


class TestVariableSearch:
    def test_search_returns_matches(self, client: TestClient) -> None:
        r = client.get("/variables/search", params={"q": "AGE"}, headers=_auth_header())
        assert r.status_code == 200
        data = r.json()
        assert data["total"] >= 1
        assert any(v["variable"] == "AGE" for v in data["results"])

    def test_search_case_insensitive(self, client: TestClient) -> None:
        r = client.get("/variables/search", params={"q": "age"}, headers=_auth_header())
        assert r.status_code == 200
        assert r.json()["total"] >= 1

    def test_search_no_results(self, client: TestClient) -> None:
        r = client.get("/variables/search", params={"q": "NONEXISTENT"}, headers=_auth_header())
        assert r.status_code == 200
        assert r.json()["total"] == 0

    def test_search_includes_warnings(self, client: TestClient) -> None:
        r = client.get("/variables/search", params={"q": "SEX"}, headers=_auth_header())
        sex = r.json()["results"][0]
        assert "Not found in PDF" in sex["warnings"]

    def test_best_case_no_warnings(self, client: TestClient) -> None:
        r = client.get("/variables/search", params={"q": "AGE"}, headers=_auth_header())
        age = next(v for v in r.json()["results"] if v["variable"] == "AGE")
        assert age["warnings"] == []

    def test_search_requires_auth(self, client: TestClient) -> None:
        r = client.get("/variables/search", params={"q": "AGE"})
        assert r.status_code in (401, 403)


# =========================================================================
# Variable detail
# =========================================================================


class TestVariableDetail:
    def test_get_existing(self, client: TestClient) -> None:
        r = client.get("/variables/AGE", headers=_auth_header())
        assert r.status_code == 200
        data = r.json()
        assert data["variable"] == "AGE"
        assert data["in_dictionary"] is True
        assert data["warnings"] == []

    def test_case_insensitive_lookup(self, client: TestClient) -> None:
        r = client.get("/variables/age", headers=_auth_header())
        assert r.status_code == 200

    def test_not_found_404(self, client: TestClient) -> None:
        r = client.get("/variables/NONEXISTENT", headers=_auth_header())
        assert r.status_code == 404

    def test_non_best_case_has_warnings(self, client: TestClient) -> None:
        r = client.get("/variables/SUBJID", headers=_auth_header())
        data = r.json()
        assert "Not part of dataset" in data["warnings"]
        assert "Not found in PDF" in data["warnings"]

    def test_detail_requires_auth(self, client: TestClient) -> None:
        r = client.get("/variables/AGE")
        assert r.status_code in (401, 403)


# =========================================================================
# Query endpoint (mocked pipeline)
# =========================================================================


class TestQueryEndpoint:
    @patch("scripts.api.app.execute_query")
    def test_query_returns_response(self, mock_exec, client: TestClient) -> None:
        from scripts.api.models import QueryResponse

        mock_exec.return_value = QueryResponse(
            answer_markdown="The answer is 42.",
            variables_used=["AGE"],
        )
        r = client.post(
            "/query",
            json={"study_id": "test", "question": "What is age?"},
            headers=_auth_header(),
        )
        assert r.status_code == 200
        data = r.json()
        assert data["answer_markdown"] == "The answer is 42."

    def test_query_empty_question_rejected(self, client: TestClient) -> None:
        r = client.post(
            "/query",
            json={"study_id": "test", "question": ""},
            headers=_auth_header(),
        )
        assert r.status_code == 422  # validation error

    def test_query_missing_question_rejected(self, client: TestClient) -> None:
        r = client.post("/query", json={"study_id": "test"}, headers=_auth_header())
        assert r.status_code == 422

    def test_query_requires_auth(self, client: TestClient) -> None:
        r = client.post("/query", json={"study_id": "test", "question": "What is age?"})
        assert r.status_code in (401, 403)

    def test_bad_token_rejected(self, client: TestClient) -> None:
        r = client.get(
            "/variables/search",
            params={"q": "AGE"},
            headers={"Authorization": "Bearer badtoken"},
        )
        assert r.status_code == 401


"""FastAPI endpoint tests for the active RePORTaLiN API surface.

These tests verify request/response contracts, status codes, auth enforcement,
and variable search/detail behavior using ``fastapi.testclient.TestClient`` with
patched filesystem dependencies and a mocked query pipeline.

Why this shape is correct:
- FastAPI documents ``TestClient`` for normal synchronous ``pytest`` tests.
- Request-model validation failures return HTTP 422 by default.
- ``unittest.mock.patch`` must target the namespace where the object is looked up.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest

# =========================================================================
# Fixtures
# =========================================================================


@pytest.fixture()
def registry_dir(tmp_path: Path) -> Path:
    """Create a minimal variable registry used by the API tests."""
    d = tmp_path / "variables"
    d.mkdir()
    records = [
        {
            "variable": "AGE",
            "label": "Age at Enrollment",
            "type": "num",
            "table": "Enrollment",
            "in_dictionary": True,
            "in_dataset": True,
            "in_pdf": True,
        },
        {
            "variable": "SEX",
            "label": "Sex",
            "type": "char",
            "table": "Enrollment",
            "in_dictionary": True,
            "in_dataset": True,
            "in_pdf": False,
        },
        {
            "variable": "SUBJID",
            "label": "Subject ID",
            "type": "char",
            "table": "Enrollment",
            "in_dictionary": True,
            "in_dataset": False,
            "in_pdf": False,
        },
    ]
    (d / "variables.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    return d


@pytest.fixture()
def users_file(tmp_path: Path) -> Path:
    """Create a temporary users.json containing one valid test user."""
    users = {
        "users": [
            {
                "user_id": "tester",
                "username": "tester",
                "display_name": "Test User",
                "email": "test@test.local",
                "password_hash": hashlib.sha256(b"testpass").hexdigest(),
                "role": "analyst",
            }
        ]
    }
    path = tmp_path / "users.json"
    path.write_text(json.dumps(users), encoding="utf-8")
    return path


@pytest.fixture()
def client(registry_dir: Path, users_file: Path) -> Iterator[TestClient]:
    """Return a TestClient with registry path and users file patched."""
    with (
        patch("scripts.api.app._get_registry_path", return_value=str(registry_dir)),
        patch("scripts.api.app._USERS_FILE", users_file),
    ):
        from scripts.api.app import app

        with TestClient(app) as test_client:
            yield test_client


# =========================================================================
# Helpers
# =========================================================================


def _auth_header(username: str = "tester", password: str = "testpass") -> dict[str, str]:
    """Build a valid Authorization header for basic bearer token auth."""
    token = base64.b64encode(f"{username}:{password}".encode()).decode("utf-8")
    return {"Authorization": f"Bearer {token}"}


# =========================================================================
# Health
# =========================================================================


class TestHealth:
    def test_health(self, client: TestClient) -> None:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"


# =========================================================================
# Variable search
# =========================================================================


class TestVariableSearch:
    def test_search_returns_matches(self, client: TestClient) -> None:
        response = client.get(
            "/variables/search",
            params={"q": "AGE"},
            headers=_auth_header(),
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 1
        assert any(variable["variable"] == "AGE" for variable in data["results"])

    def test_search_case_insensitive(self, client: TestClient) -> None:
        response = client.get(
            "/variables/search",
            params={"q": "age"},
            headers=_auth_header(),
        )
        assert response.status_code == 200
        assert response.json()["total"] >= 1

    def test_search_no_results(self, client: TestClient) -> None:
        response = client.get(
            "/variables/search",
            params={"q": "NONEXISTENT"},
            headers=_auth_header(),
        )
        assert response.status_code == 200
        assert response.json()["total"] == 0

    def test_search_includes_warnings(self, client: TestClient) -> None:
        response = client.get(
            "/variables/search",
            params={"q": "SEX"},
            headers=_auth_header(),
        )
        assert response.status_code == 200
        sex = response.json()["results"][0]
        assert "Not found in PDF" in sex["warnings"]

    def test_best_case_no_warnings(self, client: TestClient) -> None:
        response = client.get(
            "/variables/search",
            params={"q": "AGE"},
            headers=_auth_header(),
        )
        assert response.status_code == 200
        age = next(
            variable for variable in response.json()["results"] if variable["variable"] == "AGE"
        )
        assert age["warnings"] == []

    def test_search_requires_auth(self, client: TestClient) -> None:
        response = client.get("/variables/search", params={"q": "AGE"})
        assert response.status_code in (401, 403)

    def test_bad_token_rejected(self, client: TestClient) -> None:
        response = client.get(
            "/variables/search",
            params={"q": "AGE"},
            headers={"Authorization": "Bearer badtoken"},
        )
        assert response.status_code == 401


# =========================================================================
# Variable detail
# =========================================================================


class TestVariableDetail:
    def test_get_existing(self, client: TestClient) -> None:
        response = client.get("/variables/AGE", headers=_auth_header())
        assert response.status_code == 200
        data = response.json()
        assert data["variable"] == "AGE"
        assert data["in_dictionary"] is True
        assert data["warnings"] == []

    def test_case_insensitive_lookup(self, client: TestClient) -> None:
        response = client.get("/variables/age", headers=_auth_header())
        assert response.status_code == 200

    def test_not_found_404(self, client: TestClient) -> None:
        response = client.get("/variables/NONEXISTENT", headers=_auth_header())
        assert response.status_code == 404

    def test_non_best_case_has_warnings(self, client: TestClient) -> None:
        response = client.get("/variables/SUBJID", headers=_auth_header())
        assert response.status_code == 200
        data = response.json()
        assert "Not part of dataset" in data["warnings"]
        assert "Not found in PDF" in data["warnings"]

    def test_detail_requires_auth(self, client: TestClient) -> None:
        response = client.get("/variables/AGE")
        assert response.status_code in (401, 403)


# =========================================================================
# Query endpoint (mocked pipeline)
# =========================================================================


class TestQueryEndpoint:
    @patch("scripts.api.app.execute_query")
    def test_query_returns_response(self, mock_execute_query, client: TestClient) -> None:
        from scripts.api.models import QueryResponse

        mock_execute_query.return_value = QueryResponse(
            answer_markdown="The answer is 42.",
            variables_used=["AGE"],
        )

        response = client.post(
            "/query",
            json={"study_id": "test", "question": "What is age?"},
            headers=_auth_header(),
        )
        assert response.status_code == 200
        data = response.json()
        assert data["answer_markdown"] == "The answer is 42."
        assert data["variables_used"] == ["AGE"]

    def test_query_empty_question_rejected(self, client: TestClient) -> None:
        response = client.post(
            "/query",
            json={"study_id": "test", "question": ""},
            headers=_auth_header(),
        )
        assert response.status_code == 422

    def test_query_missing_question_rejected(self, client: TestClient) -> None:
        response = client.post(
            "/query",
            json={"study_id": "test"},
            headers=_auth_header(),
        )
        assert response.status_code == 422

    def test_query_requires_auth(self, client: TestClient) -> None:
        response = client.post(
            "/query",
            json={"study_id": "test", "question": "What is age?"},
        )
        assert response.status_code in (401, 403)
