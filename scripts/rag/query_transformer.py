"""Query transformation node for RAG workflow.

This module implements LLM-based query rewriting to improve retrieval quality.
It transforms user queries into more effective search queries by expanding
acronyms, adding synonyms, and reformulating ambiguous questions.

Architecture:
    The QueryTransformer uses an LLM to analyze the original query and
    generate multiple reformulated versions optimized for retrieval:

    1. Acronym expansion (TB-LAM → Tuberculosis Lipoarabinomannan)
    2. Synonym addition (positive → positive, reactive, detected)
    3. Question decomposition for complex queries
    4. Medical terminology standardization

Key Features:
    - LLM-based intelligent query rewriting
    - Medical acronym expansion
    - Multi-query generation for broader recall
    - Configurable transformation strategies
    - Fallback to original query on failure

Usage:
    >>> from scripts.rag.query_transformer import QueryTransformer
    >>> transformer = QueryTransformer(llm_adapter=llm)
    >>>
    >>> # Transform a query
    >>> result = transformer.transform("TB-LAM+ patients")
    >>> print(result.queries)
    [
        "Tuberculosis LAM positive patients",
        "TB-LAM positive lipoarabinomannan",
        "patients with positive TB-LAM test results"
    ]

See Also:
    - scripts/rag/rag_graph.py: Uses this as a node
    - scripts/llm/base_adapter.py: LLM interface
"""

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from scripts.utils import logging_system as log

logger = log.get_logger(__name__)

__all__ = ["QueryTransformer", "TransformResult", "TransformConfig"]


# Medical acronym expansions for fallback
MEDICAL_ACRONYMS = {
    "TB": "tuberculosis",
    "TB-LAM": "tuberculosis lipoarabinomannan",
    "IGRA": "interferon gamma release assay",
    "TST": "tuberculin skin test",
    "HHC": "household contact",
    "HHCs": "household contacts",
    "HIV": "human immunodeficiency virus",
    "CBC": "complete blood count",
    "CXR": "chest X-ray",
    "AFB": "acid-fast bacilli",
    "MTB": "mycobacterium tuberculosis",
    "MDR": "multi-drug resistant",
    "XDR": "extensively drug resistant",
    "IPT": "isoniazid preventive therapy",
    "TPT": "TB preventive therapy",
    "DOT": "directly observed therapy",
    "DOTS": "directly observed treatment short-course",
    "ART": "antiretroviral therapy",
    "BMI": "body mass index",
}


class LLMProtocol(Protocol):
    """Protocol for LLM adapter interface."""

    def generate(self, prompt: str, **kwargs) -> str:
        """Generate text from prompt."""
        ...


@dataclass
class TransformConfig:
    """Configuration for query transformation.

    Attributes:
        max_queries: Maximum number of transformed queries
        expand_acronyms: Whether to expand medical acronyms
        use_llm: Whether to use LLM for transformation
        llm_timeout: Timeout for LLM calls in seconds
        temperature: LLM temperature for generation
    """

    max_queries: int = 3
    expand_acronyms: bool = True
    use_llm: bool = True
    llm_timeout: float = 30.0
    temperature: float = 0.3


@dataclass
class TransformResult:
    """Result of query transformation.

    Attributes:
        original_query: The original user query
        queries: List of transformed queries
        strategy: Strategy used for transformation
        metadata: Additional metadata about transformation
    """

    original_query: str
    queries: list[str] = field(default_factory=list)
    strategy: str = "none"
    metadata: dict[str, Any] = field(default_factory=dict)

    def get_all_queries(self) -> list[str]:
        """Get all queries including original."""
        return [self.original_query] + self.queries


# Prompt template for LLM-based query transformation
TRANSFORM_PROMPT = """You are a query transformation expert for a clinical research database about tuberculosis studies. Your task is to rewrite the user's query to improve retrieval from a vector database.

Guidelines:
1. Expand medical acronyms (TB-LAM, IGRA, HHC, etc.)
2. Add relevant synonyms and related terms
3. Reformulate questions as statements when helpful
4. Keep the core intent of the original query
5. Generate {max_queries} alternative versions

Original Query: {query}

Generate {max_queries} reformulated queries, one per line. Do not include numbering or explanations, just the queries."""


