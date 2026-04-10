Overview
========

What is RePORTaLiN?
-------------------

RePORTaLiN is a **single-study, privacy-first, local-first RAG system** for one
already-existing clinical research study. The system processes one fixed study
under ``data/raw/{STUDY_NAME}/`` and provides:

* **Data Dictionary Processing**: Automated loading and validation of the study data dictionary
* **Data Extraction**: Excel/CSV to JSONL conversion with validation
* **PDF Extraction**: Annotated PDF forms to structured JSONL
* **De-identification**: Country-aware two-layer PHI sanitization (field-name-aware + regex/Presidio)
* **Variable Registry**: Deterministic variable catalog with presence flags and warnings
* **Chunking**: Structure-aware chunking for retrieval
* **Pluggable LLM Interface**: User provides the LLM provider; system provides study-specific RAG, grounded retrieval, citations, and deterministic warnings
* **Security**: Encryption by default, secure key management, zone guards, and audit trails

The **user** provides the LLM (OpenAI, Anthropic, Google, Ollama).
The **system** provides extraction, sanitization, registry, chunking, vector DB,
retrieval, grounding, and deterministic warnings for the one active study.

.. note::

   Upload flow, multi-study support, and HPC deployment are **future work**
   (Phase 14). They are not part of the current active architecture.

Key Features
------------

Pipeline Architecture
~~~~~~~~~~~~~~~~~~~~~

RePORTaLiN follows a multi-stage data processing pipeline for one study:

1. **Dictionary Loading**: Parse data dictionaries from Excel/CSV files
2. **PDF Extraction**: Extract annotated PDFs to structured JSONL
3. **Dataset Extraction**: Extract Excel/CSV datasets to JSONL
4. **PHI Sanitization**: Two-layer sanitization (field-name-aware + regex/Presidio)
5. **Variable Registry**: Deterministic variable catalog with presence flags
6. **Chunking & Indexing**: Structure-aware chunking with FAISS + BM25 hybrid index
7. **Agentic RAG**: 5-node LangGraph agent with grounded Q&A, self-check, and tiered disclosure

Text Chunking
~~~~~~~~~~~~~~

The toolkit includes a text chunking system for:

* Breaking extracted data into processable text chunks
* PDF document chunking with section awareness
* Producing JSONL output for downstream search or LLM ingestion

The system uses FAISS (dense, MMR diversity) and BM25 (sparse keyword) hybrid
retrieval, powered by sentence-transformers embeddings.

LLM Integration
~~~~~~~~~~~~~~~

RePORTaLiN supports multiple LLM providers via ``init_chat_model()``:

* **OpenAI** (GPT-4o, GPT-4o-mini)
* **Anthropic** (Claude)
* **Google Generative AI** (Gemini)
* **Ollama** (local models)

Provider and model are configured in ``config/config.yaml`` under ``rag.llm_model``
and via ``LLM_PROVIDER`` / ``LLM_MODEL`` environment variables.

Use Cases
---------

RePORTaLiN is designed for:

* Clinical research teams analysing one study's data via grounded RAG
* Data managers requiring de-identified datasets with audit trails
* Researchers needing privacy-compliant, citation-backed answers
* Organizations needing regulatory-compliant data processing

Project Status
--------------

Current Version: |version|

The project is in **single-study mode** with all core components implemented:

* Extraction pipeline (dictionary, datasets, PDFs)
* PHI sanitization with audit reporting
* Trio bundle consolidation
* Vector index building (FAISS + BM25)
* Agentic RAG with 5-node LangGraph agent
* Self-improvement telemetry
* Tiered privacy disclosure
