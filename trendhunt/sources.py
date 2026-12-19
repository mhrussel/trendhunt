"""Marketplace search across the sources listed in sources.json."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from urllib.parse import quote, quote_plus, urlsplit, urlunsplit

from .browser import BlockedAddress, Fetcher, RobotsBlocked
from .discovery import SearchNotConfigured, ebay_configured, ebay_search, web_search
from .extract import Product, extract_listing, extract_product


@dataclass
class Source:
    name: str
    label: str
    type: str = "listing"  # listing | web_search | ebay_api
    search_url: str = ""
    domain: str = ""
    product_url_pattern: str = ""
    strip_query: bool = False
    currency: str = "USD"
    country: str = ""
    enabled: bool = True
    group: str = "retail"  # retail | wholesale
    parser: str = "auto"
    css: dict = field(default_factory=dict)
    max_pages: int = 6
    note: str = ""

    def build_url(self, query: str) -> str:
        q = query.strip()
        return (self.search_url
                .replace("{q_gbk}", quote(q.encode("gbk", errors="ignore")))
                .replace("{q_dash}", quote("-".join(q.split())))
                .replace("{q}", quote_plus(q)))

    def is_product_url(self, url: str) -> bool:
        host = (urlsplit(url).hostname or "").lower()
        if self.domain and not (host == self.domain or host.endswith("." + self.domain)):
            return False
        return not self.product_url_pattern or re.search(self.product_url_pattern, url) is not None

    def canonical(self, url: str) -> str:
        if not self.strip_query:
            return url
        parts = urlsplit(url)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def load_sources(path: str = "") -> dict[str, Source]:
    if path:
        raw = Path(path).read_text(encoding="utf-8")
    else:
        raw = resources.files("trendhunt").joinpath("sources.json").read_text(encoding="utf-8")
    data = json.loads(raw)
    out = {}
    for s in data.get("sources", []):
        known = {k: v for k, v in s.items() if k in Source.__dataclass_fields__}
        src = Source(**known)
        out[src.name] = src
    return out


@dataclass
class SearchResult:
    source: str
    url: str
    status: str  # ok | empty | blocked_by_robots | needs_setup | error | partial
    products: list[Product] = field(default_factory=list)
    message: str = ""
    method: str = ""

    def to_dict(self) -> dict:
        return {
            "source": self.source, "method": self.method, "url": self.url, "status": self.status,
            "message": self.message, "count": len(self.products),
            "products": [p.to_dict() for p in self.products],
        }


async def _search_listing(fetcher: Fetcher, src: Source, query: str, limit: int) -> SearchResult:
    url = src.build_url(query)
    try:
        page = await fetcher.fetch(url)
    except RobotsBlocked as e:
        return SearchResult(src.name, url, "blocked_by_robots", message=str(e), method="listing")
    except Exception as e:  # network errors, timeouts, browser errors
        return SearchResult(src.name, url, "error", message=f"{type(e).__name__}: {e}"[:300], method="listing")
    products = extract_listing(page.html, page.final_url, parser=src.parser, css=src.css,
                               source=src.name, limit=limit)
    msg = "" if products else f"No products found (HTTP {page.status}). The page layout may have changed or the site may need JavaScript."
    return SearchResult(src.name, url, "ok" if products else "empty", products, msg, "listing")


async def _search_web(fetcher: Fetcher, src: Source, query: str, limit: int) -> SearchResult:
    search_q = f"{query} site:{src.domain}"
    try:
        hits = await web_search(search_q, count=20)
    except SearchNotConfigured as e:
        return SearchResult(src.name, search_q, "needs_setup", message=str(e), method="web_search")
    except Exception as e:
        return SearchResult(src.name, search_q, "error", message=f"Search API: {type(e).__name__}: {e}"[:300],
                            method="web_search")
    urls: list[str] = []
    for h in hits:
        u = src.canonical(h.url)
        if src.is_product_url(u) and u not in urls:
            urls.append(u)
    urls = urls[: min(limit, src.max_pages)]
    if not urls:
        return SearchResult(src.name, search_q, "empty", message="The search API returned no product pages for this site.",
                            method="web_search")
    products, problems = [], []
    for u in urls:  # one at a time: the rate limiter spaces requests to the same site anyway
        try:
            page = await fetcher.fetch(u)
        except RobotsBlocked:
            problems.append(f"robots.txt does not allow {u}")
            continue
        except (BlockedAddress, Exception) as e:
            problems.append(f"{u}: {type(e).__name__}")
            continue
        p = extract_product(page.html, page.final_url)
        p.source = src.name
        p.currency = p.currency or src.currency
        if p.name or p.price is not None:
            products.append(p)
    if products:
        status = "ok" if not problems else "partial"
    elif problems and all(x.startswith("robots.txt") for x in problems):
        status = "blocked_by_robots"
    else:
        status = "empty"
    return SearchResult(src.name, search_q, status, products, "; ".join(problems)[:500], "web_search")


async def _search_ebay(fetcher: Fetcher, src: Source, query: str, limit: int) -> SearchResult:
    if not ebay_configured():
        return await _search_web(fetcher, src, query, limit)
    try:
        await fetcher.politeness.wait_turn("https://api.ebay.com/")
        products = await ebay_search(query, limit)
    except Exception as e:
        return SearchResult(src.name, "eBay Browse API", "error", message=f"{type(e).__name__}: {e}"[:300],
                            method="ebay_api")
    for p in products:
        p.source = src.name
    return SearchResult(src.name, "eBay Browse API", "ok" if products else "empty", products, method="ebay_api")


async def search_source(fetcher: Fetcher, src: Source, query: str, limit: int = 20) -> SearchResult:
    runner = {"web_search": _search_web, "ebay_api": _search_ebay}.get(src.type, _search_listing)
    result = await runner(fetcher, src, query, limit)
    for p in result.products:
        if not p.currency:
            p.currency = src.currency
    return result


def choose_sources(sources: dict[str, Source], names: list[str] | None = None,
                   group: str | None = None) -> list[Source]:
    """Named sources, or else the enabled ones, optionally only one group (retail or wholesale)."""
    if names:
        return [sources[n] for n in names if n in sources]
    return [s for s in sources.values() if s.enabled and (not group or s.group == group)]


async def search_all(fetcher: Fetcher, query: str, sources: dict[str, Source],
                     names: list[str] | None = None, limit: int = 20,
                     group: str | None = None) -> list[SearchResult]:
    chosen = choose_sources(sources, names, group)
    return list(await asyncio.gather(*(search_source(fetcher, s, query, limit) for s in chosen)))
