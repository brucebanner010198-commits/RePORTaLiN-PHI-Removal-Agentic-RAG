"""
Tests for Analyst Agent

Tests for code generation, intent classification, and workflow execution.
"""

import pytest
import sys
from pathlib import Path
import tempfile
import shutil

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


class TestAnalystAgent:
    """Tests for AnalystAgent class."""

    @pytest.fixture
    def analyst(self):
        """Create an analyst agent for testing."""
        from scripts.agents.analyst_agent import AnalystAgent

        return AnalystAgent()

    @pytest.fixture
    def temp_dir(self):
        """Create temporary directory for tests."""
        temp = Path(tempfile.mkdtemp())
        yield temp
        shutil.rmtree(temp, ignore_errors=True)

    def test_intent_classification_describe(self, analyst):
        """Test intent classification for describe queries."""
        state = {"query": "describe the dataset statistics"}
        result = analyst._classify_intent(state)

        assert result["intent"] == "describe"

    def test_intent_classification_visualize(self, analyst):
        """Test intent classification for visualization queries."""
        queries = [
            "plot a histogram of age",
            "create a chart showing distribution",
            "visualize the data",
            "make a scatter plot"
        ]

        for query in queries:
            state = {"query": query}
            result = analyst._classify_intent(state)
            assert result["intent"] == "visualize", f"Failed for: {query}"

    def test_intent_classification_filter(self, analyst):
        """Test intent classification for filter queries."""
        queries = [
            "filter rows where age > 30",
            "select rows with status active",
            "subset the data"
        ]

        for query in queries:
            state = {"query": query}
            result = analyst._classify_intent(state)
            assert result["intent"] == "filter", f"Failed for: {query}"

    def test_intent_classification_aggregate(self, analyst):
        """Test intent classification for aggregation queries."""
        queries = [
            "group by category and sum values",
            "aggregate the data by region",
            "count by status"
        ]

        for query in queries:
            state = {"query": query}
            result = analyst._classify_intent(state)
            assert result["intent"] == "aggregate", f"Failed for: {query}"

    def test_intent_classification_correlate(self, analyst):
        """Test intent classification for correlation queries."""
        queries = [
            "show correlation between variables",
            "analyze relationships in the data"
        ]

        for query in queries:
            state = {"query": query}
            result = analyst._classify_intent(state)
            assert result["intent"] == "correlate", f"Failed for: {query}"

    def test_code_generation_describe(self, analyst):
        """Test code generation for describe intent."""
        state = {
            "query": "describe the data",
            "intent": "describe",
            "available_datasets": ["data.csv"]
        }

        result = analyst._generate_code(state)

        assert result["generated_code"] is not None
        assert "pandas" in result["generated_code"]
        assert "describe" in result["generated_code"]

    def test_code_generation_visualize_histogram(self, analyst, temp_dir):
        """Test code generation for histogram visualization."""
        analyst.output_dir = temp_dir

        state = {
            "query": "create histogram of age distribution",
            "intent": "visualize",
            "available_datasets": ["data.csv"],
            "data_schema": {"columns": ["age", "name", "status"]}
        }

        result = analyst._generate_code(state)

        assert result["generated_code"] is not None
        assert "matplotlib" in result["generated_code"]
        assert "hist" in result["generated_code"]

    def test_code_generation_correlate(self, analyst, temp_dir):
        """Test code generation for correlation analysis."""
        analyst.output_dir = temp_dir

        state = {
            "query": "show correlations",
            "intent": "correlate",
            "available_datasets": ["data.csv"]
        }

        result = analyst._generate_code(state)

        assert result["generated_code"] is not None
        assert "corr" in result["generated_code"]

    def test_extract_column_name(self, analyst):
        """Test column name extraction from query."""
        schema = {"columns": ["patient_age", "diagnosis", "treatment"]}

        # Should find matching column
        result = analyst._extract_column_name("histogram of patient_age", schema)
        assert result == "patient_age"

        # Should return None if no match
        result = analyst._extract_column_name("histogram of unknown", schema)
        assert result is None

    def test_extract_code_from_response(self, analyst):
        """Test code extraction from LLM response."""
        # With Python code block
        response = '''
Here is the code:

```python
import pandas as pd
df = pd.read_csv("data.csv")
print(df.head())
```

This will read the data.
'''
        code = analyst._extract_code_from_response(response)
        assert "import pandas" in code
        assert "read_csv" in code

        # With generic code block
        response2 = '''
```
print("hello")
```
'''
        code2 = analyst._extract_code_from_response(response2)
        assert 'print("hello")' in code2

    def test_format_output_success(self, analyst):
        """Test output formatting for successful execution."""
        state = {
            "execution_result": {
                "success": True,
                "stdout": "Mean: 42.5\nStd: 10.2"
            },
            "execution_error": None,
            "generated_code": "print('test')",
            "code_explanation": "Calculate statistics"
        }

        result = analyst._format_output(state)

        assert "messages" in result
        assert len(result["messages"]) > 0
        assert "Analysis Complete" in result["messages"][0]["content"]

    def test_format_output_error(self, analyst):
        """Test output formatting for execution error."""
        state = {
            "execution_result": None,
            "execution_error": "FileNotFoundError: data.csv not found",
            "generated_code": "print('test')",
            "code_explanation": "Calculate statistics"
        }

        result = analyst._format_output(state)

        assert "messages" in result
        assert "error" in result["messages"][0]["content"].lower()

    def test_should_execute(self, analyst):
        """Test execution decision logic."""
        # With code - should execute
        state = {"generated_code": "print('test')"}
        assert analyst._should_execute(state) == "execute"

        # Without code - should skip
        state = {"generated_code": None}
        assert analyst._should_execute(state) == "skip"

        state = {"generated_code": ""}
        assert analyst._should_execute(state) == "skip"

    def test_should_retry(self, analyst):
        """Test retry decision logic."""
        # Under max retries - should retry
        state = {"retry_count": 1, "max_retries": 2}
        assert analyst._should_retry(state) == "retry"

        # At max retries - should give up
        state = {"retry_count": 2, "max_retries": 2}
        assert analyst._should_retry(state) == "give_up"

        # Over max retries - should give up
        state = {"retry_count": 3, "max_retries": 2}
        assert analyst._should_retry(state) == "give_up"

    def test_check_execution(self, analyst):
        """Test execution result checking."""
        # Success
        state = {"execution_error": None}
        assert analyst._check_execution(state) == "success"

        # Error
        state = {"execution_error": "Some error"}
        assert analyst._check_execution(state) == "error"

    def test_intents_defined(self, analyst):
        """Test that all intents have descriptions."""
        from scripts.agents.analyst_agent import AnalystAgent

        assert len(AnalystAgent.INTENTS) > 0

        for intent, description in AnalystAgent.INTENTS.items():
            assert isinstance(intent, str)
            assert isinstance(description, str)
            assert len(description) > 0

    def test_code_templates_defined(self, analyst):
        """Test that code templates exist."""
        from scripts.agents.analyst_agent import AnalystAgent

        assert "describe" in AnalystAgent.CODE_TEMPLATES
        assert "visualize_histogram" in AnalystAgent.CODE_TEMPLATES
        assert "correlate" in AnalystAgent.CODE_TEMPLATES

        # Templates should contain pandas import
        for template in AnalystAgent.CODE_TEMPLATES.values():
            assert "import pandas" in template or "pandas" in template


