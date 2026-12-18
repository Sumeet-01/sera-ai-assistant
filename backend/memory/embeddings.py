"""
S.E.R.A. OS — Embedding Pipeline
Cloud mode (GEMINI_API_KEY set, the default deployment): embeddings come
from Google Gemini via get_ollama() (which returns GeminiClient) and the
local sentence-transformers fallback is NEVER loaded.
Legacy only (no cloud key): Ollama nomic-embed-text → HF fallback.
"""

from __future__ import annotations

from typing import Optional

from loguru import logger

from backend.core.config import settings
from backend.core.ollama_client import get_ollama


# Global fallback model for sentence-transformers
_hf_model = None
_hf_loading = False

# Exact-text embedding cache (bounded): repeated retrieval queries for
# the same turn/topic are common; cache hits skip the provider call.
_embed_cache: dict[str, list[float]] = {}
_EMBED_CACHE_MAX = 256


def _get_hf_model():
    """Lazy-load the HuggingFace embedding model as fallback."""
    global _hf_model, _hf_loading

    if _hf_model is not None:
        return _hf_model

    if _hf_loading:
        return None

    _hf_loading = True
    try:
        from sentence_transformers import SentenceTransformer
        logger.info("Loading HF embedding model: {} ...", settings.embedding_model_hf)
        _hf_model = SentenceTransformer(settings.embedding_model_hf)
        logger.success("HF Embedding model loaded: {}", settings.embedding_model_hf)
        return _hf_model
    except Exception as e:
        logger.error("Failed to load HF embedding model: {}", e)
        return None
    finally:
        _hf_loading = False


async def embed_text(text: str) -> Optional[list[float]]:
    """Generate embedding for a single text using Ollama (primary) or HF (fallback)."""
    if not text or not text.strip():
        return None

    text = text.strip()

    cached = _embed_cache.get(text)
    if cached is not None:
        return list(cached)

    # Primary: Ollama
    try:
        ollama = get_ollama()
        embedding = await ollama.embed(settings.model_embedding, text)
        if embedding:
            logger.debug("Ollama embedding generated: {} dims", len(embedding))
            if len(_embed_cache) >= _EMBED_CACHE_MAX:
                _embed_cache.pop(next(iter(_embed_cache)))
            _embed_cache[text] = list(embedding)
            return embedding
    except Exception as e:
        logger.warning("Ollama embedding failed, trying HF fallback: {}", e)

    # Cloud-only: with a Gemini key set, never load a local embedding model.
    if settings.gemini_api_key:
        logger.warning("Cloud embedding unavailable — not loading local HF model (cloud-only mode)")
        return None

    # Fallback: sentence-transformers (legacy, no cloud key only)
    try:
        model = _get_hf_model()
        if model is not None:
            embedding = model.encode(text, normalize_embeddings=True)
            logger.debug("HF embedding generated: {} dims", len(embedding))
            return embedding.tolist()
    except Exception as e:
        logger.error("HF embedding failed: {}", e)

    return None


async def embed_batch(texts: list[str]) -> Optional[list[list[float]]]:
    """Generate embeddings for a batch of texts using Ollama (primary) or HF (fallback)."""
    if not texts:
        return None

    # Primary: Ollama (sequential for now, could be batched)
    results = []
    ollama_failed = False
    
    try:
        ollama = get_ollama()
        for text in texts:
            if not text or not text.strip():
                results.append(None)
                continue
            embedding = await ollama.embed(settings.model_embedding, text.strip())
            results.append(embedding if embedding else None)
        
        if any(r is not None for r in results):
            logger.debug("Ollama batch embedding: {}/{} succeeded", 
                        sum(1 for r in results if r), len(results))
            return results
    except Exception as e:
        logger.warning("Ollama batch embedding failed, trying HF fallback: {}", e)
        ollama_failed = True

    # Cloud-only: never load the local HF model when a cloud key is set.
    if settings.gemini_api_key:
        while len(results) < len(texts):
            results.append(None)
        return results

    # Fallback: sentence-transformers (legacy, no cloud key only)
    if ollama_failed or not any(r is not None for r in results):
        try:
            model = _get_hf_model()
            if model is not None:
                valid_texts = [t for t in texts if t and t.strip()]
                embeddings = model.encode(valid_texts, normalize_embeddings=True, batch_size=32)
                
                result_iter = iter(embeddings.tolist())
                final_results = []
                for text in texts:
                    if not text or not text.strip():
                        final_results.append(None)
                    else:
                        final_results.append(next(result_iter))
                return final_results
        except Exception as e:
            logger.error("HF batch embedding failed: {}", e)

    return results
