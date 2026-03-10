"""Generation node for RAG workflow.

This module implements the answer generation node that synthesizes
responses from retrieved documents with proper citations and
evidence linking.

Architecture:
    The GenerationNode takes retrieved documents and generates
    a coherent answer with:

    1. Contextualized synthesis of information
    2. Inline citations to source documents
    3. Confidence indicators
    4. "I don't know" responses for insufficient evidence

Key Features:
    - Template-based prompt construction
    - Citation generation with document IDs
    - Confidence estimation
    - Graceful uncertainty handling
    - Support for retry with guidance

Usage:
    >>> from scripts.rag.generation_node import GenerationNode
    >>>
    >>> generator = GenerationNode(llm_adapter=llm)
    >>> result = generator.generate(
    ...     query="What are the TB-LAM results?",
    ...     documents=retrieved_docs
    ... )
    >>> print(result.answer)

See Also:
    - scripts/rag/grading_node.py: Grades generated answers
    - scripts/rag/rag_graph.py: Orchestrates generation
"""

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from scripts.utils import logging_system as log

logger = log.get_logger(__name__)

__all__ = ["GenerationNode", "GenerationConfig", "GenerationResult"]


class LLMProtocol(Protocol):
    """Protocol for LLM adapter interface."""

    def generate(self, prompt: str, **kwargs) -> str:
        """Generate text from prompt."""
        ...


@dataclass
class GenerationConfig:
    """Configuration for generation node.

    Attributes:
        max_tokens: Maximum tokens in response
        temperature: Generation temperature
        include_citations: Include document citations
        include_confidence: Include confidence indicator
        allow_uncertainty: Allow "I don't know" responses
        min_evidence_docs: Minimum docs needed to answer
        system_prompt: Optional system prompt
    """

    max_tokens: int = 1024
    temperature: float = 0.3
    include_citations: bool = True
    include_confidence: bool = True
    allow_uncertainty: bool = True
    min_evidence_docs: int = 1
    system_prompt: str | None = None


@dataclass
class GenerationResult:
    """Result of answer generation.

    Attributes:
        answer: Generated answer text
        citations: List of citation references
        confidence: Confidence level (high/medium/low)
        is_uncertain: Whether answer expresses uncertainty
        metadata: Additional generation metadata
    """

    answer: str = ""
    citations: list[dict[str, str]] = field(default_factory=list)
    confidence: str = "medium"
    is_uncertain: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "answer": self.answer,
            "citations": self.citations,
            "confidence": self.confidence,
            "is_uncertain": self.is_uncertain,
            "metadata": self.metadata,
        }


# Default system prompt for clinical research QA
DEFAULT_SYSTEM_PROMPT = """You are a clinical research assistant analyzing tuberculosis study data from the RePORT project. Your role is to answer questions accurately based on the provided source documents.

Guidelines:
1. Only use information from the provided documents
2. Cite documents using [Doc N] format
3. If information is insufficient, say "Based on the available documents, I cannot fully answer this question"
4. Be precise with medical terminology
5. Never fabricate data or statistics
6. Express appropriate uncertainty when evidence is limited"""


# Generation prompt template
GENERATION_PROMPT = """Based on the following source documents, answer the user's question.

{system_prompt}

Source Documents:
{documents}

{retry_guidance}

User Question: {query}

Answer with citations [Doc N] where N is the document number:"""


# Prompt for insufficient evidence
INSUFFICIENT_EVIDENCE_PROMPT = """The user asked: {query}

Available documents do not contain sufficient information to answer this question accurately.

Available documents discuss:
{document_summary}

Provide a helpful response acknowledging the limitation and suggesting what information might be needed."""


