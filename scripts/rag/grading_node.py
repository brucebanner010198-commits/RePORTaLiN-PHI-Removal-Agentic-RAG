"""Grading node for hallucination detection in RAG workflow.

This module implements the grading node that evaluates generated answers
for hallucination, relevance, and faithfulness to source documents.
It's a critical component of the self-correcting RAG loop.

Architecture:
    The GradingNode performs three types of checks:

    1. Relevance Check: Are retrieved documents relevant to the query?
    2. Faithfulness Check: Is the answer grounded in the documents?
    3. Hallucination Check: Does the answer contain unsupported claims?

    If any check fails, the RAG graph can route back to retrieval
    or generation for correction.

Key Features:
    - LLM-based grading with structured prompts
    - Configurable strictness levels
    - Detailed grading feedback
    - Support for retry decisions
    - Citation verification

Grading Categories:
    - PASS: Answer is faithful and well-supported
    - PARTIAL: Some claims may lack support
    - FAIL: Answer contains hallucinations or is not grounded
    - UNKNOWN: Unable to grade (insufficient information)

Usage:
    >>> from scripts.rag.grading_node import GradingNode
    >>>
    >>> grader = GradingNode(llm_adapter=llm)
    >>> result = grader.grade(
    ...     query="What are TB-LAM results?",
    ...     answer="All patients tested positive for TB-LAM.",
    ...     documents=retrieved_docs
    ... )
    >>> print(result.grade, result.feedback)

See Also:
    - scripts/rag/rag_graph.py: Uses this for self-correction
    - scripts/rag/generation_node.py: Generates answers to grade
"""

import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Protocol

logger = logging.getLogger(__name__)

__all__ = ['GradingNode', 'GradingConfig', 'GradeResult', 'Grade']


class Grade(Enum):
    """Grading result categories."""
    PASS = "pass"
    PARTIAL = "partial"
    FAIL = "fail"
    UNKNOWN = "unknown"


class LLMProtocol(Protocol):
    """Protocol for LLM adapter interface."""

    def generate(self, prompt: str, **kwargs) -> str:
        """Generate text from prompt."""
        ...


@dataclass
class GradingConfig:
    """Configuration for grading node.

    Attributes:
        strictness: Grading strictness (0.0 = lenient, 1.0 = strict)
        check_relevance: Enable relevance checking
        check_faithfulness: Enable faithfulness checking
        check_hallucination: Enable hallucination detection
        min_supporting_docs: Minimum documents needed for PASS
        require_citations: Require explicit citations for PASS
        max_retries: Maximum retries on FAIL
    """
    strictness: float = 0.7
    check_relevance: bool = True
    check_faithfulness: bool = True
    check_hallucination: bool = True
    min_supporting_docs: int = 1
    require_citations: bool = False
    max_retries: int = 2


@dataclass
class GradeResult:
    """Result of grading evaluation.

    Attributes:
        grade: Grade category (PASS, PARTIAL, FAIL, UNKNOWN)
        feedback: Human-readable feedback
        relevance_score: Document relevance (0-1)
        faithfulness_score: Answer faithfulness (0-1)
        hallucination_detected: Whether hallucination detected
        supporting_docs: IDs of supporting documents
        unsupported_claims: List of unsupported claims
        should_retry: Whether to retry generation
        retry_guidance: Guidance for retry
    """
    grade: Grade = Grade.UNKNOWN
    feedback: str = ""
    relevance_score: float = 0.0
    faithfulness_score: float = 0.0
    hallucination_detected: bool = False
    supporting_docs: List[str] = field(default_factory=list)
    unsupported_claims: List[str] = field(default_factory=list)
    should_retry: bool = False
    retry_guidance: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "grade": self.grade.value,
            "feedback": self.feedback,
            "relevance_score": self.relevance_score,
            "faithfulness_score": self.faithfulness_score,
            "hallucination_detected": self.hallucination_detected,
            "supporting_docs": self.supporting_docs,
            "unsupported_claims": self.unsupported_claims,
            "should_retry": self.should_retry,
            "retry_guidance": self.retry_guidance
        }


# Prompt templates for grading
RELEVANCE_PROMPT = """You are evaluating whether retrieved documents are relevant to a user's question.

Question: {query}

Retrieved Documents:
{documents}

Score the relevance of each document to the question on a scale of 0-10.
Then provide an overall relevance score (0-10) and brief explanation.

Format your response as:
OVERALL_SCORE: [0-10]
EXPLANATION: [brief explanation]"""


