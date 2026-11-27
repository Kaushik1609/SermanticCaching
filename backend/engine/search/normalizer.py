"""Query Normalization, Pre-Embedding Canonicalization & Exact Key Hashing.

Rules from PRD §3:
- Normalization (normalize(q)): Unicode NFKC, trim, collapse whitespace.
  Casing is KEPT for query_text storage, LLM input, and Match Verifier.
- Pre-embedding canonicalization (canonicalize_for_embedding(q)):
  Strips leading conversational filler prefixes and expands targeted shorthand
  tech abbreviations (ml, nlp, cnn, venv, llm, k8s, js, ts, db, ai) before embedding.
- exact_key = sha256(strip_trailing_punct(lower(normalize(q))) + "|" + context_key + "|" + config_hash)
- config_hash = sha256(provider | model | temperature | system_prompt)
"""

import hashlib
import unicodedata
import re

# Shorthand tech abbreviations under-aligned by all-MiniLM-L6-v2.
# Deliberately excludes standard protocol terms (http, sql, api, csv) that the
# model already represents cleanly without expansion.
_SHORTHAND_MAP = {
    "ml": "machine learning",
    "nlp": "natural language processing",
    "cnn": "convolutional neural network",
    "cnns": "convolutional neural networks",
    "venv": "virtual environment",
    "llm": "large language model",
    "llms": "large language models",
    "k8s": "kubernetes",
    "js": "javascript",
    "ts": "typescript",
    "db": "database",
    "ai": "artificial intelligence",
}

_SHORTHAND_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in _SHORTHAND_MAP) + r")\b",
    re.IGNORECASE,
)

_FILLER_PREFIX_RE = re.compile(
    r"^(?:can you please|could you please|would you please|can you|could you|please|tell me)\s+",
    re.IGNORECASE,
)

_TRAILING_PUNCT_RE = re.compile(r"[?!.,;:]+$")


def normalize(query: str) -> str:
    """Normalize query text: Unicode NFKC, collapse whitespace, strip leading/trailing spaces.

    Letter casing is preserved so downstream storage, LLM prompts, and verifier checks
    keep the original surface form.
    """
    if not query:
        return ""
    text = unicodedata.normalize("NFKC", query)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def canonicalize_for_embedding(query: str) -> str:
    """Canonicalize normalized query text specifically for embedding similarity.

    Applies normalize(), trims leading conversational filler when non-empty content
    remains, and expands targeted shorthand abbreviations.
    """
    text = normalize(query)
    if not text:
        return ""

    stripped = _FILLER_PREFIX_RE.sub("", text).strip()
    if stripped:
        text = stripped

    return _SHORTHAND_RE.sub(lambda m: _SHORTHAND_MAP[m.group(0).lower()], text)


def compute_config_hash(
    provider: str = "mock",
    model: str = "default",
    temperature: float = 0.0,
    system_prompt: str = "",
) -> str:
    """Hash LLM generation configuration to ensure answers are only reused under identical configs."""
    raw = f"{provider.lower()}|{model.lower()}|{temperature}|{system_prompt.strip()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def compute_exact_key(
    query: str,
    context_key: str = "default",
    config_hash: str = "default_config",
) -> str:
    """Compute 64-char SHA256 exact match key.

    Lowercases normalized query and strips trailing punctuation (?!.,;:) so trivial
    punctuation variations become instant exact hits without affecting internal tokens
    such as 3.11, C++, or HTTP/1.1.
    """
    norm_lower = normalize(query).lower()
    norm_lower = _TRAILING_PUNCT_RE.sub("", norm_lower).strip()
    raw = f"{norm_lower}|{context_key}|{config_hash}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()

