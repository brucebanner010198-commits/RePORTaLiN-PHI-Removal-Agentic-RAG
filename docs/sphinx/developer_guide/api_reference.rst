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

Utility Modules
---------------

Logging System
~~~~~~~~~~~~~~

.. automodule:: scripts.utils.logging_system
   :members:
   :undoc-members:
   :show-inheritance:

Extraction Modules (continued)
------------------------------

Deduplication
~~~~~~~~~~~~~

.. automodule:: scripts.extraction.dedup
   :members:
   :undoc-members:
   :show-inheritance:

Dataset Cleanup
~~~~~~~~~~~~~~~

.. automodule:: scripts.extraction.dataset_cleanup
   :members:
   :undoc-members:
   :show-inheritance:

RAG Modules
-----------

Agent Graph
~~~~~~~~~~~

.. automodule:: scripts.rag.agent_graph
   :members:
   :undoc-members:
   :show-inheritance:

Agent Prompts
~~~~~~~~~~~~~

.. automodule:: scripts.rag.agent_prompts
   :members:
   :undoc-members:
   :show-inheritance:

Agent State
~~~~~~~~~~~

.. automodule:: scripts.rag.agent_state
   :members:
   :undoc-members:
   :show-inheritance:

Agent Tools
~~~~~~~~~~~

.. automodule:: scripts.rag.agent_tools
   :members:
   :undoc-members:
   :show-inheritance:

Tool Cache
~~~~~~~~~~

.. automodule:: scripts.rag.tool_cache
   :members:
   :undoc-members:
   :show-inheritance:

Web UI
~~~~~~

.. automodule:: scripts.rag.web_ui
   :members:
   :undoc-members:
   :show-inheritance:

CLI
~~~

.. automodule:: scripts.rag.cli
   :members:
   :undoc-members:
   :show-inheritance:

Telemetry
---------

.. automodule:: scripts.utils.telemetry
   :members:
   :undoc-members:
   :show-inheritance:

Indices and Tables
------------------

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
