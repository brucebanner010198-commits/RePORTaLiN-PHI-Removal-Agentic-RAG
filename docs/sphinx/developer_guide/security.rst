Security Architecture
=====================

This document is the canonical reference for the RePORTaLiN security model.
It covers the PHI handling pipeline, zone enforcement, keyvault encryption,
query-time gates, and audit logging.

.. contents:: On this page
   :local:
   :depth: 2

The Six Non-Negotiable Invariants
---------------------------------

Every code change must preserve these invariants. Violations are blocking bugs.

1. **Raw data never reaches the LLM** — ``secure_env.assert_not_raw()`` in
   chunker and retriever
2. **Only clean evidence sent to LLM** — ``clean_chunker.py`` zone checks all
   inputs
3. **Keyvault never readable at runtime** — not imported by ``api/``, ``rag/``,
   or ``llm/``
4. **Two PHI gates fire before every LLM call** — question gate + evidence gate
5. **Logs never contain raw PHI** — use ``phi_audit_event()`` with counts/labels
   only
6. **Indexer/retriever hard-fail on raw data** — ``assert_not_raw()`` +
   ``assert_output_zone()``

PHI Classification
------------------

The system classifies identifiers into five categories:

**Direct Identifiers** — dropped or tokenized:
  Patient name, date of birth, government ID, phone, email, address, contact
  information, emergency contacts.

**Indirect Identifiers** — jittered, capped, or generalized:
  Event dates (±15 day jitter), age (capped at 89 → ``"90+"``), geographic
  info (generalized to region).

**Sensitive Demographics** — generalized:
  Tribal affiliation, caste, marital status, religion, sexual orientation.

**Staff/System Identifiers** — dropped:
  Staff names, data-entry operator IDs, supervisor names.

**System Identifiers** — dropped:
  Audit timestamps, entry-update markers, form metadata.

Zone Model
----------

The filesystem is partitioned into security zones. The zone guard
(``scripts/security/secure_env.py``) enforces boundaries at import time
and at every I/O operation.

.. list-table::
   :header-rows: 1

   * - Zone
     - Path
     - Who may touch it
   * - Raw (PHI)
     - ``data/raw/``
     - Extraction scripts only — **never** LLM, retrieval, or UI
   * - Clean
     - ``output/{STUDY}/trio_bundle/``
     - Chunking, indexing, retrieval, LLM evidence
   * - Keyvault
     - ``output/{STUDY}/keyvault/``
     - ``phi_sanitizer.py`` only — AES-256-GCM encrypted
   * - Output
     - ``output/``
     - General pipeline outputs

**Guard functions:**

.. code-block:: python

   from scripts.security.secure_env import (
       assert_not_raw,           # Fail if path in raw zone
       assert_clean_zone,        # Fail if path NOT in clean zone
       assert_output_zone,       # Fail if path NOT in output zone
       assert_not_keyvault,      # Fail if path in keyvault zone
       assert_output_not_in_data,  # Fail if output under data/
   )
   # All raise ZoneViolationError

The Offline PHI Sanitizer
-------------------------

``scripts/security/phi_sanitizer.py`` runs offline during pipeline phase 3.
It uses a two-layer approach:

**Layer 1 — Field-Name-Aware Detection:**
  The authoritative layer for structured data. Field names are matched against
  the PHI rules registry (``phi_rules.py``) and the configured action
  (drop/pseudo/tokenize/jitter/cap/generalize) is applied.

**Layer 2 — Regex + Presidio Sweep:**
  Catches residual PHI in free-text fields. Runs blocking regex patterns
  first, then optional Presidio NER for supporting findings.

**Key constants:**

- ``DATE_JITTER_DAYS = 15`` — event dates shifted ±15 days
- ``AGE_CAP_THRESHOLD = 89`` — ages > 89 → ``"90+"``
- ``AGE_CAP_LABEL = "90+"``

**Output:**

