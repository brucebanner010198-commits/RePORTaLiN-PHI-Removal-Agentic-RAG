Frequently Asked Questions
===========================

General Questions
-----------------

What is RePORTaLiN?
~~~~~~~~~~~~~~~~~~~

RePORTaLiN is a **single-study, privacy-first, local-first RAG system** for one
already-existing clinical research study. It processes one fixed study under
``data/raw/{STUDY_NAME}/`` and provides extraction, sanitization, chunking,
retrieval, and grounded Q&A. The user provides the LLM; the system provides
study-specific RAG context.

Who should use RePORTaLiN?
~~~~~~~~~~~~~~~~~~~~~~~~~~~

* Clinical research teams analysing one study's data via grounded RAG
* Data managers requiring de-identified datasets with audit trails
* Researchers needing privacy-compliant, citation-backed answers
* Organizations needing regulatory-compliant data processing

What data formats does it support?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* **Input**: PDF (annotated case report forms), Excel (.xlsx, .xls), CSV
* **Output**: Excel, CSV, JSON, Parquet

Installation & Setup
--------------------

What are the system requirements?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* Python 3.11 or higher (3.13 recommended)
* 8GB RAM minimum (16GB recommended)
* 2GB disk space for application and dependencies
* macOS, Linux, or Windows operating system

How do I install RePORTaLiN?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   # Install uv (if not already installed)
   curl -LsSf https://astral.sh/uv/install.sh | sh

   # Clone and setup
   git clone https://github.com/solomonsjoseph/RePORTaLiN-RAG.git
   cd RePORTaLiN
   make quickstart    # Syncs dependencies and launches the app

Or manually:

.. code-block:: bash

   uv sync            # Install dependencies
   make pipeline      # Run the data processing pipeline

See :doc:`installation` for detailed instructions.

Do I need an API key?
~~~~~~~~~~~~~~~~~~~~~

Yes, you need an API key for the LLM provider (OpenAI, Anthropic, etc.) to use the data extraction features. Add your key to the `.env` file:

.. code-block:: bash

   OPENAI_API_KEY=your_api_key_here

Using the Pipeline
------------------

How do I run the pipeline?
~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   python main.py

Or run individual stages:

.. code-block:: bash

   python scripts/load_dictionary.py
   python main.py --process-datasets

Can I run only part of the pipeline?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Yes! Each stage can be run independently. Use the Makefile for convenience:

.. code-block:: bash

   make dictionary    # Load dictionary only
   make extract-datasets  # Extract + sanitize datasets
   make pipeline      # Full pipeline (extract → sanitize → index)

How long does processing take?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Processing time depends on:

* Number of documents (PDF pages or Excel rows)
* LLM provider and model speed
* System resources

Typical processing rates:

* Dictionary loading: <1 minute for most studies
* Data extraction: 1-5 seconds per PDF page
* De-identification: <1 second per record (PHI sanitizer)

Data Extraction
---------------

What types of data can be extracted?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* Structured form fields (text, numbers, dates)
* Checkboxes and radio buttons
* Tables and grids
* Free-text responses

How accurate is the extraction?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Accuracy depends on:

* PDF quality (searchable vs. scanned)
* Form complexity
* LLM model used

Typical accuracy:

* Structured fields: 95%+ with GPT-4
* Free text: 90%+ with proper validation
* Handwritten (with OCR): 70-90%

Can I validate extraction results?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Yes! The pipeline includes:

* Automatic validation against data dictionary
* Manual review reports
* Error logs for problematic records

.. code-block:: python

   from scripts.extraction.dataset_pipeline import extract_datasets_to_session_tmp

   result = extract_datasets_to_session_tmp()
   print(f"Extracted {result['total_records']} records")

De-identification
-----------------

What privacy regulations are supported?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* **HIPAA** (USA): Health Insurance Portability and Accountability Act
* **GDPR** (EU): General Data Protection Regulation
* **PDPA** (Singapore): Personal Data Protection Act

Configure the region in `config.py`:

.. code-block:: python

   COMPLIANCE_REGION = "USA"  # or "EU", "Singapore"

What PII is removed?
~~~~~~~~~~~~~~~~~~~~

Direct identifiers:

* Names
* ID numbers
* Contact information
* Geographic locations (below region level)

Quasi-identifiers:

* Dates (shifted by random offset)
* Ages (binned)
* Detailed locations (generalized)

Can I customize PHI detection patterns?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Yes! Add custom patterns and field rules in ``scripts/security/phi_rules.py``.
The sanitizer (``scripts/security/phi_sanitizer.py``) consumes these rules
automatically using a multi-phase approach:

