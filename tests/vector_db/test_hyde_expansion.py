"""Unit tests for HyDE (Hypothetical Document Embeddings) query expansion.

Tests the HyDEExpander class and related functions for generating
hypothetical documents to improve retrieval accuracy.
"""

import pytest
import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts.vector_db.hyde_expansion import (
    HyDEExpander,
    HyDEConfig,
    HyDEResult,
    create_hyde_expander,
    expand_clinical_query,
    expand_tb_query,
    CLINICAL_HYDE_PROMPTS,
)


class TestHyDEConfig:
    """Tests for HyDEConfig dataclass."""

    def test_default_config(self):
        """Test default configuration values."""
        config = HyDEConfig()
        assert config.llm_callable is None
        assert config.prompt_template is None
        assert config.domain == "default"
        assert config.num_hypotheses == 1
        assert config.max_tokens == 512
        assert config.temperature == 0.7
        assert config.cache_enabled is True

    def test_custom_config(self):
        """Test custom configuration."""
        mock_llm = MagicMock()
        config = HyDEConfig(
            llm_callable=mock_llm,
            domain="tuberculosis",
            num_hypotheses=3,
            temperature=0.5,
            cache_enabled=False
        )
        assert config.llm_callable is mock_llm
        assert config.domain == "tuberculosis"
        assert config.num_hypotheses == 3
        assert config.temperature == 0.5
        assert config.cache_enabled is False


class TestHyDEResult:
    """Tests for HyDEResult dataclass."""

    def test_creation(self):
        """Test result creation."""
        result = HyDEResult(
            original_query="TB symptoms",
            hypothetical_documents=["Tuberculosis symptoms include..."],
            combined_query="TB symptoms\n\nTuberculosis symptoms include...",
            domain="tuberculosis",
            from_cache=False
        )
        assert result.original_query == "TB symptoms"
        assert len(result.hypothetical_documents) == 1
        assert result.domain == "tuberculosis"
        assert result.from_cache is False

    def test_to_dict(self):
        """Test to_dict method."""
        result = HyDEResult(
            original_query="test query",
            hypothetical_documents=["hypo doc"],
            combined_query="combined",
            domain="default",
            from_cache=True
        )
        d = result.to_dict()
        assert d["original_query"] == "test query"
        assert d["hypothetical_documents"] == ["hypo doc"]
        assert d["combined_query"] == "combined"
        assert d["domain"] == "default"
        assert d["from_cache"] is True


class TestHyDEExpanderInit:
    """Tests for HyDEExpander initialization."""

    def test_init_with_defaults(self):
        """Test initialization with default config."""
        expander = HyDEExpander()
        assert expander.config.domain == "default"
        assert expander.config.llm_callable is None

    def test_init_with_llm_callable(self):
        """Test initialization with LLM callable."""
        mock_llm = MagicMock()
        expander = HyDEExpander(llm_callable=mock_llm)
        assert expander.config.llm_callable is mock_llm

    def test_init_with_domain(self):
        """Test initialization with domain."""
        expander = HyDEExpander(domain="tuberculosis")
        assert expander.config.domain == "tuberculosis"

    def test_init_with_config(self):
        """Test initialization with HyDEConfig."""
        config = HyDEConfig(domain="diagnostic", num_hypotheses=2)
        expander = HyDEExpander(config=config)
        assert expander.config.domain == "diagnostic"
        assert expander.config.num_hypotheses == 2


class TestHyDEExpanderFallback:
    """Tests for HyDEExpander fallback expansion (without LLM)."""

    def test_fallback_expands_medical_abbreviations(self):
        """Test that fallback expands medical abbreviations."""
        expander = HyDEExpander()
        result = expander.expand("What is TB diagnosis?")

        # Should include original query
        assert "TB diagnosis" in result.combined_query
        # Should include tuberculosis expansion
        assert "tuberculosis" in result.combined_query.lower()

    def test_fallback_expands_multiple_abbreviations(self):
        """Test fallback with multiple abbreviations."""
        expander = HyDEExpander()
        result = expander.expand("TB patient IGRA and TST results")

        combined = result.combined_query.lower()
        assert "tuberculosis" in combined
        assert "interferon" in combined
        assert "tuberculin skin test" in combined

    def test_fallback_includes_domain_context(self):
        """Test that fallback includes domain-specific context."""
        expander = HyDEExpander(domain="diagnostic")
        result = expander.expand("patient test results")

        # Should include diagnostic domain context
        assert "diagnostic" in result.combined_query.lower()


