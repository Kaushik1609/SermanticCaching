"""Unit tests for query normalization, exact-key hashing, and pre-embedding canonicalization."""

from unittest.mock import patch
import numpy as np

from backend.app.models import QueryRequest
from backend.engine.llm.mock_llm import MockLLM
from backend.engine.search.normalizer import (
    normalize,
    canonicalize_for_embedding,
    compute_exact_key,
    compute_config_hash,
)
from backend.engine.strategies.semantic_verified import SemanticVerifiedStrategy


def test_normalize_unicode_and_whitespace():
    assert normalize("") == ""
    assert normalize("  Hello   \n\t World!  ") == "Hello World!"
    # NFKC normalization (fullwidth characters -> ASCII), casing preserved
    assert normalize("Ｈｅｌｌｏ   Ｐｙｔｈｏｎ") == "Hello Python"


def test_compute_exact_key_trailing_punctuation_insensitive():
    cfg = compute_config_hash("mock", "default", 0.0)
    k1 = compute_exact_key("What is Python?", "default", cfg)
    k2 = compute_exact_key("what is python", "default", cfg)
    k3 = compute_exact_key("What is Python?!  ", "default", cfg)
    assert k1 == k2 == k3


def test_compute_exact_key_preserves_internal_tokens_and_scope():
    cfg = compute_config_hash("mock", "default", 0.0)
    assert compute_exact_key("Python 3.11", "default", cfg) != compute_exact_key("Python 311", "default", cfg)
    assert compute_exact_key("What is C++?", "default", cfg) != compute_exact_key("What is C?", "default", cfg)
    assert compute_exact_key("What is Python?", "ctx_a", cfg) != compute_exact_key("What is Python?", "ctx_b", cfg)


def test_canonicalize_for_embedding_expands_shorthand_and_strips_filler():
    assert canonicalize_for_embedding("") == ""
    assert canonicalize_for_embedding("What does overfitting mean in ML?") == "What does overfitting mean in machine learning?"
    assert canonicalize_for_embedding("Steps to set up a Python venv") == "Steps to set up a Python virtual environment"
    assert canonicalize_for_embedding("Explain CNN architecture.") == "Explain convolutional neural network architecture."
    assert canonicalize_for_embedding("Can you please explain NLP?") == "explain natural language processing?"
    # Filler-only query should not collapse to empty string
    assert canonicalize_for_embedding("please") == "please"


def test_canonicalize_keeps_native_protocol_tokens_intact():
    # Standard protocol tokens (HTTP, SQL, API) should not be blindly expanded
    assert "HTTP" in canonicalize_for_embedding("How do HTTP cookies work?")
    assert "SQL" in canonicalize_for_embedding("How to write a SQL JOIN query?")
    assert "API" in canonicalize_for_embedding("What is a REST API?")


def test_semantic_verified_embeds_canonical_text_but_stores_surface_norm():
    strategy = SemanticVerifiedStrategy(t_hit=0.85, t_low=0.75, llm=MockLLM(latency_ms=0))
    fake_vec = np.ones(384, dtype=np.float32) / np.sqrt(384.0)

    with patch("backend.engine.store.repo.get_by_exact_key", return_value=None), \
         patch("backend.engine.store.repo.search_top_k", return_value=[]), \
         patch("backend.engine.store.repo.insert_entry") as mock_insert, \
         patch("backend.engine.store.repo.log_query"), \
         patch("backend.engine.strategies.semantic_verified.embed", return_value=fake_vec) as mock_embed:

        req = QueryRequest(query="Can you explain ML?")
        res = strategy.handle(req)

        assert res.outcome == "MISS"
        mock_embed.assert_called_once_with("explain machine learning?")
        assert mock_insert.call_args.kwargs["query_text"] == "Can you explain ML?"
