"""
S.E.R.A — Search Engine
Privacy-first web intelligence via locally hosted SearXNG.
Implements local Retrieval-Augmented Generation (RAG) for real-time data.
"""

from __future__ import annotations
import httpx
from loguru import logger
from backend.config import settings


class SearchEngine:
    def __init__(self) -> None:
        self._base = settings.searxng_url.rstrip("/")
        self._limit = settings.search_results_limit
        self._client = httpx.AsyncClient(timeout=10.0)

    async def search(self, query: str, categories: list[str] | None = None) -> str:
        """
        Run a search on the local SearXNG instance and return a concise
        plain-text summary suitable for LLM context injection.
        """
        params: dict = {
            "q": query,
            "format": "json",
            "pageno": 1,
            "language": "en-IN",
        }
        if categories:
            params["categories"] = ",".join(categories)

        try:
            resp = await self._client.get(f"{self._base}/search", params=params)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPStatusError as e:
            logger.error("SearXNG HTTP error: {}", e)
            return f"Search failed: {e.response.status_code}"
        except Exception as e:
            logger.error("SearXNG error: {}", e)
            return f"Search unavailable: {e}"

        results = data.get("results", [])[: self._limit]
        if not results:
            return "No results found."

        lines = [f"Search results for: '{query}'\n"]
        for i, r in enumerate(results, 1):
            title = r.get("title", "No title")
            url = r.get("url", "")
            snippet = r.get("content", "").strip().replace("\n", " ")[:300]
            lines.append(f"{i}. **{title}**\n   {snippet}\n   Source: {url}\n")

        return "\n".join(lines)

    async def news(self, query: str) -> str:
        return await self.search(query, categories=["news"])

    async def close(self) -> None:
        await self._client.aclose()


search_engine = SearchEngine()