class TestHyDEExpanderWithLLM:
    """Tests for HyDEExpander with LLM callable."""

    def test_expand_uses_llm(self):
        """Test that expand uses LLM when available."""
        mock_llm = MagicMock(return_value="Generated hypothetical document about TB.")
        expander = HyDEExpander(llm_callable=mock_llm)

        result = expander.expand("TB treatment")

        mock_llm.assert_called_once()
        assert "Generated hypothetical document" in result.combined_query

    def test_expand_falls_back_on_llm_error(self):
        """Test fallback when LLM raises exception."""
        mock_llm = MagicMock(side_effect=Exception("LLM error"))
        expander = HyDEExpander(llm_callable=mock_llm)

        result = expander.expand("TB diagnosis")

        # Should still return a result using fallback
        assert result is not None
        assert "TB diagnosis" in result.combined_query

    def test_expand_with_multiple_hypotheses(self):
        """Test generating multiple hypotheses."""
        call_count = [0]
        def mock_llm(prompt):
            call_count[0] += 1
            return f"Hypothesis {call_count[0]}"

        config = HyDEConfig(llm_callable=mock_llm, num_hypotheses=3)
        expander = HyDEExpander(config=config)

        result = expander.expand("TB treatment")

        assert len(result.hypothetical_documents) == 3
        assert call_count[0] == 3


