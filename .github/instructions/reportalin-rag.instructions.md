---
applyTo: '**'
---

Goal
Take one clinical research study's raw data (spreadsheets, PDFs, data dictionaries) and turn it into a private, searchable knowledge base that a researcher can chat with using an AI — all while automatically removing sensitive patient information (PHI/PII) so it's safe and compliant with privacy laws across 14 countries.

Step-by-Step Execution
Load the Data Dictionary (Step 0)

Read the study's Excel data dictionary that defines what each field/variable means, its data type, and validation rules.
Convert it into structured JSON for use by later steps.
Extract Raw Datasets (Step 1)

Read the study's Excel spreadsheets (patient records, lab results, etc.).
Convert them into JSONL (one JSON record per line) in a secure temporary workspace — raw data never touches the final output folder.
Extract Annotated PDFs (Step 1b)

Parse annotated PDF clinical forms (e.g., case report forms).
Convert them into structured JSONL so the content is machine-readable.
Build the Trio Bundle (Step 2)

Combine the three data sources — dictionary, PDFs, and datasets — into a single "Trio" bundle skeleton that the rest of the pipeline can work with uniformly.
Remove Patient-Identifiable Information / PHI Sanitization (Step 3)

Run a two-layer de-identification process:
Layer 1: Field-name-aware detection (knows that a column named "patient_name" is sensitive).
Layer 2: Regex + Presidio NLP sweep (catches things like phone numbers, dates of birth, addresses in free text).
Replace real values with pseudonyms (fake but consistent replacements).
Encrypt the real-to-fake mappings using AES-256 encryption and store them in a keyvault.
Output "clean" JSONL that is safe to use downstream.
Build Variable Registry & Form Schemas (Step 4)

Create a catalog of every variable in the study, noting which data source(s) contain it (dictionary, PDF, dataset).
Build per-form schemas that fuse dictionary definitions with PDF field structures — this helps the AI understand what each form looks like.
Chunk the Clean Data (Step 5)

Break the clean JSONL records into smaller, overlapping text "chunks" suitable for search/retrieval.
This covers all three sources (datasets, PDFs, dictionary).
Build the Search Index (Step 6)

Run each chunk through a sentence-transformer embedding model to get a vector representation.
Store all vectors in a FAISS index (a fast similarity-search database).
This is what powers the "find relevant context" part of RAG.
Answer Questions via RAG (Runtime)

A researcher asks a question through the Streamlit web UI or FastAPI endpoint.
The system retrieves the most relevant chunks from the FAISS index.
Those chunks are passed as context to whichever LLM the user configured (OpenAI, Anthropic, Google, Ollama, or a local llama.cpp model).
The LLM generates a grounded answer with citations back to the study data.
A PHI gate ensures no sensitive information leaks into responses.
In short: Raw clinical study files → structured data → strip out patient info → chunk into searchable pieces → build a vector index → let researchers ask questions and get AI-powered, privacy-safe, citation-backed answers.


stop working on test unless the real run is happening and verified by the user. The test run is meant to validate the pipeline end-to-end with a small sample of data, but it should not be repeated unnecessarily once the real run is successful. The real run will process the entire dataset and produce the final outputs for research use which then be verified and if any changes would be needed, they can be made and the real run can be re-executed. The test run is a one-time check to ensure everything is set up correctly before committing to the full processing of the data. Once the real run is successful, the test run can be considered complete and does not need to be repeated unless there are changes to the pipeline or data that require re-validation.
