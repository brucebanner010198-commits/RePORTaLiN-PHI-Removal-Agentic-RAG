Jurisdiction Configuration
=========================

RePORTaLiN supports jurisdiction-aware PHI detection and de-identification
rules. This document covers supported jurisdictions, configuration, and
extension.

.. contents:: On this page
   :local:
   :depth: 2

Supported Jurisdictions
-----------------------

.. list-table::
   :header-rows: 1

   * - Code
     - Regulation
     - Scope
   * - ``IN``
     - India DPDPA (Digital Personal Data Protection Act)
     - Default jurisdiction for Indo-VAP study
   * - ``US``
     - HIPAA Safe Harbor
     - US-based studies or collaborations

Configuration
-------------

**Environment variable (highest priority):**

.. code-block:: bash

   export PHI_JURISDICTION=IN

**config/config.yaml:**

.. code-block:: yaml

   security:
     jurisdiction: IN

**config.py constants:**

.. code-block:: python

   PHI_JURISDICTION = _get_env("PHI_JURISDICTION", "IN").upper()
   PHI_PRESIDIO_ENABLED = _get_env_bool("PHI_PRESIDIO_ENABLED", True)
   PHI_PRESIDIO_THRESHOLD = float(_get_env("PHI_PRESIDIO_THRESHOLD", "0.6"))

Architecture
------------

Multi-Phase Offline Sanitization
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The offline sanitizer (``scripts/security/phi_sanitizer.py``) uses
jurisdiction to select:

1. **Field rules** — which columns to drop, pseudo, tokenize, jitter, cap, or
   generalize
2. **Blocking patterns** — high-confidence regex patterns for the jurisdiction
3. **Warn patterns** — lower-confidence patterns logged but not blocked

Online PHI Gate
~~~~~~~~~~~~~~~

The query-time gate (``scripts/security/phi_gate.py``) loads
jurisdiction-specific patterns at runtime:

.. code-block:: python

   result = phi_gate_check(text, jurisdiction="IN")

Pattern Registry
~~~~~~~~~~~~~~~~

``scripts/security/phi_rules.py`` provides accessor functions:

.. code-block:: python

   get_blocking_patterns("IN")  # India-specific blocking patterns
   get_warn_patterns("US")      # US-specific warn patterns
   get_field_rules("IN")        # Column action rules for India

PHI Audit Logging
-----------------

Jurisdiction is recorded in every audit event:

.. code-block:: python

   phi_audit_event(
       event_type="gate_check",
       jurisdiction="IN",
       finding_count=2,
       # Never log raw PHI text
   )

Extending to a New Jurisdiction
--------------------------------

1. Add the jurisdiction code to ``SUPPORTED_JURISDICTIONS`` in
   ``scripts/security/phi_rules.py``
2. Define blocking patterns, warn patterns, and field rules for the new code
3. Add test cases in ``tests/security/``
4. Update this documentation