class TestHyDEExpanderCaching:
    """Tests for HyDEExpander caching functionality."""

    def test_memory_cache_hit(self):
        """Test that same query returns cached result."""
        call_count = [0]
        def mock_llm(prompt):
            call_count[0] += 1
            return "Generated hypothesis"

        expander = HyDEExpander(llm_callable=mock_llm)

        # First call
        result1 = expander.expand("TB diagnosis")
        assert call_count[0] == 1
        assert result1.from_cache is False

        # Second call - should hit cache
        result2 = expander.expand("TB diagnosis")
        assert call_count[0] == 1  # LLM not called again
        assert result2.from_cache is True

    def test_disk_cache(self):
        """Test disk caching functionality."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)

            def mock_llm(prompt):
                return "Cached hypothesis"

            config = HyDEConfig(
                llm_callable=mock_llm,
                cache_enabled=True,
                cache_dir=cache_dir
            )

            # First expander - generates and caches
            expander1 = HyDEExpander(config=config)
            result1 = expander1.expand("TB diagnosis")

            # Verify cache file exists
            cache_files = list(cache_dir.glob("*.json"))
            assert len(cache_files) == 1

            # New expander - should load from disk cache
            config2 = HyDEConfig(
                llm_callable=mock_llm,  # Won't be called
                cache_enabled=True,
                cache_dir=cache_dir
            )
            expander2 = HyDEExpander(config=config2)
            result2 = expander2.expand("TB diagnosis")

            assert result2.from_cache is True

    def test_clear_cache(self):
        """Test cache clearing."""
        expander = HyDEExpander()

        # Generate and cache
        expander.expand("TB diagnosis")
        expander.expand("HIV treatment")

        assert len(expander._cache) == 2

        # Clear cache
        expander.clear_cache()

        assert len(expander._cache) == 0


class TestHyDEExpanderConvenienceMethods:
    """Tests for convenience methods."""

    def test_expand_query_returns_string(self):
        """Test expand_query returns just the combined query string."""
        expander = HyDEExpander()
        result = expander.expand_query("TB diagnosis")

        assert isinstance(result, str)
        assert "TB diagnosis" in result

    def test_get_hypothetical_document(self):
        """Test getting first hypothetical document."""
        mock_llm = MagicMock(return_value="First hypothesis")
        expander = HyDEExpander(llm_callable=mock_llm)

        hypo = expander.get_hypothetical_document("TB diagnosis")

        assert hypo == "First hypothesis"

    def test_expand_for_embedding(self):
        """Test expand_for_embedding returns list of texts."""
        mock_llm = MagicMock(return_value="Hypothesis text")
        expander = HyDEExpander(llm_callable=mock_llm)

        texts = expander.expand_for_embedding("TB diagnosis", include_original=True)

        assert isinstance(texts, list)
        assert len(texts) == 2  # Original + 1 hypothesis
        assert "TB diagnosis" in texts[0]

    def test_expand_for_embedding_without_original(self):
        """Test expand_for_embedding can exclude original query."""
        mock_llm = MagicMock(return_value="Hypothesis only")
        expander = HyDEExpander(llm_callable=mock_llm)

        texts = expander.expand_for_embedding("TB diagnosis", include_original=False)

        assert len(texts) == 1
        assert texts[0] == "Hypothesis only"


class TestHyDEExpanderStats:
    """Tests for get_stats method."""

    def test_get_stats(self):
        """Test get_stats returns expected info."""
        mock_llm = MagicMock()
        config = HyDEConfig(
            llm_callable=mock_llm,
            domain="tuberculosis",
            num_hypotheses=2
        )
        expander = HyDEExpander(config=config)

        stats = expander.get_stats()

        assert stats["domain"] == "tuberculosis"
        assert stats["num_hypotheses"] == 2
        assert stats["has_llm"] is True
        assert "available_domains" in stats
        assert "tuberculosis" in stats["available_domains"]


class TestClinicalHyDEPrompts:
    """Tests for clinical HyDE prompts."""

    def test_all_domains_have_prompts(self):
        """Test that expected domains have prompts."""
        expected_domains = [
            "default",
            "tuberculosis",
            "patient_data",
            "diagnostic",
            "treatment",
            "epidemiology"
        ]

        for domain in expected_domains:
            assert domain in CLINICAL_HYDE_PROMPTS
            assert "{query}" in CLINICAL_HYDE_PROMPTS[domain]

    def test_prompts_format_correctly(self):
        """Test that prompts can be formatted with query."""
        for domain, prompt in CLINICAL_HYDE_PROMPTS.items():
            formatted = prompt.format(query="test query")
            assert "test query" in formatted


class TestCreateHyDEExpander:
    """Tests for create_hyde_expander factory function."""

    def test_create_with_defaults(self):
        """Test factory with default settings."""
        expander = create_hyde_expander()

        # Default domain for RePORTaLiN is tuberculosis
        assert expander.config.domain == "tuberculosis"
        assert expander.config.num_hypotheses == 1
        assert expander.config.cache_enabled is True

    def test_create_with_custom_settings(self):
        """Test factory with custom settings."""
        mock_llm = MagicMock()
        expander = create_hyde_expander(
            llm_callable=mock_llm,
            domain="diagnostic",
            num_hypotheses=2,
            cache_enabled=False
        )

        assert expander.config.llm_callable is mock_llm
        assert expander.config.domain == "diagnostic"
        assert expander.config.num_hypotheses == 2
        assert expander.config.cache_enabled is False


class TestConvenienceFunctions:
    """Tests for module-level convenience functions."""

    def test_expand_clinical_query(self):
        """Test expand_clinical_query function."""
        result = expand_clinical_query("patient diagnosis")

        assert isinstance(result, str)
        assert "patient diagnosis" in result

    def test_expand_tb_query(self):
        """Test expand_tb_query function."""
        result = expand_tb_query("TB treatment protocol")

        assert isinstance(result, str)
        assert "TB treatment protocol" in result
        # Should expand TB
        assert "tuberculosis" in result.lower()

    def test_expand_clinical_query_with_llm(self):
        """Test expand_clinical_query with LLM."""
        mock_llm = MagicMock(return_value="Clinical response")

        result = expand_clinical_query("diagnosis", llm_callable=mock_llm)

        mock_llm.assert_called_once()
        assert "Clinical response" in result

    def test_expand_tb_query_with_llm(self):
        """Test expand_tb_query with LLM."""
        mock_llm = MagicMock(return_value="TB specific response")

        result = expand_tb_query("TB symptoms", llm_callable=mock_llm)

        mock_llm.assert_called_once()
        assert "TB specific response" in result


class TestCustomPromptTemplate:
    """Tests for custom prompt templates."""

    def test_custom_prompt_template(self):
        """Test using a custom prompt template."""
        custom_prompt = "Custom prompt for: {query}. Generate detailed response."
        call_received = []

        def mock_llm(prompt):
            call_received.append(prompt)
            return "Custom response"

        config = HyDEConfig(
            llm_callable=mock_llm,
            prompt_template=custom_prompt
        )
        expander = HyDEExpander(config=config)

        expander.expand("my query")

        assert len(call_received) == 1
        assert "Custom prompt for: my query" in call_received[0]


class TestDomainOverride:
    """Tests for domain override functionality."""

    def test_expand_with_domain_override(self):
        """Test expanding with a different domain than default."""
        expander = HyDEExpander(domain="default")

        # Override to tuberculosis domain
        result = expander.expand("TB symptoms", domain="tuberculosis")

        assert result.domain == "tuberculosis"

    def test_expand_query_with_domain_override(self):
        """Test expand_query with domain override."""
        expander = HyDEExpander(domain="default")

        # Should use the tuberculosis domain context
        result = expander.expand_query("TB diagnosis", domain="tuberculosis")

        # Result should include TB-specific context from fallback
        assert isinstance(result, str)


class TestEdgeCases:
    """Tests for edge cases."""

    def test_empty_query(self):
        """Test handling of empty query."""
        expander = HyDEExpander()
        result = expander.expand("")

        assert result is not None
        assert result.original_query == ""

    def test_very_long_query(self):
        """Test handling of very long query."""
        long_query = "TB diagnosis " * 100
        expander = HyDEExpander()
        result = expander.expand(long_query)

        assert result is not None
        assert result.original_query == long_query

    def test_special_characters_in_query(self):
        """Test handling of special characters."""
        query = "TB-LAM+ results (IGRA > 0.35 IU/mL)"
        expander = HyDEExpander()
        result = expander.expand(query)

        assert result is not None
        assert query in result.combined_query

    def test_unicode_characters(self):
        """Test handling of unicode characters."""
        query = "患者診断 TB diagnosis café résumé"
        expander = HyDEExpander()
        result = expander.expand(query)

        assert result is not None
        assert query in result.combined_query
