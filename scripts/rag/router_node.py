"""Router node for RAG workflow intent classification.

This module implements the router node that classifies user queries
into different intent categories and routes them to appropriate
processing pipelines.

Architecture:
    The RouterNode performs intent classification to determine how
    to handle a query:

    1. QA Intent: Standard question-answering using retrieval
    2. Data Intent: Queries about data/statistics (code interpreter)
    3. Tool Intent: Requests for specific tool actions
    4. Clarification Intent: Need more information from user
    5. Conversational Intent: General chat/greetings

Key Features:
    - LLM-based intent classification
    - Rule-based fallback
    - Confidence scoring
    - Multi-label support for complex queries
    - Intent-specific routing hints

Usage:
    >>> from scripts.rag.router_node import RouterNode
    >>>
    >>> router = RouterNode(llm_adapter=llm)
    >>> result = router.classify("What are the TB-LAM positive results?")
    >>> print(result.intent, result.confidence)
    "qa" 0.95

See Also:
    - scripts/rag/rag_graph.py: Uses router for flow control
"""

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol

from scripts.utils import logging_system as log

logger = log.get_logger(__name__)

__all__ = ["RouterNode", "RouterConfig", "RouteResult", "Intent"]


class Intent(Enum):
    """Query intent categories."""

    QA = "qa"  # Question-answering with retrieval
    DATA = "data"  # Data/statistics query (code interpreter)
    TOOL = "tool"  # Specific tool request
    CLARIFICATION = "clarification"  # Need more information
    CONVERSATIONAL = "conversational"  # General chat
    UNKNOWN = "unknown"  # Unable to classify


class LLMProtocol(Protocol):
    """Protocol for LLM adapter interface."""

    def generate(self, prompt: str, **kwargs) -> str:
        """Generate text from prompt."""
        ...


@dataclass
class RouterConfig:
    """Configuration for router node.

    Attributes:
        use_llm: Use LLM for classification
        confidence_threshold: Minimum confidence for routing
        fallback_intent: Default intent when confidence low
        enable_multi_intent: Allow multiple intents
    """

    use_llm: bool = True
    confidence_threshold: float = 0.6
    fallback_intent: Intent = Intent.QA
    enable_multi_intent: bool = False


@dataclass
class RouteResult:
    """Result of intent classification.

    Attributes:
        intent: Primary intent category
        confidence: Classification confidence (0-1)
        secondary_intents: Additional intents if multi-intent enabled
        routing_hints: Hints for downstream processing
        reasoning: Explanation of classification
    """

    intent: Intent = Intent.UNKNOWN
    confidence: float = 0.0
    secondary_intents: list[Intent] = field(default_factory=list)
    routing_hints: dict[str, Any] = field(default_factory=dict)
    reasoning: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "intent": self.intent.value,
            "confidence": self.confidence,
            "secondary_intents": [i.value for i in self.secondary_intents],
            "routing_hints": self.routing_hints,
            "reasoning": self.reasoning,
        }


# Prompt for LLM-based classification
CLASSIFICATION_PROMPT = """You are classifying user queries for a clinical research QA system.

Classify the following query into ONE of these categories:
- QA: Questions seeking information or explanations (e.g., "What is TB-LAM?", "How many patients?")
- DATA: Requests for data analysis, statistics, or code (e.g., "Calculate the average", "Plot the results", "Show me a chart")
- TOOL: Requests to use specific tools or perform actions (e.g., "Upload a file", "Export data", "Generate a report")
- CLARIFICATION: Vague queries needing more information (e.g., "results", "the data")
- CONVERSATIONAL: Greetings or general chat (e.g., "Hello", "Thank you", "Help")

Query: {query}

Respond with exactly:
INTENT: [category]
CONFIDENCE: [0.0-1.0]
REASONING: [brief explanation]"""


