import html
import re
import httpx
from ddgs import DDGS


def search_web(query: str, max_results: int = 5) -> str:
    """Search the internet for up-to-date information."""
    try:
        results = DDGS().text(query, max_results=max_results)
        if not results:
            return "No results found."
        lines = []
        for i, r in enumerate(results, 1):
            title = r.get("title", "")
            href = r.get("href", "")
            body = r.get("body", "")
            lines.append(f"{i}. {title}\n   URL: {href}\n   {body}")
        return "\n\n".join(lines)[:3000]
    except Exception as e:
        return f"Error: {e}"


def fetch_url(url: str) -> str:
    """Fetch and read text content from a webpage URL."""
    try:
        resp = httpx.get(
            url,
            timeout=10,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        resp.raise_for_status()
        text = re.sub(
            r"<(head|script|style|noscript).*?</\1>",
            " ",
            resp.text,
            flags=re.S | re.I,
        )
        text = re.sub(r"<[^>]+>", " ", text)
        text = html.unescape(text)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:3000] or "(empty page)"
    except Exception as e:
        return f"Error: {e}"
