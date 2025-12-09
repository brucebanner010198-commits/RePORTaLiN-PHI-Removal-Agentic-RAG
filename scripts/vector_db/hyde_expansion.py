"""HyDE (Hypothetical Document Embeddings) Query Expansion for RePORTaLiN v2.0.

This module implements Hypothetical Document Embeddings (HyDE) for query expansion,
a technique that improves retrieval accuracy by generating hypothetical documents
that would answer the query, then using those documents for embedding-based search.

Architecture:
    HyDE works by leveraging an LLM to generate a hypothetical answer/document,
    then embedding that hypothetical document for vector search. This bridges
    the gap between user queries (often short/informal) and documents (longer/formal).

    Query → [LLM] → Hypothetical Document → [Embedding] → Vector Search
                         ↓
              "A document that would answer this query..."

Key Features:
    - LLM-powered hypothetical document generation
    - Medical/clinical domain-optimized prompts
    - Multiple hypothesis generation for diversity
    - Embedding-based retrieval with hypothetical documents
    - Configurable generation parameters
    - Fallback to original query on failure

Benefits for Clinical Data:
    - Expands medical abbreviations and terminology
    - Generates clinically-appropriate context
    - Bridges gap between clinical queries and documentation
    - Handles domain-specific language patterns

Research Background:
    HyDE (Hypothetical Document Embeddings) was introduced in:
    "Precise Zero-Shot Dense Retrieval without Relevance Labels"
    Gao et al., 2022 (arXiv:2212.10496)

Usage:
    >>> from scripts.vector_db.hyde_expansion import HyDEExpander
    >>> expander = HyDEExpander()
    >>> hypothetical_doc = expander.expand_query(
    ...     "TB diagnosis criteria"
    ... )
    >>> print(hypothetical_doc)
    # "Tuberculosis diagnosis typically involves clinical evaluation,
    #  chest X-ray, sputum smear microscopy, culture, and molecular tests
    #  like GeneXpert MTB/RIF. Key criteria include..."

See Also:
    - scripts/vector_db/hybrid_retriever.py: Integration with retrieval pipeline
    - scripts/vector_db/cross_encoder_reranker.py: Post-retrieval reranking
    - RePORTaLiN v2.0 Architecture Specification Section 3.3
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Union
import hashlib
import json
from pathlib import Path

logger = logging.getLogger(__name__)

__all__ = [
    'HyDEExpander',
    'HyDEConfig',
    'HyDEResult',
    'create_hyde_expander',
]


# Medical/clinical domain prompts for HyDE generation
CLINICAL_HYDE_PROMPTS = {
    "default": """You are a medical documentation expert. Given a clinical research query,
write a detailed hypothetical document passage that would perfectly answer this query.
The document should contain relevant medical terminology, clinical findings, and evidence-based information.

Query: {query}

Write a detailed document passage (2-3 paragraphs) that would answer this query:""",

    "tuberculosis": """You are a TB/tuberculosis clinical research expert. Given a query about tuberculosis,
write a detailed hypothetical document passage from a clinical research study that would answer this query.
Include relevant clinical findings, diagnostic criteria, treatment protocols, and epidemiological data.

Query: {query}

Write a detailed clinical document passage (2-3 paragraphs) that would answer this query:""",

    "patient_data": """You are a clinical data analyst. Given a query about patient data or clinical records,
write a hypothetical document passage that would contain the relevant patient information, lab results,
diagnoses, or treatment records that would answer this query.

Query: {query}

Write a detailed clinical data passage (2-3 paragraphs) that would answer this query:""",

    "diagnostic": """You are a clinical diagnostician. Given a query about medical diagnosis or test results,
write a hypothetical document passage that would contain diagnostic criteria, test interpretations,
and clinical findings that would answer this query.

Query: {query}

Write a detailed diagnostic report passage (2-3 paragraphs) that would answer this query:""",

    "treatment": """You are a clinical treatment specialist. Given a query about medical treatment or therapy,
write a hypothetical document passage that would contain treatment protocols, medication information,
dosing guidelines, and clinical outcomes that would answer this query.

Query: {query}

Write a detailed treatment documentation passage (2-3 paragraphs) that would answer this query:""",

    "epidemiology": """You are an epidemiologist and public health researcher. Given a query about disease patterns,
risk factors, or population health, write a hypothetical document passage that would contain
epidemiological data, statistical findings, and public health insights that would answer this query.

Query: {query}

