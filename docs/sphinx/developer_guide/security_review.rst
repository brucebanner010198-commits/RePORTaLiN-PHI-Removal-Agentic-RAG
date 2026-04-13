Security Review Process
======================

Operational process for verifying RePORTaLiN security invariants.

.. contents:: On this page
   :local:
   :depth: 2

Invariant Verification Matrix
-----------------------------

Each review must verify all six invariants with code evidence:

.. list-table::
   :header-rows: 1

   * - #
     - Invariant
     - Verification method
   * - 1
     - Raw data never reaches the LLM
     - Grep ``rag/`` for raw-path imports; verify
       ``assert_not_raw()`` in agent tools
   * - 2
     - Only clean evidence sent to LLM
     - Trace ``agent_tools.py`` inputs; confirm zone guard calls
   * - 3
     - Keyvault never readable at runtime
     - Grep ``rag/`` for ``keyvault`` imports
   * - 4
     - PHI gate fires before every LLM call
     - Read ``agent_graph.py``; confirm PHI gate in system prompt and tool guards
   * - 5
     - Logs never contain raw PHI
     - Grep all ``logger.*`` calls for string interpolation of data variables
   * - 6
     - Agent tools hard-fail on raw data
     - Confirm ``assert_not_raw()`` + ``assert_output_zone()`` in agent tool functions

Code-Level Review
-----------------

For each review, check:

- **Fixed issues** — document what was found and corrected
- **Verified — no action needed** — confirm existing protections are intact
- **Accepted deviations** — document any intentional exceptions with rationale

Dependency Vulnerability Review
-------------------------------

Process (do not hardcode specific package versions — they change):

1. Run ``uv run pip-audit`` to scan for known CVEs
2. For each finding, determine if the vulnerability is reachable in our usage
3. If reachable: ``uv lock --upgrade-package <pkg> && uv sync --all-groups``
4. If not reachable or no fix available: document as accepted deviation
5. Re-run ``uv run pip-audit`` to confirm resolution

Security updates: ``uv lock --upgrade && uv sync --all-groups``

Prompt Integrity
----------------

Verify system prompts enforce:

- RAG-grounded responses only (no invented variables)
- PHI denial (names, birthdates, raw IDs)
- Staff information denial
- Prompt injection resistance
- Date drop reminders for clinical dates (columns removed, not jittered)
- ``"90+"`` age cap handling in code blocks

Operational Recommendations
---------------------------

- Run ``make ci`` before every release
- Run ``uv run pip-audit`` weekly or before releases
- Review ``phi_audit_event()`` log outputs for anomalies
- Verify ``.gitignore`` covers ``data/raw/``, ``output/*/keyvault/``,
  ``.vault_key``, and all sensitive paths
