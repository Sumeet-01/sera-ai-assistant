"""
Donna OS — Qdrant Collection Setup
Run this script to initialize Qdrant collections.
Usage: python -m infrastructure.qdrant.collections
"""

from qdrant_client import QdrantClient
from qdrant_client.models import VectorParams, Distance

import os
from dotenv import load_dotenv

load_dotenv()


def setup_collections():
    """Create required Qdrant collections."""
    url = os.getenv("QDRANT_URL", "http://localhost:6333")
    api_key = os.getenv("QDRANT_API_KEY", "")

    client_kwargs = {"url": url, "timeout": 10}
    if api_key:
        client_kwargs["api_key"] = api_key

    client = QdrantClient(**client_kwargs)

    # 768-dim to match the runtime embedding model
    # (nomic-embed-text, backend/core/config.py embedding_dimensions).
    # Running this script first must not create incompatible collections.
    # NOTE: collection names intentionally stay sera_* — those are the
    # storage identifiers the running backend uses (backend/memory/
    # semantic.py); renaming them would orphan existing vectors.
    collections = {
        "sera_semantic": {
            "size": 768,
            "distance": Distance.COSINE,
        },
        "sera_episodic": {
            "size": 768,
            "distance": Distance.COSINE,
        },
    }

    existing = {c.name for c in client.get_collections().collections}

    for name, config in collections.items():
        if name in existing:
            print(f"  ✅ Collection '{name}' already exists")
        else:
            client.create_collection(
                collection_name=name,
                vectors_config=VectorParams(
                    size=config["size"],
                    distance=config["distance"],
                ),
            )
            print(f"  ✨ Created collection '{name}'")

    print("\nQdrant collections ready!")


if __name__ == "__main__":
    setup_collections()