class GenerationNode:
    """Generation node for RAG answer synthesis.

    This node generates answers from retrieved documents using
    an LLM adapter. It supports citation generation, confidence
    estimation, and graceful uncertainty handling.

    Attributes:
        config: GenerationConfig settings
        llm_adapter: LLM adapter for generation

    Example:
        >>> generator = GenerationNode(llm_adapter=llm)
        >>> result = generator.generate(
        ...     query="TB-LAM results",
        ...     documents=docs
        ... )
    """

    def __init__(
        self, llm_adapter: LLMProtocol | None = None, config: GenerationConfig | None = None
    ):
        """Initialize generation node.

        Args:
            llm_adapter: LLM adapter for generation
            config: Generation configuration
        """
        self.llm_adapter = llm_adapter
        self.config = config or GenerationConfig()

    def generate(
        self, query: str, documents: list[dict[str, Any]], retry_guidance: str = ""
    ) -> GenerationResult:
        """Generate an answer from documents.

        Args:
            query: User query
            documents: Retrieved documents
            retry_guidance: Optional guidance from failed grading

        Returns:
            GenerationResult with answer and citations
        """
        result = GenerationResult()

        # Check for sufficient evidence
        if not documents or len(documents) < self.config.min_evidence_docs:
            if self.config.allow_uncertainty:
                return self._generate_uncertain_response(query, documents)
            else:
                result.answer = "Unable to answer due to insufficient evidence."
                result.is_uncertain = True
                return result

        # Check for LLM adapter
        if not self.llm_adapter:
            return self._generate_without_llm(query, documents)

        # Format documents
        doc_text = self._format_documents(documents)

        # Build prompt
        system_prompt = self.config.system_prompt or DEFAULT_SYSTEM_PROMPT

        retry_section = ""
        if retry_guidance:
            retry_section = f"\nIMPORTANT: {retry_guidance}\n"

        prompt = GENERATION_PROMPT.format(
            system_prompt=system_prompt,
            documents=doc_text,
            query=query,
            retry_guidance=retry_section,
        )

        # Generate response
        try:
            response = self.llm_adapter.generate(
                prompt, max_tokens=self.config.max_tokens, temperature=self.config.temperature
            )

            result.answer = response.strip()

            # Extract citations
            if self.config.include_citations:
                result.citations = self._extract_citations(response, documents)

            # Estimate confidence
            if self.config.include_confidence:
                result.confidence = self._estimate_confidence(response, documents)

            # Check for uncertainty
            result.is_uncertain = self._check_uncertainty(response)

            result.metadata = {
                "num_documents": len(documents),
                "prompt_length": len(prompt),
                "retry_guidance": bool(retry_guidance),
            }

        except Exception as e:
            logger.error(f"Generation failed: {e}")
            result.answer = "An error occurred during answer generation."
            result.is_uncertain = True

        return result

    def _generate_without_llm(
        self, query: str, documents: list[dict[str, Any]]
    ) -> GenerationResult:
        """Generate simple response without LLM.

        Args:
            query: User query
            documents: Retrieved documents

        Returns:
            GenerationResult with concatenated excerpts
        """
        # Simple extractive approach
        excerpts = []
        citations = []

        for i, doc in enumerate(documents[:3], 1):
            content = doc.get("content", "")
            # Take first 200 chars as excerpt
            excerpt = content[:200] + "..." if len(content) > 200 else content
            excerpts.append(f"[Doc {i}]: {excerpt}")

            citations.append(
                {
                    "doc_num": i,
                    "doc_id": doc.get("id", f"doc_{i}"),
                    "source": doc.get("source", "unknown"),
                }
            )

        answer = "Based on the retrieved documents:\n\n" + "\n\n".join(excerpts)

        return GenerationResult(
            answer=answer,
            citations=citations,
            confidence="low",
            is_uncertain=True,
            metadata={"method": "extractive", "num_documents": len(documents)},
        )

    def _generate_uncertain_response(
        self, query: str, documents: list[dict[str, Any]]
    ) -> GenerationResult:
        """Generate response for insufficient evidence.

        Args:
            query: User query
            documents: Available documents (may be empty)

        Returns:
            GenerationResult expressing uncertainty
        """
        if not documents:
            answer = (
                f"I don't have sufficient information to answer your question "
                f"about '{query}'. No relevant documents were found in the database. "
                f"This might be because:\n"
                f"- The information isn't in the indexed documents\n"
                f"- The query needs to be rephrased\n"
                f"- Additional documents need to be uploaded"
            )
        else:
            # Summarize what documents contain
            topics = self._summarize_document_topics(documents)
            answer = (
                f"Based on the available documents, I cannot fully answer your question "
                f"about '{query}'.\n\n"
                f"The retrieved documents discuss: {topics}\n\n"
                f"For a complete answer, additional documents or context may be needed."
            )

        return GenerationResult(
            answer=answer,
            citations=[],
            confidence="low",
            is_uncertain=True,
            metadata={"reason": "insufficient_evidence"},
        )

    def _format_documents(self, documents: list[dict[str, Any]]) -> str:
        """Format documents for prompt.

        Args:
            documents: List of document dicts

        Returns:
            Formatted string
        """
        parts = []
        for i, doc in enumerate(documents, 1):
            content = doc.get("content", "")
            source = doc.get("source", "unknown")
            doc_id = doc.get("id", f"doc_{i}")

            # Truncate very long documents
            if len(content) > 1500:
                content = content[:1500] + "..."

            parts.append(f"[Document {i}] (ID: {doc_id}, Source: {source})\n{content}")

        return "\n\n".join(parts)

    def _extract_citations(
        self, response: str, documents: list[dict[str, Any]]
    ) -> list[dict[str, str]]:
        """Extract citations from response.

        Args:
            response: Generated response
            documents: Source documents

        Returns:
            List of citation dicts
        """
        citations = []

        # Find all [Doc N] patterns
        pattern = r"\[Doc(?:ument)?\s*(\d+)\]"
        matches = re.findall(pattern, response, re.IGNORECASE)

        seen_nums = set()
        for match in matches:
            try:
                doc_num = int(match)
                if doc_num not in seen_nums and 1 <= doc_num <= len(documents):
                    seen_nums.add(doc_num)
                    doc = documents[doc_num - 1]
                    citations.append(
                        {
                            "doc_num": doc_num,
                            "doc_id": doc.get("id", f"doc_{doc_num}"),
                            "source": doc.get("source", "unknown"),
                            "score": doc.get("score", 0.0),
                        }
                    )
            except (ValueError, IndexError):
                continue

        return citations

    def _estimate_confidence(self, response: str, documents: list[dict[str, Any]]) -> str:
        """Estimate response confidence.

        Args:
            response: Generated response
            documents: Source documents

        Returns:
            Confidence level (high/medium/low)
        """
        # Heuristic confidence estimation

        # Count citations
        citation_count = len(re.findall(r"\[Doc(?:ument)?\s*\d+\]", response, re.IGNORECASE))

        # Check for uncertainty language
        uncertainty_phrases = [
            "may",
            "might",
            "could",
            "possibly",
            "perhaps",
            "uncertain",
            "unclear",
            "not sure",
            "limited",
            "insufficient",
            "cannot",
            "don't have",
        ]
        response_lower = response.lower()
        uncertainty_count = sum(1 for p in uncertainty_phrases if p in response_lower)

        # Check document scores
        avg_score = 0.0
        if documents:
            scores = [doc.get("score", 0.5) for doc in documents]
            avg_score = sum(scores) / len(scores)

        # Compute confidence
        if citation_count >= 2 and uncertainty_count == 0 and avg_score > 0.7:
            return "high"
        elif citation_count >= 1 and uncertainty_count <= 1:
            return "medium"
        else:
            return "low"

    def _check_uncertainty(self, response: str) -> bool:
        """Check if response expresses uncertainty.

        Args:
            response: Generated response

        Returns:
            True if response is uncertain
        """
        uncertainty_indicators = [
            "i don't have",
            "cannot answer",
            "insufficient information",
            "not enough evidence",
            "unclear from the documents",
            "no relevant information",
            "unable to determine",
        ]

        response_lower = response.lower()
        return any(ind in response_lower for ind in uncertainty_indicators)

    def _summarize_document_topics(self, documents: list[dict[str, Any]]) -> str:
        """Summarize topics covered by documents.

        Args:
            documents: Retrieved documents

        Returns:
            Topic summary string
        """
        # Extract key terms from documents
        all_terms = []
        for doc in documents:
            content = doc.get("content", "")
            # Simple term extraction
            words = re.findall(r"\b[A-Z][A-Za-z]{3,}\b", content)
            all_terms.extend(words[:5])

        # Get unique terms
        unique_terms = list(dict.fromkeys(all_terms))[:10]

        if unique_terms:
            return ", ".join(unique_terms)
        else:
            return "general clinical research data"

    def __call__(self, state: dict[str, Any]) -> dict[str, Any]:
        """LangGraph node interface.

        Args:
            state: Current graph state

        Returns:
            Updated state with generated answer
        """
        query = state.get("query", state.get("original_query", ""))
        documents = state.get("retrieved_documents", [])
        retry_guidance = state.get("retry_guidance", "")

        result = self.generate(query, documents, retry_guidance)

        return {
            **state,
            "generated_answer": result.answer,
            "citations": result.citations,
            "answer_confidence": result.confidence,
            "answer_is_uncertain": result.is_uncertain,
            "generation_metadata": result.metadata,
        }


def create_generation_node(
    llm_adapter: LLMProtocol | None = None,
    include_citations: bool = True,
    allow_uncertainty: bool = True,
) -> GenerationNode:
    """Create a generation node with common settings.

    Args:
        llm_adapter: LLM adapter for generation
        include_citations: Enable citations
        allow_uncertainty: Allow uncertainty responses

    Returns:
        Configured GenerationNode
    """
    config = GenerationConfig(
        include_citations=include_citations, allow_uncertainty=allow_uncertainty
    )

    return GenerationNode(llm_adapter=llm_adapter, config=config)
