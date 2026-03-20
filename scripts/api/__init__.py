"""Canonical API package for RePORTaLiN.

This package contains the active single-study, privacy-first, local-first API
surface for the application. It exposes:

- ``scripts.api.app``: FastAPI application and route wiring
- ``scripts.api.models``: strict request/response schemas
- ``scripts.api.query_pipeline``: canonical retrieval-backed query execution

The API package is part of the production runtime path. It must stay aligned
with the registry-backed, retrieval-first architecture and must not introduce
alternate or legacy API entry points.
"""
