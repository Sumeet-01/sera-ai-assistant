"""
S.E.R.A. OS — Web Search Tool
Graceful fallback chain: Tavily → DuckDuckGo.
Returns structured JSON results.
"""

from __future__ import annotations

import json
from typing import Any

from loguru import logger

from backend.core.config import settings


async def search(query: str, num_results: int = 5) -> str:
    """
    Search the web with fallback chain.
    1. Try Tavily Search API (if TAVILY_API_KEY in env)
    2. Fall back to DuckDuckGo (no API key needed)
    Returns: JSON string with search results
    """
    if not query.strip():
        return json.dumps({"error": "Empty search query"})

    # 1. Tavily
    if settings.tavily_api_key:
        try:
            result = await _tavily_search(query, num_results)
            if result:
                return json.dumps(result, indent=2)
        except Exception as e:
            logger.warning("Tavily search failed: {}", e)

    # 2. DuckDuckGo fallback
    try:
        result = await _duckduckgo_search(query, num_results)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error("All search backends failed: {}", e)
        return json.dumps({"error": f"Search failed: {e}", "results": []})


async def _tavily_search(query: str, num_results: int) -> list[dict]:
    """Search using Tavily API."""
    import httpx

    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": settings.tavily_api_key,
                "query": query,
                "max_results": num_results,
                "include_answer": True,
            },
        )
        response.raise_for_status()
        data = response.json()

        results = []
        for r in data.get("results", [])[:num_results]:
            results.append({
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "snippet": r.get("content", "")[:300],
            })

        if data.get("answer"):
            results.insert(0, {
                "title": "AI Summary",
                "url": "",
                "snippet": data["answer"],
            })

        return results


async def _duckduckgo_search(query: str, num_results: int) -> list[dict]:
    """Search using DuckDuckGo (no API key required)."""
    try:
        from duckduckgo_search import DDGS

        results = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=num_results):
                results.append({
                    "title": r.get("title", ""),
                    "url": r.get("href", ""),
                    "snippet": r.get("body", "")[:300],
                })

        return results
    except ImportError:
        logger.warning("duckduckgo-search not installed, search unavailable")
        return [{"title": "Search unavailable", "url": "", "snippet": "Install duckduckgo-search package"}]