- Clean JSONL → ``output/{STUDY}/trio_bundle/``
- Encrypted PHI-to-pseudonym mappings → ``output/{STUDY}/keyvault/``
- Audit report → ``output/{STUDY}/audit/``

The PHI Rules Registry
----------------------

``scripts/security/phi_rules.py`` provides jurisdiction-aware detection
patterns and field action rules.

**Supported jurisdictions:** ``IN`` (India DPDPA), ``US`` (HIPAA Safe Harbor).

**Accessor functions:**

.. code-block:: python

   from scripts.security.phi_rules import (
       get_blocking_patterns,  # High-confidence regex list
       get_warn_patterns,      # Warn-only regex list
       get_field_rules,        # Column action rules
   )

**Field actions:**

.. list-table::
   :header-rows: 1

   * - Action
     - Description
   * - ``drop``
     - Remove column entirely
   * - ``pseudo``
     - Hash-based pseudonymization
   * - ``tokenize``
     - Sequential token replacement
   * - ``jitter``
     - ±15 day date shift
   * - ``mask_year``
     - Retain year only
   * - ``cap``
     - Age > 89 → ``"90+"``
   * - ``generalize``
     - Reduce to category/region

The Query-Time PHI Gate
-----------------------

``scripts/security/phi_gate.py`` blocks PHI at query time. Called **twice**
per query: once on the user question, once on retrieved evidence.

.. code-block:: python

   from scripts.security.phi_gate import phi_gate_check, PHIGateResult

   result: PHIGateResult = phi_gate_check(
       text,
       jurisdiction="IN",
       use_presidio=True,
       threshold=0.5,
   )
   # result.blocked: bool
   # result.findings: tuple[str, ...]
   # result.jurisdiction: str

**Tier system:**

- **Blocking patterns** — high-confidence matches → query rejected
- **Warn patterns** — lower confidence → logged, not blocked

The AES-GCM Keyvault
---------------------

``scripts/security/vault.py`` stores encrypted PHI-to-pseudonym mappings.

**Encryption:** AES-256-GCM with fresh 12-byte nonce per save.

**Key resolution (priority order):**

1. Explicit argument
2. ``REPORTALIN_VAULT_KEY`` environment variable
3. ``.vault_key`` file

**Location:** ``output/{STUDY}/keyvault/`` — **never imported by api/,
rag/, or llm/.**

**Atomic writes:** temp file + ``Path.replace()`` to prevent corruption.

Clinical Allowlist
------------------

``scripts/security/clinical_allowlist.py`` suppresses false positives
from clinical terms that resemble PHI patterns.

**Three-layer guard:**

1. Term-level allowlist (e.g., "Death" is a clinical outcome, not a threat)
2. Context-aware pattern matching
3. Indian clinical death idiom handling (e.g., "expired" = "died")

Authentication
--------------

``scripts/security/auth_utils.py`` handles password management:

- **Argon2id hashing** (OWASP 2026 params: m=19456 KiB, t=2, p=1)
- Legacy SHA-256 migration — transparent upgrade on next login
- Constant-time comparison via ``hmac.compare_digest()``

**Roles:** ``rectifier`` (admin), ``analyst``, ``clinician``

PHI Audit Logging
-----------------

All PHI operations are logged via ``phi_audit_event()`` from
``scripts/utils/logging_system.py``.

**Rules:**

- Never log raw PHI text
- Log only: event type, finding count, field names, jurisdiction
- Structured format for compliance audit trails

Security File Map
-----------------

.. list-table::
   :header-rows: 1

   * - File
     - Purpose
   * - ``scripts/security/secure_env.py``
     - Filesystem zone enforcement
   * - ``scripts/security/phi_gate.py``
     - Query-time PHI blocker
   * - ``scripts/security/phi_rules.py``
     - Jurisdiction-aware patterns and field rules
   * - ``scripts/security/phi_sanitizer.py``
     - Offline two-layer de-identification
   * - ``scripts/security/vault.py``
     - AES-256-GCM encrypted mapping storage
   * - ``scripts/security/auth_utils.py``
     - Argon2id password hashing
