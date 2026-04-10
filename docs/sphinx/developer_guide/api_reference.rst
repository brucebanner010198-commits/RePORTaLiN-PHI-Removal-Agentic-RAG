API Reference
=============

This page documents the active public module surface for the current
RePORTaLiN runtime using Sphinx ``automodule`` directives.

The options used below are part of Sphinx autodoc's documented module
introspection surface:

- ``:members:`` includes documented members.
- ``:undoc-members:`` also includes members without docstrings.
- ``:show-inheritance:`` shows inheritance details where applicable.

Core Modules
------------

Configuration
~~~~~~~~~~~~~

.. automodule:: config
   :members:
   :undoc-members:
   :show-inheritance:

Main Pipeline
~~~~~~~~~~~~~

.. automodule:: main
   :members:
   :undoc-members:
   :show-inheritance:

Version
~~~~~~~

.. automodule:: __version__
   :members:
   :undoc-members:
   :show-inheritance:

Extraction Modules
------------------

Dictionary Loading
~~~~~~~~~~~~~~~~~~

.. automodule:: scripts.extraction.load_dictionary
   :members:
   :undoc-members:
   :show-inheritance:

Dataset Extraction
~~~~~~~~~~~~~~~~~~

.. automodule:: scripts.extraction.dataset_pipeline
   :members:
   :undoc-members:
   :show-inheritance:

PDF Extraction
~~~~~~~~~~~~~~

.. automodule:: scripts.extraction.extract_pdf_data
   :members:
   :undoc-members:
   :show-inheritance:

Security Modules
----------------

PHI Sanitizer
~~~~~~~~~~~~~

.. automodule:: scripts.security.phi_sanitizer
   :members:
   :undoc-members:
   :show-inheritance:

PHI Gate
~~~~~~~~

.. automodule:: scripts.security.phi_gate
   :members:
   :undoc-members:
   :show-inheritance:

PHI Rules
~~~~~~~~~

.. automodule:: scripts.security.phi_rules
   :members:
   :undoc-members:
   :show-inheritance:

Secure Environment (Zone Guard)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. automodule:: scripts.security.secure_env
   :members:
   :undoc-members:
   :show-inheritance:

Keyvault
~~~~~~~~

.. automodule:: scripts.security.vault
   :members:
   :undoc-members:
   :show-inheritance:

Auth Utilities
~~~~~~~~~~~~~~

.. automodule:: scripts.security.auth_utils
   :members:
   :undoc-members:
   :show-inheritance:

Utility Modules
---------------

Logging System
~~~~~~~~~~~~~~

.. automodule:: scripts.utils.logging_system
   :members:
   :undoc-members:
   :show-inheritance:

Vector Database
---------------

.. note::

   The ``scripts.vector_db`` package is **planned for a future phase** and
   is not yet implemented. The ``automodule`` directives below are commented
   out until the modules exist.

Clean Chunker
~~~~~~~~~~~~~

.. Planned — uncomment when scripts/vector_db/clean_chunker.py exists:
..
..    .. automodule:: scripts.vector_db.clean_chunker
..       :members:
..       :undoc-members:
..       :show-inheritance:

PDF Chunking
~~~~~~~~~~~~

.. Planned — uncomment when scripts/vector_db/pdf_chunking.py exists:
..
..    .. automodule:: scripts.vector_db.pdf_chunking
..       :members:
..       :undoc-members:
..       :show-inheritance:

Embedder / Indexing
~~~~~~~~~~~~~~~~~~~

.. Planned — uncomment when scripts/vector_db/embedder.py exists:
..
..    .. automodule:: scripts.vector_db.embedder
..       :members:
..       :undoc-members:
..       :show-inheritance:

RAG Modules
-----------

.. note::

   The ``scripts.rag`` package is **planned for a future phase** and is not
   yet implemented.

Evidence Retriever
~~~~~~~~~~~~~~~~~~

.. Planned — uncomment when scripts/rag/evidence_retriever.py exists:
..
..    .. automodule:: scripts.rag.evidence_retriever
..       :members:
..       :undoc-members:
..       :show-inheritance:

LLM Modules
-----------

.. note::

   The ``scripts.llm`` package is **planned for a future phase** and is not
   yet implemented.

Base Adapter
~~~~~~~~~~~~

.. Planned — uncomment when scripts/llm/base_adapter.py exists:
..
..    .. automodule:: scripts.llm.base_adapter
..       :members:
..       :undoc-members:
..       :show-inheritance:

Provider Utilities
~~~~~~~~~~~~~~~~~~

.. Planned — uncomment when scripts/llm/_provider_utils.py exists:
..
..    .. automodule:: scripts.llm._provider_utils
..       :members:
..       :undoc-members:
..       :show-inheritance:

LLM Client
~~~~~~~~~~

.. Planned — uncomment when scripts/llm/llm_client.py exists:
..
..    .. automodule:: scripts.llm.llm_client
..       :members:
..       :undoc-members:
..       :show-inheritance:

Prompt Pack
~~~~~~~~~~~

.. Planned — uncomment when scripts/llm/prompt_pack.py exists:
..
..    .. automodule:: scripts.llm.prompt_pack
..       :members:
..       :undoc-members:
..       :show-inheritance:

API Modules
-----------

.. note::

   The ``scripts.api`` package is **planned for a future phase** and is not
   yet implemented.

FastAPI App
~~~~~~~~~~~

.. Planned — uncomment when scripts/api/app.py exists:
..
..    .. automodule:: scripts.api.app
..       :members:
..       :undoc-members:
..       :show-inheritance:

Query Pipeline
~~~~~~~~~~~~~~

.. Planned — uncomment when scripts/api/query_pipeline.py exists:
..
..    .. automodule:: scripts.api.query_pipeline
..       :members:
..       :undoc-members:
..       :show-inheritance:

Indices and Tables
------------------

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