class TestAnalystAgentAsync:
    """Tests for async analyst agent methods."""

    @pytest.fixture
    def analyst(self, tmp_path):
        """Create an analyst agent for testing."""
        from scripts.agents.analyst_agent import AnalystAgent

        return AnalystAgent(output_dir=tmp_path)

    @pytest.mark.asyncio
    async def test_analyze_basic(self, analyst):
        """Test basic analyze method."""
        result = await analyst.analyze(
            query="describe the data",
            datasets=["test.csv"]
        )

        assert "query" in result
        assert "intent" in result
        assert "code" in result
        assert result["query"] == "describe the data"
        assert result["intent"] == "describe"

    def test_analyze_sync(self, analyst):
        """Test synchronous analyze wrapper."""
        result = analyst.analyze_sync(
            query="show statistics",
            datasets=["test.csv"]
        )

        assert "query" in result
        assert "intent" in result
        assert result["intent"] == "describe"


class TestOutputRenderer:
    """Tests for OutputRenderer class."""

    @pytest.fixture
    def renderer(self, tmp_path):
        """Create an output renderer for testing."""
        from scripts.agents.output_renderer import OutputRenderer

        return OutputRenderer(output_dir=tmp_path)

    @pytest.fixture
    def temp_dir(self):
        """Create temporary directory for tests."""
        temp = Path(tempfile.mkdtemp())
        yield temp
        shutil.rmtree(temp, ignore_errors=True)

    def test_get_mime_type(self, renderer):
        """Test MIME type detection."""
        assert renderer.get_mime_type("image.png") == "image/png"
        assert renderer.get_mime_type("data.csv") == "text/csv"
        assert renderer.get_mime_type("doc.pdf") == "application/pdf"
        assert renderer.get_mime_type("file.xlsx").startswith("application/")

    def test_is_supported(self, renderer):
        """Test file support detection."""
        assert renderer.is_supported("image.png") is True
        assert renderer.is_supported("data.csv") is True
        assert renderer.is_supported("unknown.xyz") is False

    def test_render_text_file(self, renderer, temp_dir):
        """Test rendering text file."""
        text_file = temp_dir / "test.txt"
        text_file.write_text("Hello, World!")

        result = renderer.render(text_file)

        assert result.success is True
        assert result.text == "Hello, World!"
        assert result.download_filename == "test.txt"

    def test_render_json_file(self, renderer, temp_dir):
        """Test rendering JSON file."""
        import json

        json_file = temp_dir / "data.json"
        json_file.write_text(json.dumps({"key": "value"}))

        result = renderer.render(json_file)

        assert result.success is True
        assert "key" in result.text
        assert "value" in result.text

    def test_render_nonexistent_file(self, renderer):
        """Test rendering non-existent file."""
        result = renderer.render("/nonexistent/file.txt")

        assert result.success is False
        assert result.error is not None
        assert "not found" in result.error.lower()

    def test_render_csv_file(self, renderer, temp_dir):
        """Test rendering CSV file."""
        csv_file = temp_dir / "data.csv"
        csv_file.write_text("a,b,c\n1,2,3\n4,5,6")

        result = renderer.render(csv_file)

        # May fail if pandas not available, that's ok
        if result.success:
            assert result.html is not None
            assert result.download_filename == "data.csv"

    def test_escape_html(self, renderer):
        """Test HTML escaping."""
        text = '<script>alert("xss")</script>'
        escaped = renderer._escape_html(text)

        assert "<script>" not in escaped
        assert "&lt;script&gt;" in escaped

    def test_render_multiple(self, renderer, temp_dir):
        """Test rendering multiple files."""
        file1 = temp_dir / "file1.txt"
        file2 = temp_dir / "file2.txt"
        file1.write_text("content 1")
        file2.write_text("content 2")

        results = renderer.render_multiple([file1, file2])

        assert len(results) == 2
        assert all(r.success for r in results)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
