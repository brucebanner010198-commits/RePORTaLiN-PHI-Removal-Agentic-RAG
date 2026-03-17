API Reference
=============

This page provides comprehensive API documentation for all public modules, classes, and functions in RePORTaLiN.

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

Pipeline Scripts
----------------

Dictionary Loading
~~~~~~~~~~~~~~~~~~

.. automodule:: scripts.load_dictionary
   :members:
   :undoc-members:
   :show-inheritance:

Data Extraction
~~~~~~~~~~~~~~~

.. automodule:: scripts.extract_data
   :members:
   :undoc-members:
   :show-inheritance:

De-identification
~~~~~~~~~~~~~~~~~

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

Zone Guard
~~~~~~~~~~

.. automodule:: scripts.security.zone_guard
   :members:
   :undoc-members:
   :show-inheritance:

Keyvault
~~~~~~~~

.. automodule:: scripts.security.keyvault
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

Clean Chunker
~~~~~~~~~~~~~

.. automodule:: scripts.vector_db.clean_chunker
   :members:
   :undoc-members:
   :show-inheritance:

.. note::
   FAISS ``IndexFlatIP`` and sentence-transformers were re-added in v0.13.
   See ``scripts/vector_db/embedder.py`` for the embedding and indexing module.

PDF Chunking
~~~~~~~~~~~~

.. automodule:: scripts.vector_db.pdf_chunking
   :members:
   :undoc-members:
   :show-inheritance:

JSONL Chunking
~~~~~~~~~~~~~~

.. automodule:: scripts.vector_db.jsonl_chunking_nl
   :members:
   :undoc-members:
   :show-inheritance:

LLM Adapters
------------

Base Adapter
~~~~~~~~~~~~

.. automodule:: scripts.llm.base_adapter
   :members:
   :undoc-members:
   :show-inheritance:

Indices and Tables
------------------

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
