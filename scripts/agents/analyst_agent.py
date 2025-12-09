"""
Analyst Agent

LangGraph-based agent for data analysis code generation and execution.
Routes requests to appropriate tools (code interpreter, visualization, export).
"""

import sys
from pathlib import Path
from typing import Optional, Dict, Any, List, Literal, TypedDict, Annotated
from datetime import datetime
import json
import operator

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# LangGraph imports
try:
    from langgraph.graph import StateGraph, END
    from langgraph.prebuilt import ToolNode
    LANGGRAPH_AVAILABLE = True
except ImportError:
    LANGGRAPH_AVAILABLE = False
    StateGraph = None
    END = None


class AnalystState(TypedDict):
    """State for the analyst agent workflow."""
    # User request
    query: str

    # Data context
    available_datasets: List[str]
    data_schema: Optional[Dict[str, Any]]

    # Generated code
    generated_code: Optional[str]
    code_explanation: Optional[str]

    # Execution results
    execution_result: Optional[Dict[str, Any]]
    execution_error: Optional[str]

    # Output artifacts
    artifacts: Annotated[List[Dict[str, Any]], operator.add]

    # Workflow state
    intent: Optional[str]
    retry_count: int
    max_retries: int
    messages: Annotated[List[Dict[str, Any]], operator.add]


