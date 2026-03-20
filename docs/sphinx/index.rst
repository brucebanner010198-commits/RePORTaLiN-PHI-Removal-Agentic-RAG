.. RePORTaLiN documentation root document

RePORTaLiN Documentation
========================

**RePORTaLiN** is a single-study, privacy-first, local-first RAG system for
clinical research data. The current runtime extracts study artifacts, sanitizes
PHI, builds a deterministic variable registry, chunks clean evidence, builds a
FAISS index, and serves grounded question answering through FastAPI and
Streamlit.

This root page acts as the documentation welcome page and the root of the
project toctree.

Contents
--------

.. toctree::
   :maxdepth: 2
   :caption: User Guide

   user_guide/index

.. toctree::
   :maxdepth: 2
   :caption: Developer Guide

   developer_guide/index

Reference
---------

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