Write a detailed epidemiological report passage (2-3 paragraphs) that would answer this query:""",
}


@dataclass
class HyDEConfig:
    """Configuration for HyDE query expansion.

    Attributes:
        llm_callable: Callable that takes a prompt and returns generated text.
            Should accept a string prompt and return a string response.
            If None, uses a simple template-based fallback.
        prompt_template: Prompt template for hypothetical document generation.
            Use {query} placeholder for the user query.
        domain: Domain hint for selecting specialized prompts.
            Options: "default", "tuberculosis", "patient_data", "diagnostic",
            "treatment", "epidemiology"
        num_hypotheses: Number of hypothetical documents to generate (for diversity)
        max_tokens: Maximum tokens for LLM generation
        temperature: LLM temperature for generation (higher = more diverse)
        cache_enabled: Whether to cache generated hypotheses
        cache_dir: Directory for hypothesis cache
    """
    llm_callable: Optional[Callable[[str], str]] = None
    prompt_template: Optional[str] = None
    domain: str = "default"
    num_hypotheses: int = 1
    max_tokens: int = 512
    temperature: float = 0.7
    cache_enabled: bool = True
    cache_dir: Optional[Path] = None


@dataclass
class HyDEResult:
    """Container for HyDE expansion result.

    Attributes:
        original_query: The original user query
        hypothetical_documents: List of generated hypothetical documents
        combined_query: Combined query for retrieval (original + hypothetical)
        domain: Domain used for generation
        from_cache: Whether result was retrieved from cache
    """
    original_query: str
    hypothetical_documents: List[str]
    combined_query: str
    domain: str
    from_cache: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            'original_query': self.original_query,
            'hypothetical_documents': self.hypothetical_documents,
            'combined_query': self.combined_query,
            'domain': self.domain,
            'from_cache': self.from_cache
        }


class HyDEExpander:
    """HyDE (Hypothetical Document Embeddings) query expander.

    This class generates hypothetical documents that would answer a given query,
    which can then be used for improved embedding-based retrieval. The technique
    is particularly effective for bridging the vocabulary gap between user queries
    and document content.

    The expander supports multiple domains with specialized prompts optimized for
    clinical/medical research data. It can also cache generated hypotheses to
    avoid redundant LLM calls.

    Attributes:
        config: HyDEConfig instance
        cache: Dictionary cache for generated hypotheses

    Example:
        >>> # With a local LLM
        >>> def my_llm(prompt):
        ...     return generate_response(prompt)
        >>>
        >>> expander = HyDEExpander(llm_callable=my_llm)
        >>> result = expander.expand("What are TB symptoms?")
        >>> print(result.hypothetical_documents[0])
        # "Tuberculosis symptoms typically include persistent cough..."
        >>>
        >>> # Use combined query for retrieval
        >>> embeddings = embed(result.combined_query)
    """

    def __init__(
        self,
        config: Optional[HyDEConfig] = None,
        llm_callable: Optional[Callable[[str], str]] = None,
        domain: str = "default"
    ):
        """Initialize HyDE expander.

        Args:
            config: HyDEConfig instance (takes precedence)
            llm_callable: Callable for LLM generation
            domain: Domain hint for prompt selection
        """
        if config is None:
            config = HyDEConfig(
                llm_callable=llm_callable,
                domain=domain
            )

        self.config = config
        self._cache: Dict[str, HyDEResult] = {}

        # Set up cache directory
        if self.config.cache_enabled and self.config.cache_dir:
            self.config.cache_dir.mkdir(parents=True, exist_ok=True)

    def _get_prompt(self, query: str, domain: Optional[str] = None) -> str:
        """Get the prompt for generating hypothetical document.

        Args:
            query: User query
            domain: Optional domain override

        Returns:
            Formatted prompt string
        """
        domain = domain or self.config.domain

        # Use custom template if provided
        if self.config.prompt_template:
            return self.config.prompt_template.format(query=query)

        # Use domain-specific prompt
        template = CLINICAL_HYDE_PROMPTS.get(domain, CLINICAL_HYDE_PROMPTS["default"])
        return template.format(query=query)

    def _get_cache_key(self, query: str, domain: str) -> str:
        """Generate cache key for query."""
        key_data = f"{query}:{domain}:{self.config.num_hypotheses}"
        return hashlib.md5(key_data.encode()).hexdigest()

    def _load_from_cache(self, cache_key: str) -> Optional[HyDEResult]:
        """Load result from cache if available."""
        # Check memory cache first
        if cache_key in self._cache:
            result = self._cache[cache_key]
            result.from_cache = True
            return result

        # Check disk cache
        if self.config.cache_enabled and self.config.cache_dir:
            cache_file = self.config.cache_dir / f"{cache_key}.json"
            if cache_file.exists():
                try:
                    with open(cache_file) as f:
                        data = json.load(f)
                    result = HyDEResult(**data)
                    result.from_cache = True
                    self._cache[cache_key] = result
                    return result
                except Exception as e:
                    logger.warning(f"Failed to load cache: {e}")

        return None

    def _save_to_cache(self, cache_key: str, result: HyDEResult) -> None:
        """Save result to cache."""
        self._cache[cache_key] = result

        if self.config.cache_enabled and self.config.cache_dir:
            cache_file = self.config.cache_dir / f"{cache_key}.json"
            try:
                with open(cache_file, 'w') as f:
                    json.dump(result.to_dict(), f)
            except Exception as e:
                logger.warning(f"Failed to save cache: {e}")

    def _generate_hypothesis(self, query: str, domain: str) -> str:
        """Generate a single hypothetical document.

        Args:
            query: User query
            domain: Domain for prompt selection

        Returns:
            Generated hypothetical document text
        """
        prompt = self._get_prompt(query, domain)

        # Use LLM if available
        if self.config.llm_callable:
            try:
                response = self.config.llm_callable(prompt)
                return response.strip()
            except Exception as e:
                logger.warning(f"LLM generation failed: {e}, using fallback")

        # Fallback: simple template-based expansion
        return self._fallback_expansion(query, domain)

    def _fallback_expansion(self, query: str, domain: str) -> str:
        """Fallback expansion when LLM is not available.

        Generates a simple template-based hypothetical document using
        medical terminology expansion.
        """
        # Medical abbreviation expansions
        expansions = {
            'TB': 'tuberculosis',
            'HIV': 'human immunodeficiency virus',
            'LAM': 'lipoarabinomannan',
            'IGRA': 'interferon-gamma release assay',
            'TST': 'tuberculin skin test',
            'AFB': 'acid-fast bacilli',
            'CXR': 'chest X-ray',
            'MDR': 'multi-drug resistant',
            'XDR': 'extensively drug-resistant',
            'DOT': 'directly observed therapy',
            'HHC': 'household contact',
            'LTBI': 'latent tuberculosis infection',
            'CBC': 'complete blood count',
            'BMI': 'body mass index',
        }

        expanded_query = query
        for abbrev, full in expansions.items():
            if abbrev in query.upper():
                expanded_query = f"{expanded_query}. {full}"

        # Generate domain-specific context
        domain_context = {
            'tuberculosis': "This relates to tuberculosis diagnosis, treatment, or epidemiology.",
            'patient_data': "This involves clinical patient records, laboratory results, or medical history.",
            'diagnostic': "This concerns medical diagnostic procedures, tests, or criteria.",
            'treatment': "This involves medical treatment protocols, medications, or therapeutic interventions.",
            'epidemiology': "This relates to disease patterns, risk factors, or population health data.",
            'default': "This relates to clinical research data and medical documentation."
        }

        context = domain_context.get(domain, domain_context['default'])

        return f"{expanded_query}. {context} The relevant documentation would include clinical findings, data values, and research context."

    def expand(
        self,
        query: str,
        domain: Optional[str] = None,
        num_hypotheses: Optional[int] = None
    ) -> HyDEResult:
        """Expand a query using HyDE.

        Generates hypothetical documents that would answer the query,
        which can be used for improved retrieval.

        Args:
            query: User query to expand
            domain: Optional domain override
            num_hypotheses: Optional override for number of hypotheses

        Returns:
            HyDEResult with hypothetical documents and combined query
        """
        domain = domain or self.config.domain
        num_hypotheses = num_hypotheses or self.config.num_hypotheses

        # Check cache
        cache_key = self._get_cache_key(query, domain)
        cached_result = self._load_from_cache(cache_key)
        if cached_result:
            logger.debug(f"HyDE cache hit for query: {query[:50]}...")
            return cached_result

        logger.info(f"Generating HyDE hypotheses for: {query[:50]}...")

        # Generate hypothetical documents
        hypothetical_docs = []
        for i in range(num_hypotheses):
            hypothesis = self._generate_hypothesis(query, domain)
            hypothetical_docs.append(hypothesis)

        # Create combined query (original + hypothetical for embedding)
        # The combined query will be embedded for similarity search
        combined = f"{query}\n\n{' '.join(hypothetical_docs)}"

        result = HyDEResult(
            original_query=query,
            hypothetical_documents=hypothetical_docs,
            combined_query=combined,
            domain=domain,
            from_cache=False
        )

        # Cache result
        self._save_to_cache(cache_key, result)

        return result

    def expand_query(
        self,
        query: str,
        domain: Optional[str] = None
    ) -> str:
        """Simple interface to get expanded query string.

        Args:
            query: User query
            domain: Optional domain override

        Returns:
            Combined query string (original + hypothetical)
        """
        result = self.expand(query, domain)
        return result.combined_query

    def get_hypothetical_document(
        self,
        query: str,
        domain: Optional[str] = None
    ) -> str:
        """Get the first hypothetical document for a query.

        Args:
            query: User query
            domain: Optional domain override

        Returns:
            First hypothetical document text
        """
        result = self.expand(query, domain)
        return result.hypothetical_documents[0] if result.hypothetical_documents else query

    def expand_for_embedding(
        self,
        query: str,
        domain: Optional[str] = None,
        include_original: bool = True
    ) -> List[str]:
        """Get texts to embed for retrieval.

        Returns a list of texts that should be embedded for similarity search.
        This includes the original query and/or hypothetical documents.

        Args:
            query: User query
            domain: Optional domain override
            include_original: Whether to include original query in results

        Returns:
            List of texts to embed
        """
        result = self.expand(query, domain)

        texts = []
        if include_original:
            texts.append(query)
        texts.extend(result.hypothetical_documents)

        return texts

    def clear_cache(self) -> None:
        """Clear the hypothesis cache."""
        self._cache.clear()

        if self.config.cache_dir and self.config.cache_dir.exists():
            for cache_file in self.config.cache_dir.glob("*.json"):
                try:
                    cache_file.unlink()
                except Exception as e:
                    logger.warning(f"Failed to delete cache file: {e}")

    def get_stats(self) -> Dict[str, Any]:
        """Get expander statistics.

        Returns:
            Dictionary with cache and config info
        """
        return {
            'domain': self.config.domain,
            'num_hypotheses': self.config.num_hypotheses,
            'has_llm': self.config.llm_callable is not None,
            'cache_enabled': self.config.cache_enabled,
            'cache_size': len(self._cache),
            'available_domains': list(CLINICAL_HYDE_PROMPTS.keys())
        }


def create_hyde_expander(
    llm_callable: Optional[Callable[[str], str]] = None,
    domain: str = "tuberculosis",
    num_hypotheses: int = 1,
    cache_enabled: bool = True,
    cache_dir: Optional[Path] = None
) -> HyDEExpander:
    """Factory function to create a HyDE expander.

    Args:
        llm_callable: Callable for LLM generation (optional)
        domain: Domain for prompts (default: "tuberculosis" for RePORTaLiN)
        num_hypotheses: Number of hypotheses to generate
        cache_enabled: Whether to enable caching
        cache_dir: Cache directory path

    Returns:
        Configured HyDEExpander instance

    Example:
        >>> # With local LLM
        >>> def my_llm(prompt):
        ...     return generate(prompt)
        >>> expander = create_hyde_expander(llm_callable=my_llm)
        >>>
        >>> # Without LLM (uses fallback expansion)
        >>> expander = create_hyde_expander(domain="diagnostic")
    """
    config = HyDEConfig(
        llm_callable=llm_callable,
        domain=domain,
        num_hypotheses=num_hypotheses,
        cache_enabled=cache_enabled,
        cache_dir=cache_dir
    )

    return HyDEExpander(config=config)


# Domain-specific convenience functions
def expand_clinical_query(
    query: str,
    llm_callable: Optional[Callable[[str], str]] = None
) -> str:
    """Expand a clinical/medical query using HyDE.

    Convenience function for one-off query expansion.

    Args:
        query: Clinical query to expand
        llm_callable: Optional LLM callable

    Returns:
        Expanded query string
    """
    expander = HyDEExpander(
        config=HyDEConfig(
            llm_callable=llm_callable,
            domain="default",
            cache_enabled=False
        )
    )
    return expander.expand_query(query)


def expand_tb_query(
    query: str,
    llm_callable: Optional[Callable[[str], str]] = None
) -> str:
    """Expand a tuberculosis-related query using HyDE.

    Specialized function for TB/tuberculosis queries.

    Args:
        query: TB-related query to expand
        llm_callable: Optional LLM callable

    Returns:
        Expanded query string
    """
    expander = HyDEExpander(
        config=HyDEConfig(
            llm_callable=llm_callable,
            domain="tuberculosis",
            cache_enabled=False
        )
    )
    return expander.expand_query(query)
