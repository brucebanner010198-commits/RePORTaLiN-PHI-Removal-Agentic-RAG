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
