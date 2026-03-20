# Local Run Guide

## Purpose
This is the local run guide for the current single-study system of RePORTaLiN v2.0.
It explains how to run the data extraction pipeline, index building, and the Streamlit UI locally.

## Prerequisites
- **Dependency Setup:** Ensure `uv` is installed, and run `uv sync` to install required dependencies.
- **Study Location:** Place your study data in `data/raw/{STUDY_NAME}/` (e.g., `data/raw/Indo-VAP/`).
- **Model Setup:** Ensure you have the required GGUF model in `models/` (e.g., `qwen2-0_5b-instruct-q4_k_m.gguf`).
- **Config:** A valid `config/config.yaml` is present and valid.

## Exact commands

Run the following commands strictly in this order to validate a full run:

1. **Extract Data:** Build the database extraction, PDF processing, and cleaned artifacts:
   ```bash
   make pipeline
   ```

2. **Build Index:** Generate chunks and construct the FAISS vector index:
   ```bash
   make build-index
   ```

3. **Run Streamlit App:** Launch the user interface locally:
   ```bash
   make app
   ```

*(Alternatively, `make serve` can launch the backend FastAPI independently, but `make app` bundles what is needed for the local UI validation).*

## Expected artifact locations

After running `make pipeline` and `make build-index`, these exact paths will be populated (using `Indo-VAP` as the study example):

- **Dictionary outputs:** `output/Indo-VAP/clean/Indo-VAP_Dictionary.csv`
- **Cleaned datasets:** `output/Indo-VAP/clean/`
- **PDF extractions:** `output/Indo-VAP/clean/` (text extracted from forms)
- **Variables registry:** `output/Indo-VAP/clean/variables_registry.json`
- **Chunks:** `output/Indo-VAP/chunks/chunks.jsonl`
- **FAISS index:** `output/Indo-VAP/index/faiss_index.bin`
- **Chunk map:** `output/Indo-VAP/index/chunk_map.json`

## Expected validation checkpoints
When the UI is launched via `make app`:
1. **UI Login:** A user can seamlessly log in with valid credentials configured in `config/users.json`.
2. **Chat Rendering:** Users will arrive directly at the single-study chat interface. Submitting a query will successfully contact the LLM and render an answer.
3. **Citations & Warnings:** The context used to generate the answer will display as valid citations, and any LLM warnings (hallucination checks, uncertainty) will render visually.

## Known limitations
- The bundled small GGUF model (0.5B parameters) may have lower answer quality or weaker JSON formatting consistency compared to larger cloud models.
- Current scope is strictly **single-study only**.
- High-Performance Computing (HPC) / Slurm deployment is considered future work.
- In-UI Upload flow is considered future work.

# Local Run Guide

> Active local-run guide normalized on 2026-03-20.
>
> This document describes the current single-study local workflow for
> RePORTaLiN. It aligns with the active `Makefile`, current output-zone model,
> and API + Streamlit runtime split.

---

## Purpose

Use this guide to run the local pipeline, build the FAISS index, and launch the
current application surfaces for one active study.

The local runtime is single-study only and expects study inputs under:

```text
data/raw/{STUDY_NAME}/
```

---

## Prerequisites

| Requirement | Check |
|---|---|
| `uv` installed | `uv --version` |
| Dependencies synced | `uv sync --all-groups` |
| Study source tree present | `data/raw/{STUDY_NAME}/datasets/`, `annotated_pdfs/`, `data_dictionary/` |
| Provider setup present | Environment variables or `config/config.yaml` configured for the selected provider |
| Optional local GGUF model present | Required only when using `llamacpp` |

Example `uv` install command:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Quick environment check:

```bash
make version
```

---

## Canonical local commands

### Full local quickstart

This is the current best path for a fresh local run:

```bash
make quickstart
```

Current behavior:

1. sync dependencies,
2. run the extraction/sanitization/registry/chunk pipeline,
3. build the FAISS index, and
4. launch FastAPI and Streamlit locally.

### Step-by-step local run

Run these in order when you want explicit control:

1. **Run the pipeline**

   ```bash
   make pipeline
   ```

2. **Build the index**

   ```bash
   make build-index
   ```

3. **Launch the local services**

   ```bash
   make local
   ```

### Service-specific commands

```bash
make serve   # FastAPI only   → http://localhost:8000
make app     # Streamlit only → http://localhost:8501
```

Use `make app` only when the API is already running or when you are testing the
Streamlit surface independently. For the normal local stack, `make local` is
more accurate because the chat and variables pages are API-backed.

---

## Expected output locations

After `make pipeline` and `make build-index`, processed artifacts should be
under the study-scoped output zone:

```text
output/{STUDY_NAME}/
├── clean/
│   ├── jsonl/
│   │   ├── datasets/cleaned/
│   │   ├── data_dictionary_mappings/
│   │   └── pdf_extractions/
│   ├── audit/
│   └── variables/
├── chunks/
└── index/
```

Common artifacts include:

- clean dataset JSONL under `output/{STUDY_NAME}/trio_bundle/datasets/`
- dictionary JSONL under `output/{STUDY_NAME}/trio_bundle/data_dictionary_mappings/`
- PDF extraction JSONL under `output/{STUDY_NAME}/trio_bundle/pdf_extractions/`
- variable outputs under `output/{STUDY_NAME}/variables/`
- chunk JSONL under `output/{STUDY_NAME}/chunks/`
- FAISS artifacts under `output/{STUDY_NAME}/index/`

Important boundary rule:

- raw source data remains under `data/raw/`
- processed artifacts belong under `output/`
- only clean-zone artifacts should feed retrieval and indexing

---

## Expected validation checkpoints

### Authentication

- Login page renders successfully.
- Valid credentials from `config/users.json` allow access.
- Session state is populated without storing a plaintext password.

### Chat surface

- The user lands in the API-backed chat page.
- A submitted question reaches FastAPI successfully.
- The response renders answer text plus any warnings returned by the query pipeline.

### Citations and variable metadata

- Citation blocks render when evidence citations are returned.
- Variable warnings render when returned.
- Plot/table suggestions render when returned.

### Variables page

- Variable search works through FastAPI.
- Exact variable lookup returns JSON detail for known variables.

---

## Debug and troubleshooting

### Verbose mode

```bash
make debug
VERBOSE=1 make pipeline
VERBOSE=1 make serve
```

### If the study is not detected

Ensure this exists:

```text
data/raw/{STUDY_NAME}/
├── datasets/
├── annotated_pdfs/
└── data_dictionary/
```

### If the index is missing

```bash
make pipeline
make build-index
```

### If the Streamlit UI opens but chat fails

The API is likely not reachable. Start the full stack:

```bash
make local
```

### If provider calls fail

Check the selected provider configuration in `config/config.yaml` or
environment variables.

Examples:

```bash
export OPENAI_API_KEY=...
export ANTHROPIC_API_KEY=...
export GOOGLE_API_KEY=...
export OLLAMA_BASE_URL=http://localhost:11434
export GGUF_MODEL_PATH=models/qwen2-0_5b-instruct-q4_k_m.gguf
```

---

## Known limitations

- The runtime is single-study only.
- Small local GGUF models may produce weaker answer quality and weaker JSON formatting consistency than larger hosted models.
- Real answer quality still depends on the selected provider/model, the processed study artifacts, and retrieval quality.
- HPC / Slurm deployment is not part of the active local run contract.
- In-UI upload flow is not part of the active local run contract.
