"""Web search tool — gives agents live data, independent of LLM provider.

Pattern: RAG-lite.
  search(query) -> text snippets -> injected into the LLM prompt ->
  the LLM answers FROM the snippets instead of stale training data.

Provider seam: ddgs (free, keyless) for now. Swap to Tavily/Brave later
by changing only this file.
"""
import asyncio

from ddgs import DDGS


def _search_sync(query: str, max_results: int = 5) -> list[dict]:
    with DDGS() as ddgs:
        return list(ddgs.text(query, max_results=max_results))


async def web_search(query: str, max_results: int = 5) -> str:
    """Returns a compact text block of results, or '' on failure.
    Empty string = agent answers without live data (never crashes)."""
    try:
        results = await asyncio.to_thread(_search_sync, query, max_results)
        if not results:
            return ""
        lines = []
        for r in results:
            title = r.get("title", "")
            body = r.get("body", "")
            lines.append(f"- {title}: {body}")
        block = "\n".join(lines)
        print(f"🔎 [SEARCH] '{query}' -> {len(results)} results")
        return block
    except Exception as e:
        print(f"🔴 [SEARCH] {e}")
        return ""