class QueryTransformer:
    """LLM-based query transformation for improved retrieval.

    This class transforms user queries into more effective search queries
    by expanding acronyms, adding synonyms, and reformulating questions.
    It can operate in LLM mode (using an adapter) or fallback mode
    (using rule-based transformations).

    Attributes:
        config: TransformConfig settings
        llm_adapter: Optional LLM adapter for intelligent transformation

    Example:
        >>> # With LLM adapter
        >>> transformer = QueryTransformer(llm_adapter=llm, config=config)
        >>> result = transformer.transform("TB-LAM positive cases")
        >>>
        >>> # Without LLM (rule-based fallback)
        >>> transformer = QueryTransformer()
        >>> result = transformer.transform("TB-LAM positive")
    """

    def __init__(
        self, llm_adapter: LLMProtocol | None = None, config: TransformConfig | None = None
    ):
        """Initialize query transformer.

        Args:
            llm_adapter: LLM adapter for intelligent transformation
            config: Transformation configuration
        """
        self.llm_adapter = llm_adapter
        self.config = config or TransformConfig()

        # Disable LLM mode if no adapter provided
        if llm_adapter is None:
            self.config.use_llm = False

    def transform(self, query: str) -> TransformResult:
        """Transform a query for improved retrieval.

        Args:
            query: Original user query

        Returns:
            TransformResult with original and transformed queries
        """
        result = TransformResult(original_query=query)

        if not query or not query.strip():
            return result

        # Try LLM-based transformation first
        if self.config.use_llm and self.llm_adapter:
            try:
                result = self._transform_with_llm(query)
                if result.queries:
                    return result
            except Exception as e:
                logger.warning(f"LLM transformation failed: {e}, falling back to rules")

        # Fallback to rule-based transformation
        result = self._transform_with_rules(query)
        return result

    def _transform_with_llm(self, query: str) -> TransformResult:
        """Transform query using LLM.

        Args:
            query: Original query

        Returns:
            TransformResult with LLM-generated queries
        """
        prompt = TRANSFORM_PROMPT.format(query=query, max_queries=self.config.max_queries)

        response = self.llm_adapter.generate(
            prompt, temperature=self.config.temperature, max_tokens=500
        )

        # Parse response into queries
        queries = self._parse_llm_response(response)

        # Deduplicate and limit
        queries = self._deduplicate_queries(queries, query)
        queries = queries[: self.config.max_queries]

        return TransformResult(
            original_query=query,
            queries=queries,
            strategy="llm",
            metadata={"prompt_tokens": len(prompt.split())},
        )

    def _parse_llm_response(self, response: str) -> list[str]:
        """Parse LLM response into query list.

        Args:
            response: Raw LLM response

        Returns:
            List of parsed queries
        """
        lines = response.strip().split("\n")
        queries = []

        for line in lines:
            # Clean up line
            line = line.strip()

            # Remove common prefixes (1., -, *, etc.)
            line = re.sub(r"^[\d\.\-\*\)]+\s*", "", line)

            # Skip empty or very short lines
            if len(line) < 5:
                continue

            # Skip lines that look like explanations
            if any(line.lower().startswith(x) for x in ["note:", "explanation:", "this"]):
                continue

            queries.append(line)

        return queries

    def _transform_with_rules(self, query: str) -> TransformResult:
        """Transform query using rule-based approach.

        Args:
            query: Original query

        Returns:
            TransformResult with rule-generated queries
        """
        queries = []

        # Strategy 1: Expand medical acronyms
        if self.config.expand_acronyms:
            expanded = self._expand_acronyms(query)
            if expanded != query:
                queries.append(expanded)

        # Strategy 2: Generate keyword variant
        keywords = self._extract_keywords(query)
        if keywords:
            keyword_query = " ".join(keywords)
            if keyword_query not in [query] + queries:
                queries.append(keyword_query)

        # Strategy 3: Add common variations
        variations = self._generate_variations(query)
        for var in variations:
            if var not in [query] + queries:
                queries.append(var)
                if len(queries) >= self.config.max_queries:
                    break

        # Limit to max queries
        queries = queries[: self.config.max_queries]

        return TransformResult(
            original_query=query,
            queries=queries,
            strategy="rules",
            metadata={"acronyms_expanded": self.config.expand_acronyms},
        )

    def _expand_acronyms(self, query: str) -> str:
        """Expand medical acronyms in query.

        Args:
            query: Query with potential acronyms

        Returns:
            Query with acronyms expanded
        """
        result = query

        # Sort by length (longest first) to handle overlapping acronyms
        sorted_acronyms = sorted(MEDICAL_ACRONYMS.items(), key=lambda x: len(x[0]), reverse=True)

        for acronym, expansion in sorted_acronyms:
            # Case-insensitive replacement, preserving word boundaries
            pattern = r"\b" + re.escape(acronym) + r"\b"
            result = re.sub(pattern, f"{acronym} ({expansion})", result, flags=re.IGNORECASE)

        return result

    def _extract_keywords(self, query: str) -> list[str]:
        """Extract important keywords from query.

        Args:
            query: Input query

        Returns:
            List of keywords
        """
        # Remove common stop words
        stop_words = {
            "a",
            "an",
            "the",
            "is",
            "are",
            "was",
            "were",
            "be",
            "been",
            "being",
            "have",
            "has",
            "had",
            "do",
            "does",
            "did",
            "will",
            "would",
            "could",
            "should",
            "may",
            "might",
            "must",
            "shall",
            "can",
            "need",
            "dare",
            "ought",
            "used",
            "to",
            "of",
            "in",
            "for",
            "on",
            "with",
            "at",
            "by",
            "from",
            "as",
            "into",
            "through",
            "during",
            "before",
            "after",
            "above",
            "below",
            "between",
            "under",
            "again",
            "further",
            "then",
            "once",
            "what",
            "which",
            "who",
            "whom",
            "this",
            "that",
            "these",
            "those",
            "am",
            "or",
            "and",
            "but",
            "if",
            "because",
            "until",
            "while",
            "how",
            "all",
            "each",
            "few",
            "more",
            "most",
            "other",
            "some",
            "such",
            "no",
            "nor",
            "not",
            "only",
            "own",
            "same",
            "so",
            "than",
            "too",
            "very",
            "just",
            "also",
            "now",
        }

        # Tokenize and filter
        words = re.findall(r"\b\w+\b", query.lower())
        keywords = [w for w in words if w not in stop_words and len(w) > 2]

        return keywords

    def _generate_variations(self, query: str) -> list[str]:
        """Generate query variations.

        Args:
            query: Original query

        Returns:
            List of variations
        """
        variations = []
        query_lower = query.lower()

        # Remove question words and reformat
        if query_lower.startswith(("what ", "how ", "when ", "where ", "why ", "which ")):
            # Convert question to statement-like query
            words = query.split()
            if len(words) > 1:
                # Remove question word and punctuation
                statement = " ".join(words[1:]).rstrip("?")
                variations.append(statement)

        # Add positive/negative variant
        if "positive" in query_lower:
            variations.append(query_lower.replace("positive", "reactive"))
        elif "negative" in query_lower:
            variations.append(query_lower.replace("negative", "non-reactive"))

        # Add result/finding variant
        if "result" not in query_lower and "finding" not in query_lower:
            variations.append(f"{query} results")

        return variations

    def _deduplicate_queries(self, queries: list[str], original: str) -> list[str]:
        """Remove duplicate and original query from list.

        Args:
            queries: List of generated queries
            original: Original query

        Returns:
            Deduplicated list
        """
        seen = {original.lower()}
        unique = []

        for q in queries:
            q_lower = q.lower()
            if q_lower not in seen:
                seen.add(q_lower)
                unique.append(q)

        return unique

    def __call__(self, state: dict[str, Any]) -> dict[str, Any]:
        """LangGraph node interface.

        Args:
            state: Current graph state with 'query' key

        Returns:
            Updated state with 'transformed_queries' key
        """
        query = state.get("query", "")
        result = self.transform(query)

        return {
            **state,
            "original_query": result.original_query,
            "transformed_queries": result.get_all_queries(),
            "transform_strategy": result.strategy,
            "transform_metadata": result.metadata,
        }
