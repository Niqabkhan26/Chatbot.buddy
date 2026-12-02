"""LLM tools: free DuckDuckGo / optional Tavily web search and long-term memory saving."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

import httpx2

from app import db
from app.config import settings

logger = logging.getLogger("buddy.tools")

WEB_SEARCH_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": (
            "Search the web for up-to-date facts, recent events, documentation, prices, "
            "weather, or anything requiring current online sources."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Focused search query",
                }
            },
            "required": ["query"],
        },
    },
}

SAVE_MEMORY_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "save_memory",
        "description": (
            "Remember a lasting personal fact about the user (such as their name, "
            "preferences, goals, background, or recurring constraints) across future chats."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "fact": {
                    "type": "string",
                    "description": "Concise factual statement about the user",
                },
                "category": {
                    "type": "string",
                    "enum": ["general", "preference", "goal", "work", "personal"],
                },
            },
            "required": ["fact"],
        },
    },
}


def get_enabled_tools(use_web_search: bool = True) -> list[dict[str, Any]]:
    """Return OpenAI-compatible tool definitions enabled for this request."""
    tools = [SAVE_MEMORY_TOOL]
    if use_web_search:
        tools.insert(0, WEB_SEARCH_TOOL)
    return tools


async def _search_tavily(query: str, max_results: int = 5) -> list[dict[str, str]]:
    async with httpx2.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": settings.tavily_api_key,
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
            },
        )
        resp.raise_for_status()
        data = resp.json()
    results: list[dict[str, str]] = []
    for item in data.get("results", [])[:max_results]:
        url = (item.get("url") or "").strip()
        if not url:
            continue
        results.append(
            {
                "title": (item.get("title") or url).strip(),
                "url": url,
                "snippet": (item.get("content") or "").strip()[:450],
            }
        )
    return results


def _search_ddg_sync(query: str, max_results: int = 5) -> list[dict[str, str]]:
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException

    results: list[dict[str, str]] = []
    try:
        with DDGS(timeout=10) as ddgs:
            raw = ddgs.text(query, max_results=max_results, backend="auto")
            for item in raw or []:
                url = (item.get("href") or item.get("url") or "").strip()
                if not url:
                    continue
                results.append(
                    {
                        "title": (item.get("title") or url).strip(),
                        "url": url,
                        "snippet": (item.get("body") or item.get("snippet") or "").strip()[:450],
                    }
                )
    except DDGSException as exc:
        logger.info("DDGS returned no results (%s)", type(exc).__name__)
    return results


async def _search_ddg_instant_fallback(query: str, max_results: int = 3) -> list[dict[str, str]]:
    """Lightweight JSON fallbacks via DuckDuckGo Instant Answer & Wikipedia APIs."""
    hits: list[dict[str, str]] = []
    async with httpx2.AsyncClient(timeout=8.0) as client:
        try:
            resp = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"},
            )
            resp.raise_for_status()
            data = resp.json()
            abstract = (data.get("AbstractText") or "").strip()
            abstract_url = (data.get("AbstractURL") or "").strip()
            heading = (data.get("Heading") or query).strip()
            if abstract and abstract_url:
                hits.append({"title": heading, "url": abstract_url, "snippet": abstract[:450]})
            for topic in data.get("RelatedTopics", []):
                if len(hits) >= max_results:
                    break
                if isinstance(topic, dict) and topic.get("FirstURL") and topic.get("Text"):
                    hits.append(
                        {
                            "title": topic["Text"].split(" - ", 1)[0][:100],
                            "url": topic["FirstURL"],
                            "snippet": topic["Text"][:450],
                        }
                    )
        except Exception:
            pass

        if not hits:
            try:
                w_resp = await client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "list": "search",
                        "srsearch": query,
                        "srlimit": max_results,
                        "utf8": "1",
                        "format": "json",
                    },
                    headers={"User-Agent": "BuddyAssistant/1.0"},
                )
                w_resp.raise_for_status()
                for item in w_resp.json().get("query", {}).get("search", [])[:max_results]:
                    title = (item.get("title") or "").strip()
                    if not title:
                        continue
                    slug = title.replace(" ", "_")
                    snippet = re.sub(r"<[^>]+>", "", item.get("snippet") or "").strip()
                    hits.append(
                        {
                            "title": title,
                            "url": f"https://en.wikipedia.org/wiki/{slug}",
                            "snippet": snippet[:450],
                        }
                    )
            except Exception:
                pass
    return hits[:max_results]


async def search_web(query: str, max_results: int = 5) -> list[dict[str, str]]:
    """Search the web using Tavily if configured, otherwise free DDGS with JSON fallback."""
    clean_query = query.strip()[:300]
    if not clean_query:
        return []
    if settings.tavily_api_key:
        try:
            return await _search_tavily(clean_query, max_results=max_results)
        except Exception as exc:
            logger.warning("Tavily search failed (%s), falling back to DuckDuckGo", type(exc).__name__)
    hits = await asyncio.to_thread(_search_ddg_sync, clean_query, max_results)
    if not hits:
        hits = await _search_ddg_instant_fallback(clean_query, max_results=max_results)
    return hits


async def execute_tool_call(name: str, arguments_json: str) -> dict[str, Any]:
    """Execute a tool requested by the model and return structured output + UI metadata."""
    try:
        args = json.loads(arguments_json) if arguments_json else {}
        if not isinstance(args, dict):
            args = {}
    except json.JSONDecodeError:
        args = {}

    if name == "web_search":
        query = str(args.get("query") or "").strip()
        if not query:
            return {"output": "No search query provided.", "sources": [], "memory": None}
        try:
            hits = await search_web(query, max_results=5)
            if not hits:
                return {"output": f"No web results found for '{query}'.", "sources": [], "memory": None}
            lines = []
            for idx, hit in enumerate(hits, start=1):
                lines.append(f"[{idx}] {hit['title']}\nURL: {hit['url']}\nSnippet: {hit['snippet']}")
            sources = [{"title": h["title"], "url": h["url"]} for h in hits]
            return {"output": "\n\n".join(lines), "sources": sources, "memory": None}
        except Exception as exc:
            logger.warning("Web search tool error: %s", type(exc).__name__)
            return {"output": "Web search failed due to a network error.", "sources": [], "memory": None}

    if name == "save_memory":
        fact = str(args.get("fact") or "").strip()
        category = str(args.get("category") or "general").strip()
        if not fact:
            return {"output": "No memory fact provided.", "sources": [], "memory": None}
        mem = db.add_memory(fact=fact, category=category)
        return {
            "output": f"Saved memory: {mem['fact']}",
            "sources": [],
            "memory": mem,
        }

    return {"output": f"Unknown tool: {name}", "sources": [], "memory": None}