class AnalystAgent:
    """
    Agent for data analysis tasks.

    Capabilities:
    - Code generation for data analysis
    - Safe code execution in sandbox
    - Visualization generation
    - Data export

    Uses LangGraph for workflow orchestration.
    """

    # Supported analysis intents
    INTENTS = {
        "describe": "Generate descriptive statistics",
        "visualize": "Create data visualization",
        "filter": "Filter or subset data",
        "aggregate": "Aggregate or summarize data",
        "export": "Export data to file",
        "compute": "Perform calculations",
        "correlate": "Analyze correlations",
        "compare": "Compare groups or variables"
    }

    # Code templates for common operations
    CODE_TEMPLATES = {
        "describe": '''
import pandas as pd

# Load the dataset
df = pd.read_csv("{dataset_path}")

# Generate descriptive statistics
description = df.describe(include='all')
print(description.to_string())

# Additional info
print("\\nDataset Shape:", df.shape)
print("\\nColumn Types:")
print(df.dtypes)
print("\\nMissing Values:")
print(df.isnull().sum())
''',
        "visualize_histogram": '''
import pandas as pd
import matplotlib.pyplot as plt

# Load the dataset
df = pd.read_csv("{dataset_path}")

# Create histogram
fig, ax = plt.subplots(figsize=(10, 6))
df["{column}"].hist(ax=ax, bins=30, edgecolor='black')
ax.set_xlabel("{column}")
ax.set_ylabel("Frequency")
ax.set_title("Distribution of {column}")
plt.tight_layout()
plt.savefig("{output_path}")
print(f"Plot saved to {output_path}")
''',
        "visualize_scatter": '''
import pandas as pd
import matplotlib.pyplot as plt

# Load the dataset
df = pd.read_csv("{dataset_path}")

# Create scatter plot
fig, ax = plt.subplots(figsize=(10, 6))
ax.scatter(df["{x_column}"], df["{y_column}"], alpha=0.6)
ax.set_xlabel("{x_column}")
ax.set_ylabel("{y_column}")
ax.set_title("{x_column} vs {y_column}")
plt.tight_layout()
plt.savefig("{output_path}")
print(f"Plot saved to {output_path}")
''',
        "filter": '''
import pandas as pd

# Load the dataset
df = pd.read_csv("{dataset_path}")

# Apply filter
filtered_df = df[{filter_condition}]

print(f"Original rows: {{len(df)}}")
print(f"Filtered rows: {{len(filtered_df)}}")
print("\\nFiltered data preview:")
print(filtered_df.head(10).to_string())

# Save filtered data
filtered_df.to_csv("{output_path}", index=False)
print(f"\\nFiltered data saved to {output_path}")
''',
        "aggregate": '''
import pandas as pd

# Load the dataset
df = pd.read_csv("{dataset_path}")

# Perform aggregation
aggregated = df.groupby("{group_by}").agg({agg_dict})
print("Aggregated Results:")
print(aggregated.to_string())

# Save results
aggregated.to_csv("{output_path}")
print(f"\\nResults saved to {output_path}")
''',
        "correlate": '''
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns

# Load the dataset
df = pd.read_csv("{dataset_path}")

# Select numeric columns
numeric_df = df.select_dtypes(include=['number'])

# Compute correlation matrix
corr_matrix = numeric_df.corr()
print("Correlation Matrix:")
print(corr_matrix.to_string())

# Create heatmap
fig, ax = plt.subplots(figsize=(12, 10))
sns.heatmap(corr_matrix, annot=True, cmap='coolwarm', center=0, ax=ax)
ax.set_title("Correlation Heatmap")
plt.tight_layout()
plt.savefig("{output_path}")
print(f"\\nHeatmap saved to {output_path}")
'''
    }

    def __init__(
        self,
        llm_adapter: Optional[Any] = None,
        sandbox_executor: Optional[Any] = None,
        allowed_datasets: Optional[List[Path]] = None,
        output_dir: Optional[Path] = None
    ):
        """
        Initialize the analyst agent.

        Args:
            llm_adapter: LLM adapter for code generation
            sandbox_executor: Sandbox for code execution
            allowed_datasets: List of allowed dataset paths
            output_dir: Directory for output files
        """
        self.llm = llm_adapter
        self.sandbox = sandbox_executor
        self.allowed_datasets = allowed_datasets or []
        self.output_dir = output_dir or Path("./output")
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Build workflow graph if LangGraph available
        self.graph = self._build_graph() if LANGGRAPH_AVAILABLE else None

    def _build_graph(self) -> Optional[StateGraph]:
        """Build the LangGraph workflow."""
        if not LANGGRAPH_AVAILABLE:
            return None

        # Create workflow
        workflow = StateGraph(AnalystState)

        # Add nodes
        workflow.add_node("classify_intent", self._classify_intent)
        workflow.add_node("generate_code", self._generate_code)
        workflow.add_node("execute_code", self._execute_code)
        workflow.add_node("handle_error", self._handle_error)
        workflow.add_node("format_output", self._format_output)

        # Set entry point
        workflow.set_entry_point("classify_intent")

        # Add edges
        workflow.add_edge("classify_intent", "generate_code")
        workflow.add_conditional_edges(
            "generate_code",
            self._should_execute,
            {
                "execute": "execute_code",
                "skip": "format_output"
            }
        )
        workflow.add_conditional_edges(
            "execute_code",
            self._check_execution,
            {
                "success": "format_output",
                "error": "handle_error"
            }
        )
        workflow.add_conditional_edges(
            "handle_error",
            self._should_retry,
            {
                "retry": "generate_code",
                "give_up": "format_output"
            }
        )
        workflow.add_edge("format_output", END)

        return workflow.compile()

    def _classify_intent(self, state: AnalystState) -> Dict[str, Any]:
        """Classify the user's intent."""
        query = state["query"].lower()

        # Simple keyword-based classification
        intent = "compute"  # default

        if any(w in query for w in ["describe", "summary", "statistics", "stats"]):
            intent = "describe"
        elif any(w in query for w in ["plot", "chart", "graph", "visualize", "histogram", "scatter"]):
            intent = "visualize"
        elif any(w in query for w in ["filter", "where", "subset", "select rows"]):
            intent = "filter"
        elif any(w in query for w in ["group", "aggregate", "sum", "mean", "count by"]):
            intent = "aggregate"
        elif any(w in query for w in ["export", "save", "download"]):
            intent = "export"
        elif any(w in query for w in ["correlat", "relationship"]):
            intent = "correlate"
        elif any(w in query for w in ["compare", "difference", "between"]):
            intent = "compare"

        return {
            "intent": intent,
            "messages": [{
                "role": "system",
                "content": f"Classified intent: {intent}"
            }]
        }

    def _generate_code(self, state: AnalystState) -> Dict[str, Any]:
        """Generate Python code for the analysis task."""
        intent = state.get("intent", "describe")
        query = state["query"]
        datasets = state.get("available_datasets", [])

        # Select dataset (first available or from query)
        dataset_path = datasets[0] if datasets else "data.csv"

        # Generate output path
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # Use template if available, otherwise generate with LLM
        if intent == "describe" and not self.llm:
            code = self.CODE_TEMPLATES["describe"].format(
                dataset_path=dataset_path
            )
            explanation = "Generate descriptive statistics for the dataset."

        elif intent == "visualize" and not self.llm:
            output_path = self.output_dir / f"plot_{timestamp}.png"
            # Determine visualization type
            if "histogram" in query.lower() or "distribution" in query.lower():
                column = self._extract_column_name(query, state.get("data_schema"))
                code = self.CODE_TEMPLATES["visualize_histogram"].format(
                    dataset_path=dataset_path,
                    column=column or "value",
                    output_path=str(output_path)
                )
            else:
                code = self.CODE_TEMPLATES["visualize_scatter"].format(
                    dataset_path=dataset_path,
                    x_column="x",
                    y_column="y",
                    output_path=str(output_path)
                )
            explanation = "Create visualization from the data."

        elif intent == "correlate" and not self.llm:
            output_path = self.output_dir / f"correlation_{timestamp}.png"
            code = self.CODE_TEMPLATES["correlate"].format(
                dataset_path=dataset_path,
                output_path=str(output_path)
            )
            explanation = "Compute correlation matrix and generate heatmap."

        elif self.llm:
            # Use LLM for code generation
            code, explanation = self._generate_code_with_llm(
                query, intent, datasets, state.get("data_schema")
            )
        else:
            # Fallback to describe
            code = self.CODE_TEMPLATES["describe"].format(
                dataset_path=dataset_path
            )
            explanation = "Analyzing the dataset."

        return {
            "generated_code": code,
            "code_explanation": explanation,
            "messages": [{
                "role": "assistant",
                "content": f"Generated code for: {explanation}"
            }]
        }

    def _generate_code_with_llm(
        self,
        query: str,
        intent: str,
        datasets: List[str],
        schema: Optional[Dict[str, Any]]
    ) -> tuple:
        """Generate code using LLM."""
        prompt = f"""Generate Python code for the following data analysis task.

Task: {query}
Intent: {intent}
Available datasets: {', '.join(datasets) if datasets else 'data.csv'}
Schema: {json.dumps(schema, indent=2) if schema else 'Unknown'}

Requirements:
1. Use pandas for data manipulation
2. Use matplotlib/seaborn for visualization
3. Include error handling
4. Print results to stdout
5. Save any plots/exports to the output directory

Generate ONLY the Python code, no explanations.
"""
        try:
            # Synchronous generation
            import asyncio
            response = asyncio.run(self.llm.generate(prompt, max_tokens=1000))

            # Extract code from response
            code = self._extract_code_from_response(response)
            explanation = f"LLM-generated code for: {intent}"

            return code, explanation
        except Exception as e:
            # Fallback to template
            return self.CODE_TEMPLATES["describe"].format(
                dataset_path=datasets[0] if datasets else "data.csv"
            ), f"Fallback code (LLM error: {e})"

    def _extract_code_from_response(self, response: str) -> str:
        """Extract Python code from LLM response."""
        # Look for code blocks
        if "```python" in response:
            start = response.find("```python") + 9
            end = response.find("```", start)
            return response[start:end].strip()
        elif "```" in response:
            start = response.find("```") + 3
            end = response.find("```", start)
            return response[start:end].strip()
        return response.strip()

    def _extract_column_name(
        self,
        query: str,
        schema: Optional[Dict[str, Any]]
    ) -> Optional[str]:
        """Extract column name from query."""
        if schema and "columns" in schema:
            columns = schema["columns"]
            query_lower = query.lower()
            for col in columns:
                if col.lower() in query_lower:
                    return col
        return None

    def _should_execute(self, state: AnalystState) -> str:
        """Determine if code should be executed."""
        if state.get("generated_code"):
            return "execute"
        return "skip"

    def _execute_code(self, state: AnalystState) -> Dict[str, Any]:
        """Execute the generated code in sandbox."""
        code = state.get("generated_code", "")

        if not code:
            return {
                "execution_error": "No code to execute",
                "messages": [{"role": "system", "content": "No code generated"}]
            }

        if not self.sandbox:
            # No sandbox available - return code only
            return {
                "execution_result": {
                    "status": "not_executed",
                    "reason": "No sandbox executor configured",
                    "code": code
                },
                "messages": [{
                    "role": "system",
                    "content": "Code generated but not executed (no sandbox)"
                }]
            }

        try:
            result = self.sandbox.execute(code)

            return {
                "execution_result": result,
                "execution_error": None if result.get("success") else result.get("error"),
                "messages": [{
                    "role": "system",
                    "content": f"Execution {'succeeded' if result.get('success') else 'failed'}"
                }]
            }
        except Exception as e:
            return {
                "execution_error": str(e),
                "messages": [{
                    "role": "system",
                    "content": f"Execution error: {e}"
                }]
            }

    def _check_execution(self, state: AnalystState) -> str:
        """Check execution result."""
        if state.get("execution_error"):
            return "error"
        return "success"

    def _handle_error(self, state: AnalystState) -> Dict[str, Any]:
        """Handle execution errors."""
        error = state.get("execution_error", "Unknown error")
        retry_count = state.get("retry_count", 0)

        return {
            "retry_count": retry_count + 1,
            "messages": [{
                "role": "system",
                "content": f"Error (attempt {retry_count + 1}): {error}"
            }]
        }

    def _should_retry(self, state: AnalystState) -> str:
        """Determine if should retry after error."""
        retry_count = state.get("retry_count", 0)
        max_retries = state.get("max_retries", 2)

        if retry_count < max_retries:
            return "retry"
        return "give_up"

    def _format_output(self, state: AnalystState) -> Dict[str, Any]:
        """Format the final output."""
        result = state.get("execution_result", {})
        error = state.get("execution_error")
        code = state.get("generated_code", "")
        explanation = state.get("code_explanation", "")

        artifacts = []

        # Check for generated files
        if result and result.get("success"):
            output = result.get("stdout", "")

            # Look for saved files in output
            for line in output.split("\n"):
                if "saved to" in line.lower():
                    # Extract file path
                    parts = line.split("saved to")
                    if len(parts) > 1:
                        file_path = parts[1].strip()
                        artifacts.append({
                            "type": "file",
                            "path": file_path,
                            "created_at": datetime.now().isoformat()
                        })

        return {
            "artifacts": artifacts,
            "messages": [{
                "role": "assistant",
                "content": self._build_response(result, error, explanation)
            }]
        }

    def _build_response(
        self,
        result: Optional[Dict[str, Any]],
        error: Optional[str],
        explanation: str
    ) -> str:
        """Build human-readable response."""
        if error:
            return f"I encountered an error while executing the analysis:\n\n```\n{error}\n```\n\nPlease check your query and try again."

        if result and result.get("success"):
            output = result.get("stdout", "")
            return f"**Analysis Complete**\n\n{explanation}\n\n**Results:**\n```\n{output}\n```"

        if result and result.get("status") == "not_executed":
            return f"**Code Generated** (not executed)\n\n{explanation}\n\nSandbox execution is not available. Here is the generated code:\n\n```python\n{result.get('code', '')}\n```"

        return f"Analysis completed. {explanation}"

    async def analyze(
        self,
        query: str,
        datasets: Optional[List[str]] = None,
        schema: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Run analysis for a query.

        Args:
            query: User's analysis request
            datasets: Available dataset paths
            schema: Data schema information

        Returns:
            Analysis result with code, output, and artifacts
        """
        # Initialize state
        initial_state: AnalystState = {
            "query": query,
            "available_datasets": datasets or [str(p) for p in self.allowed_datasets],
            "data_schema": schema,
            "generated_code": None,
            "code_explanation": None,
            "execution_result": None,
            "execution_error": None,
            "artifacts": [],
            "intent": None,
            "retry_count": 0,
            "max_retries": 2,
            "messages": []
        }

        if self.graph:
            # Run through LangGraph workflow
            final_state = self.graph.invoke(initial_state)
        else:
            # Fallback: run steps manually
            state = initial_state
            state.update(self._classify_intent(state))
            state.update(self._generate_code(state))

            if state.get("generated_code"):
                state.update(self._execute_code(state))

            state.update(self._format_output(state))
            final_state = state

        return {
            "query": query,
            "intent": final_state.get("intent"),
            "code": final_state.get("generated_code"),
            "explanation": final_state.get("code_explanation"),
            "result": final_state.get("execution_result"),
            "error": final_state.get("execution_error"),
            "artifacts": final_state.get("artifacts", []),
            "messages": final_state.get("messages", [])
        }

    def analyze_sync(
        self,
        query: str,
        datasets: Optional[List[str]] = None,
        schema: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Synchronous wrapper for analyze."""
        import asyncio
        return asyncio.run(self.analyze(query, datasets, schema))


# Export
__all__ = ["AnalystAgent", "AnalystState"]