# Keywords for rule-based classification
INTENT_KEYWORDS = {
    Intent.QA: [
        "what",
        "how",
        "why",
        "when",
        "where",
        "which",
        "who",
        "explain",
        "describe",
        "tell me",
        "show me",
        "results",
        "findings",
        "outcome",
        "diagnosis",
        "patient",
        "test",
        "tb-lam",
        "igra",
        "hiv",
    ],
    Intent.DATA: [
        "calculate",
        "compute",
        "average",
        "mean",
        "median",
        "count",
        "sum",
        "total",
        "percentage",
        "percent",
        "plot",
        "chart",
        "graph",
        "visualize",
        "visualization",
        "statistics",
        "statistical",
        "analyze",
        "analysis",
        "python",
        "code",
        "script",
        "run",
    ],
    Intent.TOOL: [
        "upload",
        "download",
        "export",
        "import",
        "save",
        "generate report",
        "create",
        "delete",
        "remove",
        "configure",
        "settings",
        "setup",
    ],
    Intent.CONVERSATIONAL: [
        "hello",
        "hi",
        "hey",
        "thanks",
        "thank you",
        "goodbye",
        "bye",
        "help",
        "assist",
        "support",
    ],
}


class RouterNode:
    """Router node for intent classification.

    This node classifies user queries into intent categories
    to route them to appropriate processing pipelines.

    Attributes:
        config: RouterConfig settings
        llm_adapter: Optional LLM adapter for classification

    Example:
        >>> router = RouterNode(llm_adapter=llm)
        >>> result = router.classify("What TB-LAM results?")
        >>> if result.intent == Intent.QA:
        ...     # Route to retrieval pipeline
    """

    def __init__(self, llm_adapter: LLMProtocol | None = None, config: RouterConfig | None = None):
        """Initialize router node.

        Args:
            llm_adapter: LLM adapter for classification
            config: Router configuration
        """
        self.llm_adapter = llm_adapter
        self.config = config or RouterConfig()

        # Disable LLM mode if no adapter
        if llm_adapter is None:
            self.config.use_llm = False

    def classify(self, query: str) -> RouteResult:
        """Classify query intent.

        Args:
            query: User query to classify

        Returns:
            RouteResult with intent and confidence
        """
        if not query or not query.strip():
            return RouteResult(intent=Intent.CLARIFICATION, confidence=1.0, reasoning="Empty query")

        # Try LLM classification first
        if self.config.use_llm and self.llm_adapter:
            try:
                result = self._classify_with_llm(query)
                if result.confidence >= self.config.confidence_threshold:
                    return result
            except Exception as e:
                logger.warning(f"LLM classification failed: {e}")

        # Fallback to rule-based
        return self._classify_with_rules(query)

    def _classify_with_llm(self, query: str) -> RouteResult:
        """Classify using LLM.

        Args:
            query: User query

        Returns:
            RouteResult from LLM
        """
        prompt = CLASSIFICATION_PROMPT.format(query=query)

        response = self.llm_adapter.generate(prompt, temperature=0.0, max_tokens=200)

        return self._parse_llm_response(response)

    def _parse_llm_response(self, response: str) -> RouteResult:
        """Parse LLM classification response.

        Args:
            response: Raw LLM response

        Returns:
            RouteResult
        """
        result = RouteResult()

        # Extract intent
        intent_match = re.search(
            r"INTENT:\s*(QA|DATA|TOOL|CLARIFICATION|CONVERSATIONAL)", response, re.IGNORECASE
        )
        if intent_match:
            intent_str = intent_match.group(1).upper()
            result.intent = Intent[intent_str]
        else:
            result.intent = self.config.fallback_intent

        # Extract confidence
        conf_match = re.search(r"CONFIDENCE:\s*([\d.]+)", response)
        if conf_match:
            result.confidence = min(float(conf_match.group(1)), 1.0)
        else:
            result.confidence = 0.5

        # Extract reasoning
        reason_match = re.search(r"REASONING:\s*(.+?)(?:$|\n)", response, re.DOTALL)
        if reason_match:
            result.reasoning = reason_match.group(1).strip()

        return result

    def _classify_with_rules(self, query: str) -> RouteResult:
        """Classify using keyword rules.

        Args:
            query: User query

        Returns:
            RouteResult from rules
        """
        query_lower = query.lower()

        # Score each intent based on keyword matches
        scores: dict[Intent, float] = {}

        for intent, keywords in INTENT_KEYWORDS.items():
            matches = sum(1 for kw in keywords if kw in query_lower)
            if matches > 0:
                scores[intent] = matches / len(keywords) * 2  # Scale up

        # Get best intent
        if scores:
            best_intent = max(scores, key=scores.get)
            confidence = min(scores[best_intent], 1.0)
        else:
            # Default to QA for unrecognized queries
            best_intent = Intent.QA
            confidence = 0.4

        # Check for clarification needed (very short queries)
        if (
            len(query.split()) <= 2
            and best_intent != Intent.CONVERSATIONAL
            and not any(kw in query_lower for kw in ["?", "what", "how", "show"])
            and confidence < 0.6
        ):
            best_intent = Intent.CLARIFICATION
            confidence = 0.7

        # Build routing hints
        hints = self._generate_routing_hints(query, best_intent)

        return RouteResult(
            intent=best_intent,
            confidence=confidence,
            routing_hints=hints,
            reasoning=f"Rule-based classification with {len(scores)} intent matches",
        )

    def _generate_routing_hints(self, query: str, intent: Intent) -> dict[str, Any]:
        """Generate routing hints for downstream processing.

        Args:
            query: User query
            intent: Classified intent

        Returns:
            Routing hints dictionary
        """
        hints = {}
        query_lower = query.lower()

        if intent == Intent.QA:
            # Hints for QA pipeline
            hints["use_retrieval"] = True
            hints["use_reranker"] = True

            # Check if asking about specific entities
            if "patient" in query_lower:
                hints["entity_type"] = "patient"
            elif "form" in query_lower or "document" in query_lower:
                hints["entity_type"] = "document"

        elif intent == Intent.DATA:
            # Hints for data/code pipeline
            hints["use_code_interpreter"] = True

            if any(w in query_lower for w in ["plot", "chart", "graph", "visualize"]):
                hints["output_type"] = "visualization"
            elif any(w in query_lower for w in ["calculate", "compute", "average"]):
                hints["output_type"] = "calculation"
            else:
                hints["output_type"] = "analysis"

        elif intent == Intent.TOOL:
            # Hints for tool execution
            if "upload" in query_lower:
                hints["tool"] = "upload"
            elif "export" in query_lower or "download" in query_lower:
                hints["tool"] = "export"
            elif "report" in query_lower:
                hints["tool"] = "report_generator"

        elif intent == Intent.CLARIFICATION:
            # Hints for clarification
            hints["needs_clarification"] = True
            hints["suggested_clarification"] = self._suggest_clarification(query)

        return hints

    def _suggest_clarification(self, query: str) -> str:
        """Suggest clarification for vague queries.

        Args:
            query: Original query

        Returns:
            Clarification suggestion
        """
        suggestions = [
            "Could you specify what data or results you're interested in?",
            "Are you looking for specific patient records, test results, or form data?",
            "What time period or study phase are you asking about?",
        ]

        # Pick suggestion based on query content
        if "result" in query.lower():
            return "Which test results are you interested in? (TB-LAM, IGRA, HIV, etc.)"
        elif "data" in query.lower():
            return "What specific data would you like to analyze?"
        else:
            return suggestions[0]

    def route(self, query: str) -> tuple[Intent, dict[str, Any]]:
        """Classify and return intent with hints.

        Convenience method that returns just intent and hints.

        Args:
            query: User query

        Returns:
            Tuple of (intent, routing_hints)
        """
        result = self.classify(query)
        return result.intent, result.routing_hints

    def __call__(self, state: dict[str, Any]) -> dict[str, Any]:
        """LangGraph node interface.

        Args:
            state: Current graph state with 'query' key

        Returns:
            Updated state with routing information
        """
        query = state.get("query", "")

        result = self.classify(query)

        return {
            **state,
            "intent": result.intent.value,
            "intent_confidence": result.confidence,
            "routing_hints": result.routing_hints,
            "route_reasoning": result.reasoning,
            "needs_clarification": result.intent == Intent.CLARIFICATION,
        }


def create_router_node(llm_adapter: LLMProtocol | None = None, use_llm: bool = True) -> RouterNode:
    """Create a router node.

    Args:
        llm_adapter: LLM adapter for classification
        use_llm: Enable LLM classification

    Returns:
        Configured RouterNode
    """
    config = RouterConfig(use_llm=use_llm)
    return RouterNode(llm_adapter=llm_adapter, config=config)
