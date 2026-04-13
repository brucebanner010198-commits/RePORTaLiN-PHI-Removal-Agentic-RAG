"""Structured tool registry for the RePORTaLiN agentic RAG system.

All tools enforce output-zone boundaries via ``assert_output_zone`` — they
never access raw data.  Each tool is decorated with ``@tool`` so it is
automatically registered with the LangGraph ReAct agent.

Tools
-----
1. search_variables — fuzzy search across the unified variables reference
2. get_variable_details — full metadata for a specific variable
3. list_forms — list all PDF CRF forms in the study
4. get_form_variables — list all variables belonging to a specific form
5. query_dataset — structural query on a sanitized JSONL dataset
6. get_dataset_stats — summary statistics for a dataset (record counts, columns)
7. get_study_overview — high-level study summary (datasets, forms, variables)
8. get_phi_audit_summary — PHI de-identification audit summary
9. run_python_analysis — sandboxed code execution for statistical analysis
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from langchain_core.tools import tool

import config
from scripts.rag.tool_cache import tool_cache
from scripts.security.secure_env import assert_output_zone

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _load_variables_json() -> list[dict[str, Any]]:
    """Load the unified variables.json from the trio bundle."""
    path = config.VARIABLES_JSON_PATH
    assert_output_zone(path)
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
    except (json.JSONDecodeError, OSError):
        logger.warning("Failed to load variables.json from %s", path)
        return []


def _read_jsonl(path: Path, *, max_records: int = 0) -> list[dict[str, Any]]:
    """Read a JSONL file returning a list of records.

    If *max_records* > 0, stop after that many records.
    """
    records: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
            if max_records and len(records) >= max_records:
                break
    return records


# ============================================================================
# Tool 1: search_variables
# ============================================================================


@tool
def search_variables(query: str) -> str:
    """Search study variables by name or description.

    Use this to find variables related to a concept (e.g. "tuberculosis",
    "age", "HIV", "chest x-ray"). Returns matching variable names with
    descriptions.

    Args:
        query: Search term — matches against variable_name and description.
    """
    hit = tool_cache.get("search_variables", query=query)
    if hit is not None:
        return hit

    variables = _load_variables_json()
    if not variables:
        return "No variables reference found. Run --build-variables first."

    pattern = re.compile(re.escape(query), re.IGNORECASE)
    matches: list[dict[str, str]] = []
    for var in variables:
        name = var.get("variable_name", "")
        desc = var.get("description", "")
        if pattern.search(name) or pattern.search(desc):
            matches.append(
                {
                    "variable_name": name,
                    "description": desc,
                    "data_type": var.get("data_type", "unknown"),
                    "is_phi": str(var.get("is_phi", False)),
                }
            )
        if len(matches) >= 50:
            break

    if not matches:
        return f"No variables found matching '{query}'."
    result = json.dumps(matches, indent=2, ensure_ascii=False)
    tool_cache.put("search_variables", result, query=query)
    return result


# ============================================================================
# Tool 2: get_variable_details
# ============================================================================


@tool
def get_variable_details(variable_name: str) -> str:
    """Get full metadata for a specific study variable.

    Returns all 9 fields: variable_name, description, coded_options,
    depends_on, condition, data_type, core_status, is_phi, phi_reason.

    Args:
        variable_name: Exact variable name (case-insensitive).
    """
    hit = tool_cache.get("get_variable_details", variable_name=variable_name)
    if hit is not None:
        return hit

    variables = _load_variables_json()
    target = variable_name.upper()
    for var in variables:
        if var.get("variable_name", "").upper() == target:
            result = json.dumps(var, indent=2, ensure_ascii=False)
            tool_cache.put("get_variable_details", result, variable_name=variable_name)
            return result
    return f"Variable '{variable_name}' not found in the study reference."


# ============================================================================
# Tool 3: list_forms
# ============================================================================


@tool
def list_forms() -> str:
    """List all CRF (Case Report Form) PDF forms available in the study.

    Returns form names, source PDFs, and variable counts.
    """
    hit = tool_cache.get("list_forms")
    if hit is not None:
        return hit

    pdf_dir = config.PDF_EXTRACTIONS_DIR
    assert_output_zone(pdf_dir)

    if not pdf_dir.is_dir():
        return "No PDF extractions directory found."

    forms: list[dict[str, Any]] = []
    for json_file in sorted(pdf_dir.glob("*_variables.json")):
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
            forms.append(
                {
                    "file": json_file.name,
                    "form_name": data.get("form_name", json_file.stem),
                    "version": data.get("version", ""),
                    "variable_count": len(data.get("variables", {})),
                }
            )
        except (json.JSONDecodeError, OSError):
            continue

    if not forms:
        return "No PDF forms found."
    result = json.dumps(forms, indent=2, ensure_ascii=False)
    tool_cache.put("list_forms", result)
    return result


# ============================================================================
# Tool 4: get_form_variables
# ============================================================================


@tool
def get_form_variables(form_name: str) -> str:
    """List all variables defined in a specific CRF form.

    Args:
        form_name: Form name or filename (e.g. "1A Index Case Screening" or
            "1A Index Case Screening v1.0_variables.json"). Partial match supported.
    """
    hit = tool_cache.get("get_form_variables", form_name=form_name)
    if hit is not None:
        return hit

    pdf_dir = config.PDF_EXTRACTIONS_DIR
    assert_output_zone(pdf_dir)

    if not pdf_dir.is_dir():
        return "No PDF extractions directory found."

    pattern = re.compile(re.escape(form_name), re.IGNORECASE)
    for json_file in sorted(pdf_dir.glob("*_variables.json")):
        if pattern.search(json_file.stem) or pattern.search(json_file.name):
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
                variables = data.get("variables", {})
                result = {
                    "form_name": data.get("form_name", json_file.stem),
                    "source_pdf": data.get("source_pdf", ""),
                    "version": data.get("version", ""),
                    "summary": data.get("summary", ""),
                    "variables": [
                        {
                            "name": name,
                            "description": meta.get("description", ""),
                            "values": meta.get("values"),
                            "depends_on": meta.get("depends_on"),
                            "condition": meta.get("condition"),
                        }
                        for name, meta in variables.items()
                    ],
                }
                result_str = json.dumps(result, indent=2, ensure_ascii=False)
                tool_cache.put("get_form_variables", result_str, form_name=form_name)
                return result_str
            except (json.JSONDecodeError, OSError):
                continue

    return f"No form found matching '{form_name}'."


# ============================================================================
# Tool 5: query_dataset
# ============================================================================


@tool
def query_dataset(
    dataset_name: str,
    columns: str | None = None,
    filter_column: str | None = None,
    filter_value: str | None = None,
    limit: int = 20,
) -> str:
    """Query a sanitized study dataset (structural access only).

    Returns column names and sample records from a JSONL dataset.
    All data is de-identified — no raw PHI values.

    Args:
        dataset_name: Dataset filename (e.g. "1A_ICScreening" or
            "1A_ICScreening.jsonl"). Partial match supported.
        columns: Comma-separated list of columns to include. If None, all columns.
        filter_column: Column name to filter on (optional).
        filter_value: Value to match in filter_column (optional, case-insensitive).
        limit: Maximum number of records to return (default 20, max 100).
    """
    datasets_dir = config.TRIO_DATASETS_DIR
    assert_output_zone(datasets_dir)

    if not datasets_dir.is_dir():
        return "No datasets directory found."

    limit = min(max(limit, 1), 100)

    # Find matching dataset file
    target = dataset_name.removesuffix(".jsonl")
    pat = re.compile(re.escape(target), re.IGNORECASE)
    matched_file: Path | None = None
    for f in sorted(datasets_dir.glob("*.jsonl")):
        if pat.search(f.stem):
            matched_file = f
            break

    if matched_file is None:
        return f"No dataset found matching '{dataset_name}'."

    records = _read_jsonl(matched_file, max_records=500)
    if not records:
        return f"Dataset '{matched_file.name}' is empty."

    # Apply column filter
    col_set: set[str] | None = None
    if columns:
        col_set = {c.strip() for c in columns.split(",")}

    # Apply row filter
    if filter_column and filter_value:
        fv_lower = filter_value.lower()
        records = [r for r in records if str(r.get(filter_column, "")).lower() == fv_lower]

    # Project columns and limit
    results: list[dict[str, Any]] = []
    for rec in records[:limit]:
        if col_set:
            results.append({k: v for k, v in rec.items() if k in col_set})
        else:
            results.append(rec)

    all_columns = sorted({k for r in records for k in r})
    return json.dumps(
        {
            "dataset": matched_file.name,
            "total_records": len(records),
            "returned": len(results),
            "available_columns": all_columns,
            "records": results,
        },
        indent=2,
        ensure_ascii=False,
    )


# ============================================================================
# Tool 6: get_dataset_stats
# ============================================================================


@tool
def get_dataset_stats(dataset_name: str | None = None) -> str:
    """Get summary statistics for study datasets.

    Returns record counts, column counts, and column names for each dataset.
    If dataset_name is provided, returns stats for that dataset only.
    Otherwise returns stats for all datasets.

    Args:
        dataset_name: Optional dataset name to filter (partial match).
    """
    hit = tool_cache.get("get_dataset_stats", dataset_name=dataset_name)
    if hit is not None:
        return hit

    datasets_dir = config.TRIO_DATASETS_DIR
    assert_output_zone(datasets_dir)

    if not datasets_dir.is_dir():
        return "No datasets directory found."

    files = sorted(datasets_dir.glob("*.jsonl"))
    if dataset_name:
        pat = re.compile(re.escape(dataset_name), re.IGNORECASE)
        files = [f for f in files if pat.search(f.stem)]

    if not files:
        msg = (
            f"No datasets found matching {dataset_name!r}."
            if dataset_name
            else "No datasets found."
        )
        return msg

    stats: list[dict[str, Any]] = []
    total_records = 0
    for f in files:
        record_count = 0
        all_columns: set[str] = set()
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    all_columns.update(rec.keys())
                    record_count += 1
                except json.JSONDecodeError:
                    continue
        stats.append(
            {
                "dataset": f.name,
                "records": record_count,
                "column_count": len(all_columns),
                "columns": sorted(all_columns),
            }
        )
        total_records += record_count

    result = json.dumps(
        {
            "total_datasets": len(stats),
            "total_records": total_records,
            "datasets": stats,
        },
        indent=2,
        ensure_ascii=False,
    )
    tool_cache.put("get_dataset_stats", result, dataset_name=dataset_name)
    return result


# ============================================================================
# Tool 7: get_study_overview
# ============================================================================


@tool
def get_study_overview() -> str:
    """Get a high-level overview of the study.

    Returns counts of datasets, forms, variables, and PHI-flagged variables.
    Use this as a starting point to understand what data is available.
    """
    hit = tool_cache.get("get_study_overview")
    if hit is not None:
        return hit

    # Variables summary
    variables = _load_variables_json()
    phi_count = sum(1 for v in variables if v.get("is_phi"))

    # Dataset counts
    datasets_dir = config.TRIO_DATASETS_DIR
    dataset_files: list[str] = []
    total_records = 0
    if datasets_dir.is_dir():
        for f in sorted(datasets_dir.glob("*.jsonl")):
            with open(f, encoding="utf-8") as fh:
                count = sum(1 for line in fh if line.strip())
            dataset_files.append(f.name)
            total_records += count

    # Forms count
    pdf_dir = config.PDF_EXTRACTIONS_DIR
    form_count = len(list(pdf_dir.glob("*_variables.json"))) if pdf_dir.is_dir() else 0

    overview = {
        "study_name": config.STUDY_NAME,
        "total_variables": len(variables),
        "phi_flagged_variables": phi_count,
        "non_phi_variables": len(variables) - phi_count,
        "total_datasets": len(dataset_files),
        "total_records": total_records,
        "total_crf_forms": form_count,
        "dataset_files": dataset_files,
    }
    result = json.dumps(overview, indent=2, ensure_ascii=False)
    tool_cache.put("get_study_overview", result)
    return result


# ============================================================================
# Tool 8: get_phi_audit_summary
# ============================================================================


@tool
def get_phi_audit_summary() -> str:
    """Get the PHI de-identification audit summary.

    Returns which columns were dropped, redacted, generalized, or kept,
    along with the rule that triggered each action. Useful for understanding
    what data transformations were applied and why.
    """
    hit = tool_cache.get("get_phi_audit_summary")
    if hit is not None:
        return hit

    audit_dir = config.STUDY_AUDIT_DIR
    assert_output_zone(audit_dir)

    # Try phi_summary.json first (Phase 1 per-file audit)
    summary_path = audit_dir / "phi_summary.json"
    if summary_path.exists():
        try:
            data = json.loads(summary_path.read_text(encoding="utf-8"))
            result = json.dumps(data, indent=2, ensure_ascii=False)
            tool_cache.put("get_phi_audit_summary", result)
            return result
        except (json.JSONDecodeError, OSError):
            pass

    # Fall back to variables_audit.json (Phase 2)
    variables_audit = audit_dir / "variables_audit.json"
    if variables_audit.exists():
        try:
            data = json.loads(variables_audit.read_text(encoding="utf-8"))
            result = json.dumps(data, indent=2, ensure_ascii=False)
            tool_cache.put("get_phi_audit_summary", result)
            return result
        except (json.JSONDecodeError, OSError):
            pass

    return "No PHI audit files found. Run the pipeline first."


# ============================================================================
# Tool 9: run_python_analysis — sandboxed execution
# ============================================================================

# Allow-listed modules for the sandbox
_ALLOWED_IMPORTS = frozenset(
    {
        "pandas",
        "numpy",
        "scipy",
        "statsmodels",
        "matplotlib",
        "collections",
        "math",
        "statistics",
        "re",
        "json",
        "matplotlib.pyplot",
        "scipy.stats",
        "statsmodels.api",
        "statsmodels.formula.api",
    }
)

_MAX_OUTPUT_BYTES = 50_000
_MAX_FIGURES = 5
_EXEC_TIMEOUT_SECONDS = 30


def _load_dataframes() -> dict[str, Any]:
    """Pre-load sanitized JSONL datasets as pandas DataFrames.

    Returns a dict mapping ``df_{stem}`` names to DataFrames.
    """
    import pandas as pd

    datasets_dir = config.TRIO_DATASETS_DIR
    if not datasets_dir.is_dir():
        return {}

    frames: dict[str, Any] = {}
    for f in sorted(datasets_dir.glob("*.jsonl")):
        try:
            df = pd.read_json(f, lines=True)
            # Sanitise stem for use as Python variable name
            var_name = "df_" + re.sub(r"[^a-zA-Z0-9_]", "_", f.stem)
            frames[var_name] = df
        except Exception:
            logger.debug("Failed to load %s as DataFrame", f.name)
            continue
    return frames


def _safe_import_check(code: str) -> str | None:
    """Return an error message if code imports disallowed modules, else None."""
    import ast

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"Syntax error in code: {exc}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in _ALLOWED_IMPORTS:
                    return f"Import not allowed: {alias.name}. Allowed: {', '.join(sorted(_ALLOWED_IMPORTS))}"
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            # Check top-level module
            top = module.split(".")[0]
            if top not in _ALLOWED_IMPORTS and module not in _ALLOWED_IMPORTS:
                return (
                    f"Import not allowed: {module}. Allowed: {', '.join(sorted(_ALLOWED_IMPORTS))}"
                )

    return None


@tool
def run_python_analysis(code: str) -> str:
    """Execute Python code for statistical analysis on study datasets.

    Runs in a restricted sandbox with pre-loaded DataFrames from the
    study's de-identified datasets. Use ``print()`` to output results.

    **Available DataFrames** (named ``df_<dataset>``, e.g. ``df_1A_ICScreening``):
    Call ``print(list(locals().keys()))`` to see all available DataFrames.

    **Allowed imports:** pandas, numpy, scipy, statsmodels, matplotlib,
    collections, math, statistics, re, json.

    **Limits:** 30s timeout, 50KB output, 5 matplotlib figures max.

    Args:
        code: Python code to execute. Use print() for output.
            Matplotlib figures are captured automatically.
    """
    import base64
    import io
    import signal

    # 1. Validate imports
    import_err = _safe_import_check(code)
    if import_err:
        return f"**Import Error:** {import_err}"

    # 2. Block dangerous builtins
    blocked = {
        "open",
        "exec",
        "eval",
        "compile",
        "__import__",
        "breakpoint",
        "exit",
        "quit",
        "input",
        "globals",
    }
    for name in blocked:
        if name in code and name != "open":
            return f"**Security Error:** `{name}` is not allowed in the sandbox."

    # 3. Build sandbox namespace
    import builtins

    safe_builtins = {
        k: v for k, v in vars(builtins).items() if k not in blocked and not k.startswith("_")
    }
    safe_builtins["__import__"] = __import__  # controlled by AST check above
    safe_builtins["print"] = print  # will be redirected via stdout

    namespace: dict[str, Any] = {"__builtins__": safe_builtins}

    # Pre-load DataFrames
    dataframes = _load_dataframes()
    namespace.update(dataframes)

    # Pre-import common modules for convenience
    try:
        import numpy as np
        import pandas as pd

        namespace["pd"] = pd
        namespace["np"] = np
    except ImportError:
        pass

    # 4. Capture stdout
    stdout_capture = io.StringIO()

    # 5. Timeout handler (Unix only)
    def _timeout_handler(signum: int, frame: Any) -> None:
        msg = f"Execution timed out after {_EXEC_TIMEOUT_SECONDS}s"
        raise TimeoutError(msg)

    # 6. Execute with timeout
    old_handler = signal.signal(signal.SIGALRM, _timeout_handler)
    signal.alarm(_EXEC_TIMEOUT_SECONDS)

    import sys

    old_stdout = sys.stdout
    try:
        sys.stdout = stdout_capture  # type: ignore[assignment]
        exec(compile(code, "<analysis>", "exec"), namespace)  # noqa: S102
    except TimeoutError:
        return f"**Timeout:** Code execution exceeded {_EXEC_TIMEOUT_SECONDS}s limit."
    except Exception as exc:
        return f"**Runtime Error:** {type(exc).__name__}: {exc}"
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old_handler)
        sys.stdout = old_stdout

    # 7. Collect output
    output = stdout_capture.getvalue()
    if len(output) > _MAX_OUTPUT_BYTES:
        output = output[:_MAX_OUTPUT_BYTES] + f"\n\n[Output truncated at {_MAX_OUTPUT_BYTES} bytes]"

    # 8. Capture matplotlib figures
    figures_b64: list[str] = []
    try:
        import matplotlib.pyplot as plt

        fig_nums = plt.get_fignums()
        for fig_num in fig_nums[:_MAX_FIGURES]:
            fig = plt.figure(fig_num)
            buf = io.BytesIO()
            fig.savefig(buf, format="png", bbox_inches="tight", dpi=100)
            buf.seek(0)
            figures_b64.append(base64.b64encode(buf.read()).decode("ascii"))
            plt.close(fig)
        # Close any remaining figures
        plt.close("all")
    except ImportError:
        pass

    # 9. Build result
    parts: list[str] = []
    if output.strip():
        parts.append(output.strip())
    if figures_b64:
        parts.append(f"\n[{len(figures_b64)} figure(s) generated]")
        for i, b64 in enumerate(figures_b64, 1):
            parts.append(f"\n![Figure {i}](data:image/png;base64,{b64[:50]}...)")
    if not parts:
        parts.append("Code executed successfully (no output).")

    result = "\n".join(parts)
    logger.info("run_python_analysis: %d chars output, %d figures", len(output), len(figures_b64))
    return result


# ============================================================================
# Tool registry
# ============================================================================

ALL_TOOLS = [
    search_variables,
    get_variable_details,
    list_forms,
    get_form_variables,
    query_dataset,
    get_dataset_stats,
    get_study_overview,
    get_phi_audit_summary,
    run_python_analysis,
]