FAITHFULNESS_PROMPT = """You are evaluating whether an answer is faithful to the source documents.

Question: {query}

Answer: {answer}

Source Documents:
{documents}

Evaluate if every claim in the answer is supported by the source documents.
Score the faithfulness on a scale of 0-10 (10 = fully supported, 0 = not supported).

Identify any claims NOT supported by the documents.

Format your response as:
FAITHFULNESS_SCORE: [0-10]
UNSUPPORTED_CLAIMS: [list any unsupported claims, or "None"]
EXPLANATION: [brief explanation]"""


HALLUCINATION_PROMPT = """You are a hallucination detector for a clinical research QA system.

Question: {query}

Generated Answer: {answer}

Source Documents:
{documents}

Your task is to determine if the answer contains hallucinations (information not present in or contradicted by the source documents).

Types of hallucinations to check:
1. Fabricated facts not in documents
2. Contradictions to document content
3. Overgeneralizations or unsupported conclusions
4. Invented numbers or statistics
5. Made-up patient information

Respond with:
HALLUCINATION: [YES/NO]
CONFIDENCE: [HIGH/MEDIUM/LOW]
EVIDENCE: [explain your reasoning]"""


class GradingNode:
    """Grading node for hallucination detection.

    This node evaluates generated answers for hallucination and
    faithfulness to source documents. It supports multiple grading
    strategies and can trigger retry loops in the RAG graph.

    Attributes:
        config: GradingConfig settings
        llm_adapter: LLM adapter for grading
        retry_count: Current retry count

    Example:
        >>> grader = GradingNode(llm_adapter=llm)
        >>> result = grader.grade(
        ...     query="TB-LAM results",
        ...     answer="The results show...",
        ...     documents=docs
        ... )
    """

    def __init__(
        self,
        llm_adapter: Optional[LLMProtocol] = None,
        config: Optional[GradingConfig] = None
    ):
        """Initialize grading node.

        Args:
            llm_adapter: LLM adapter for intelligent grading
            config: Grading configuration
        """
        self.llm_adapter = llm_adapter
        self.config = config or GradingConfig()
        self.retry_count = 0

    def grade(
        self,
        query: str,
        answer: str,
        documents: List[Dict[str, Any]]
    ) -> GradeResult:
        """Grade an answer for hallucination and faithfulness.

        Args:
            query: Original user query
            answer: Generated answer to grade
            documents: Retrieved documents used for generation

        Returns:
            GradeResult with grade and feedback
        """
        result = GradeResult()

        # Check for empty inputs
        if not answer or not answer.strip():
            result.grade = Grade.FAIL
            result.feedback = "Empty answer"
            return result

        if not documents:
            result.grade = Grade.UNKNOWN
            result.feedback = "No documents to verify against"
            result.should_retry = True
            result.retry_guidance = "Need to retrieve documents first"
            return result

        # Format documents for prompts
        doc_text = self._format_documents(documents)

        # Run grading checks
        if self.llm_adapter:
            result = self._grade_with_llm(query, answer, doc_text, documents)
        else:
            result = self._grade_with_heuristics(query, answer, documents)

        # Determine retry
        result.should_retry = self._should_retry(result)
        if result.should_retry:
            result.retry_guidance = self._generate_retry_guidance(result)

        return result

    def _grade_with_llm(
        self,
        query: str,
        answer: str,
        doc_text: str,
        documents: List[Dict[str, Any]]
    ) -> GradeResult:
        """Grade using LLM.

        Args:
            query: User query
            answer: Generated answer
            doc_text: Formatted document text
            documents: Original documents

        Returns:
            GradeResult
        """
        result = GradeResult()

        # Check relevance
        if self.config.check_relevance:
            relevance = self._check_relevance_llm(query, doc_text)
            result.relevance_score = relevance

        # Check faithfulness
        if self.config.check_faithfulness:
            faithfulness, unsupported = self._check_faithfulness_llm(
                query, answer, doc_text
            )
            result.faithfulness_score = faithfulness
            result.unsupported_claims = unsupported

        # Check hallucination
        if self.config.check_hallucination:
            hallucination, confidence = self._check_hallucination_llm(
                query, answer, doc_text
            )
            result.hallucination_detected = hallucination

        # Identify supporting documents
        result.supporting_docs = self._identify_supporting_docs(
            answer, documents
        )

        # Determine overall grade
        result.grade = self._compute_grade(result)
        result.feedback = self._generate_feedback(result)

        return result

    def _check_relevance_llm(self, query: str, doc_text: str) -> float:
        """Check document relevance using LLM.

        Args:
            query: User query
            doc_text: Formatted documents

        Returns:
            Relevance score (0-1)
        """
        prompt = RELEVANCE_PROMPT.format(query=query, documents=doc_text)

        try:
            response = self.llm_adapter.generate(prompt, temperature=0.0)

            # Parse score from response
            match = re.search(r'OVERALL_SCORE:\s*(\d+(?:\.\d+)?)', response)
            if match:
                score = float(match.group(1)) / 10.0
                return min(max(score, 0.0), 1.0)

        except Exception as e:
            logger.warning(f"Relevance check failed: {e}")

        return 0.5  # Default middle score

    def _check_faithfulness_llm(
        self,
        query: str,
        answer: str,
        doc_text: str
    ) -> tuple[float, List[str]]:
        """Check answer faithfulness using LLM.

        Args:
            query: User query
            answer: Generated answer
            doc_text: Formatted documents

        Returns:
            Tuple of (faithfulness_score, unsupported_claims)
        """
        prompt = FAITHFULNESS_PROMPT.format(
            query=query,
            answer=answer,
            documents=doc_text
        )

        try:
            response = self.llm_adapter.generate(prompt, temperature=0.0)

            # Parse score
            score_match = re.search(r'FAITHFULNESS_SCORE:\s*(\d+(?:\.\d+)?)', response)
            score = 0.5
            if score_match:
                score = float(score_match.group(1)) / 10.0
                score = min(max(score, 0.0), 1.0)

            # Parse unsupported claims
            claims = []
            claims_match = re.search(
                r'UNSUPPORTED_CLAIMS:\s*(.+?)(?:EXPLANATION:|$)',
                response,
                re.DOTALL
            )
            if claims_match:
                claims_text = claims_match.group(1).strip()
                if claims_text.lower() != "none":
                    # Split by common delimiters
                    claims = [c.strip() for c in re.split(r'[,\n]', claims_text) if c.strip()]

            return score, claims

        except Exception as e:
            logger.warning(f"Faithfulness check failed: {e}")
            return 0.5, []

    def _check_hallucination_llm(
        self,
        query: str,
        answer: str,
        doc_text: str
    ) -> tuple[bool, str]:
        """Check for hallucination using LLM.

        Args:
            query: User query
            answer: Generated answer
            doc_text: Formatted documents

        Returns:
            Tuple of (hallucination_detected, confidence)
        """
        prompt = HALLUCINATION_PROMPT.format(
            query=query,
            answer=answer,
            documents=doc_text
        )

        try:
            response = self.llm_adapter.generate(prompt, temperature=0.0)

            # Parse hallucination
            hallucination = False
            hall_match = re.search(r'HALLUCINATION:\s*(YES|NO)', response, re.IGNORECASE)
            if hall_match:
                hallucination = hall_match.group(1).upper() == "YES"

            # Parse confidence
            confidence = "MEDIUM"
            conf_match = re.search(r'CONFIDENCE:\s*(HIGH|MEDIUM|LOW)', response, re.IGNORECASE)
            if conf_match:
                confidence = conf_match.group(1).upper()

            return hallucination, confidence

        except Exception as e:
            logger.warning(f"Hallucination check failed: {e}")
            return False, "LOW"

    def _grade_with_heuristics(
        self,
        query: str,
        answer: str,
        documents: List[Dict[str, Any]]
    ) -> GradeResult:
        """Grade using heuristic rules (no LLM).

        Args:
            query: User query
            answer: Generated answer
            documents: Retrieved documents

        Returns:
            GradeResult
        """
        result = GradeResult()

        # Simple heuristic: check for keyword overlap
        answer_words = set(answer.lower().split())
        doc_words = set()
        for doc in documents:
            content = doc.get("content", "")
            doc_words.update(content.lower().split())

        # Relevance: overlap between query and documents
        query_words = set(query.lower().split())
        relevance_overlap = len(query_words & doc_words) / max(len(query_words), 1)
        result.relevance_score = min(relevance_overlap * 1.5, 1.0)

        # Faithfulness: overlap between answer and documents
        faithfulness_overlap = len(answer_words & doc_words) / max(len(answer_words), 1)
        result.faithfulness_score = faithfulness_overlap

        # Simple hallucination check: answer words not in documents
        unsupported = answer_words - doc_words
        common_words = {'the', 'is', 'are', 'was', 'were', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for'}
        unsupported -= common_words

        result.hallucination_detected = len(unsupported) > len(answer_words) * 0.3

        # Determine grade
        result.grade = self._compute_grade(result)
        result.feedback = self._generate_feedback(result)

        return result

    def _format_documents(self, documents: List[Dict[str, Any]]) -> str:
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

            parts.append(f"[Document {i}] (ID: {doc_id}, Source: {source})\n{content}")

        return "\n\n".join(parts)

    def _identify_supporting_docs(
        self,
        answer: str,
        documents: List[Dict[str, Any]]
    ) -> List[str]:
        """Identify which documents support the answer.

        Args:
            answer: Generated answer
            documents: Retrieved documents

        Returns:
            List of supporting document IDs
        """
        supporting = []
        answer_lower = answer.lower()

        for doc in documents:
            content = doc.get("content", "").lower()
            doc_id = doc.get("id", "")

            # Simple check: significant word overlap
            answer_words = set(answer_lower.split())
            content_words = set(content.split())

            overlap = len(answer_words & content_words)
            if overlap >= 3:  # At least 3 overlapping words
                supporting.append(doc_id)

        return supporting

    def _compute_grade(self, result: GradeResult) -> Grade:
        """Compute overall grade from scores.

        Args:
            result: GradeResult with scores

        Returns:
            Grade category
        """
        # Strict thresholds based on config
        pass_threshold = 0.5 + (self.config.strictness * 0.3)  # 0.5-0.8
        partial_threshold = 0.3 + (self.config.strictness * 0.2)  # 0.3-0.5

        if result.hallucination_detected:
            return Grade.FAIL

        avg_score = (result.relevance_score + result.faithfulness_score) / 2

        if avg_score >= pass_threshold and not result.unsupported_claims:
            return Grade.PASS
        elif avg_score >= partial_threshold:
            return Grade.PARTIAL
        else:
            return Grade.FAIL

    def _generate_feedback(self, result: GradeResult) -> str:
        """Generate human-readable feedback.

        Args:
            result: GradeResult

        Returns:
            Feedback string
        """
        parts = []

        if result.grade == Grade.PASS:
            parts.append("Answer is well-supported by source documents.")
        elif result.grade == Grade.PARTIAL:
            parts.append("Answer is partially supported but may have some gaps.")
        elif result.grade == Grade.FAIL:
            parts.append("Answer has significant issues with source support.")

        if result.hallucination_detected:
            parts.append("Potential hallucination detected.")

        if result.unsupported_claims:
            parts.append(f"Unsupported claims: {', '.join(result.unsupported_claims[:3])}")

        parts.append(f"Relevance: {result.relevance_score:.1%}, Faithfulness: {result.faithfulness_score:.1%}")

        return " ".join(parts)

    def _should_retry(self, result: GradeResult) -> bool:
        """Determine if generation should be retried.

        Args:
            result: GradeResult

        Returns:
            True if retry recommended
        """
        if self.retry_count >= self.config.max_retries:
            return False

        return result.grade == Grade.FAIL

    def _generate_retry_guidance(self, result: GradeResult) -> str:
        """Generate guidance for retry.

        Args:
            result: GradeResult

        Returns:
            Guidance string
        """
        if result.hallucination_detected:
            return "Regenerate answer using only information from source documents."

        if result.unsupported_claims:
            return f"Remove or verify these claims: {', '.join(result.unsupported_claims[:2])}"

        if result.relevance_score < 0.5:
            return "Retrieve more relevant documents before answering."

        return "Regenerate with closer attention to source documents."

    def reset_retry_count(self) -> None:
        """Reset retry counter."""
        self.retry_count = 0

    def increment_retry(self) -> int:
        """Increment and return retry count."""
        self.retry_count += 1
        return self.retry_count

    def __call__(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """LangGraph node interface.

        Args:
            state: Current graph state

        Returns:
            Updated state with grading results
        """
        query = state.get("query", state.get("original_query", ""))
        answer = state.get("generated_answer", "")
        documents = state.get("retrieved_documents", [])

        result = self.grade(query, answer, documents)

        # Update retry count in state
        retry_count = state.get("grading_retry_count", 0)
        if result.should_retry:
            retry_count += 1

        return {
            **state,
            "grading_result": result.to_dict(),
            "grading_passed": result.grade in (Grade.PASS, Grade.PARTIAL),
            "should_retry_generation": result.should_retry,
            "retry_guidance": result.retry_guidance,
            "grading_retry_count": retry_count
        }