* **Phase 1–2** — File exclusion and column drops
* **Phase 3** — Sequential tokenization (subject IDs)
* **Phase 4** — Field-name-aware pseudonymization (authoritative for structured data)
* **Phase 5** — Date drop (clinical dates removed), age capping, DOB/mortality masking
* **Phase 6** — Regex + optional Presidio sweep (for remaining free-text PHI)

Is de-identification reversible?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

No, by design. De-identification is one-way to ensure privacy. The mapping between original and de-identified data is stored securely and separately from the de-identified dataset.

Vector Database
---------------

What is the chunking pipeline used for?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* Breaking extracted data into text chunks for downstream processing
* Producing JSONL suitable for ingestion by an external search backend
* Providing context windows for LLM extraction

.. note::

   FAISS indexing and sentence-transformers are planned for a future phase.
   ``make build-index`` will chunk clean JSONL, embed with sentence-transformers,
   and write a FAISS ``IndexFlatIP`` index once implemented.

How do I chunk clean JSONL?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. note::

   Chunking and indexing are planned for a future phase.  Once available, the
   commands below will work:

.. code-block:: bash

   # Full pipeline (extract → sanitize → chunk)
   make pipeline STUDY=Indo-VAP

   # Just the chunking step (planned)
   # make build-index STUDY=Indo-VAP

How do I add a custom search backend?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. note::

   The retrieval subsystem (``scripts/rag/``) is planned for a future phase.

The ``retrieve_evidence`` function (planned in ``scripts/rag/evidence_retriever.py``)
will perform similarity search over the index built by
``make build-index``. To add a different backend, implement a retrieval
adapter and wire it into the evidence retriever. See the developer guide
for architecture details.

Troubleshooting
---------------

The pipeline fails with "API key not found"
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Add your API key to the `.env` file:

.. code-block:: bash

   OPENAI_API_KEY=your_key_here

Extraction is very slow
~~~~~~~~~~~~~~~~~~~~~~~~

Try:

* Use a faster LLM model (e.g., GPT-3.5 instead of GPT-4)
* Increase batch size: ``EXTRACTION_BATCH_SIZE = 100``
* Enable caching for repeated extractions

I'm getting validation errors
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Check:

* Data dictionary field definitions
* Source data quality
* Field type mappings

Review the validation report:

.. code-block:: bash

   cat output/validation_report.txt

Memory errors during processing
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Try:

* Reduce batch size: ``EXTRACTION_BATCH_SIZE = 50``
* Process in smaller chunks
* Increase available system RAM

Development & Contributing
--------------------------

How can I contribute?
~~~~~~~~~~~~~~~~~~~~~

See :doc:`../developer_guide/contributing` for contribution guidelines.

How do I report bugs?
~~~~~~~~~~~~~~~~~~~~~~

Open an issue on GitHub with:

* Detailed description
* Steps to reproduce
* Error messages and logs
* System information

Where can I get help?
~~~~~~~~~~~~~~~~~~~~~

* **Documentation**: https://reportalin.readthedocs.io
* **GitHub Issues**: https://github.com/solomonsjoseph/RePORTaLiN-RAG/issues
* **Email**: support@reportalin.org

Performance & Scaling
---------------------

Can it handle large datasets?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Yes! The pipeline is designed for:

* Hundreds of PDF forms
* Thousands of Excel records
* Multi-gigabyte databases

Use batch processing and parallel execution for large datasets.

Can I run it on a server?
~~~~~~~~~~~~~~~~~~~~~~~~~~

Yes! RePORTaLiN can run:

* On local machines
* On remote servers (via SSH)
* In Docker containers
* On cloud platforms (AWS, GCP, Azure)

Is there a GUI?
~~~~~~~~~~~~~~~

Not currently. RePORTaLiN is a command-line tool. A web interface is planned for future releases.

Licensing & Usage
-----------------

What license is RePORTaLiN under?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Check the LICENSE file in the repository for licensing information.

Can I use it for commercial purposes?
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Check the specific license terms. Contact the maintainers for commercial licensing inquiries.

Can I modify the code?
~~~~~~~~~~~~~~~~~~~~~~~

Yes, if permitted by the license. Contributions back to the project are welcome!

Next Steps
----------

* Read the :doc:`quickstart` guide
* Explore :doc:`data_pipeline` for detailed pipeline documentation
* Check :doc:`configuration` for all configuration options
