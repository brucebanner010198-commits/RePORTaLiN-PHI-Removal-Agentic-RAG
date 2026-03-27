Configuration
=============

RePORTaLiN configuration is managed through the `config.py` file and environment variables.

Configuration Files
-------------------

config.py
~~~~~~~~~

The main configuration file contains all pipeline settings:

.. code-block:: python

   from config import Config

   config = Config()

Environment Variables
~~~~~~~~~~~~~~~~~~~~~

Sensitive information should be stored in a `.env` file (not committed to version control):

.. code-block:: bash

   # .env file
   OPENAI_API_KEY=your_api_key_here
   ANTHROPIC_API_KEY=your_api_key_here
   LLM_PROVIDER=openai

Configuration Options
---------------------

Path Configuration
~~~~~~~~~~~~~~~~~~

Configure input/output paths for the pipeline:

* ``INPUT_PATH``: Directory containing source data files
* ``OUTPUT_PATH``: Directory for processed output files
* ``LOG_PATH``: Directory for log files
* ``DICT_PATH``: Directory containing data dictionary files

Example:

.. code-block:: python

   INPUT_PATH = "data/raw/Indo-VAP/datasets"
   OUTPUT_PATH = "output"
   LOG_PATH = "logs"
   DICT_PATH = "data/raw/Indo-VAP/data_dictionary"

LLM Configuration
~~~~~~~~~~~~~~~~~

Configure the language model provider and settings:

* ``LLM_PROVIDER``: Provider name ("openai", "anthropic", etc.)
* ``LLM_MODEL``: Specific model to use
* ``LLM_TEMPERATURE``: Sampling temperature (0.0-1.0)
* ``LLM_MAX_TOKENS``: Maximum tokens in response

Example:

.. code-block:: python

   LLM_PROVIDER = "openai"
   LLM_MODEL = "gpt-4"
   LLM_TEMPERATURE = 0.0
   LLM_MAX_TOKENS = 4096

Chunking Configuration
~~~~~~~~~~~~~~~~~~~~~~

Configure text chunking settings for the FAISS-backed retrieval pipeline:

* ``CHUNK_SIZE``: Size of text chunks for downstream processing
* ``CHUNK_OVERLAP``: Overlap between chunks

Example:

.. code-block:: python

   CHUNK_SIZE = 512
   CHUNK_OVERLAP = 64

.. note::

   FAISS and sentence-transformers were re-added in v0.13 (Phase 10).
   See ``config.py`` for ``EMBEDDING_MODEL`` and ``EMBEDDING_BATCH_SIZE``
   settings that control the embedding and indexing pipeline.

De-identification Configuration
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Configure PII removal and privacy settings:

* ``DEIDENTIFY_ENABLED``: Enable/disable de-identification
* ``COMPLIANCE_REGION``: Regulatory region ("USA", "EU", "Singapore")
* ``DATE_SHIFT_DAYS``: Number of days to shift dates
* ``HASH_SALT``: Salt for identifier hashing

Example:

.. code-block:: python

   DEIDENTIFY_ENABLED = True
   COMPLIANCE_REGION = "USA"
   DATE_SHIFT_DAYS = 365
   HASH_SALT = "secure_random_salt"

Logging Configuration
~~~~~~~~~~~~~~~~~~~~~

Configure logging behavior:

* ``LOG_LEVEL``: Logging level ("DEBUG", "INFO", "WARNING", "ERROR")
* ``LOG_FORMAT``: Format string for log messages
* ``LOG_TO_FILE``: Enable file logging
* ``LOG_TO_CONSOLE``: Enable console logging

Example:

.. code-block:: python

   LOG_LEVEL = "INFO"
   LOG_TO_FILE = True
   LOG_TO_CONSOLE = True

Advanced Configuration
----------------------

Custom Validators
~~~~~~~~~~~~~~~~~

Add custom validation rules for specific fields:

.. code-block:: python

   from scripts.load_dictionary import add_custom_validator

   def validate_tb_status(value):
       valid_statuses = ["active", "latent", "treated", "negative"]
       return value.lower() in valid_statuses

   add_custom_validator("tb_status", validate_tb_status)

Custom PHI Detection Patterns
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

PHI detection rules are managed centrally in
``scripts/security/phi_rules.py``, which provides a jurisdiction-aware
registry of field-name patterns, regex patterns, and Presidio entity types
for each supported jurisdiction (e.g. ``IN``, ``US``).

The sanitizer (``scripts/security/phi_sanitizer.py``) uses a multi-phase approach:

* **Layer 1** — Field-name-aware detection (authoritative for structured data)
* **Layer 2** — Regex + Presidio sweep (for remaining free-text PHI)

To add a new jurisdiction or custom patterns, see :doc:`/phi_jurisdiction`.

Environment-Specific Configuration
-----------------------------------

Development Environment
~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   # .env.development
   LOG_LEVEL=DEBUG
   LLM_PROVIDER=openai
   DEIDENTIFY_ENABLED=False

Production Environment
~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   # .env.production
   LOG_LEVEL=WARNING
   LLM_PROVIDER=openai
   DEIDENTIFY_ENABLED=True
   COMPLIANCE_REGION=USA

Testing Environment
~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   # .env.test
   LOG_LEVEL=DEBUG
   LLM_PROVIDER=mock
   INPUT_PATH=tests/fixtures
   OUTPUT_PATH=tests/output

Best Practices
--------------

1. **Never commit `.env` files**: Add `.env` to `.gitignore`
2. **Use environment-specific configs**: Maintain separate configs for dev/test/prod
3. **Document custom settings**: Add comments explaining non-obvious settings
4. **Validate on startup**: Check that required settings are present
5. **Use secure secrets**: Store API keys and sensitive data securely

Troubleshooting
---------------

Common Configuration Issues
~~~~~~~~~~~~~~~~~~~~~~~~~~~

**Missing API Keys**

Error: "LLM_API_KEY not found in environment"

Solution: Add your API key to the `.env` file

**Invalid Paths**

Error: "Input directory not found"

Solution: Ensure all paths in `config.py` exist and are accessible

**Chunk Output Issues**

Error: "No chunked output produced"

Solution: Run ``make pipeline`` and check ``CHUNK_SIZE`` / ``CHUNK_OVERLAP`` values
