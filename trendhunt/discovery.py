"""Find product pages through official search and marketplace APIs.

Big marketplaces (Daraz, eBay, Amazon and others) do not allow bots on their own search
pages in robots.txt, while their product pages are usually allowed. So TrendHunt finds
product pages with a web search API that you have a key for, then reads each product page
(robots.txt still checked). For eBay it can use eBay's official Browse API instead.
"""

from __future__ import annotations

import base64
import os
import time
from dataclasses import dataclass

import httpx

from .extract import Product, parse_price


@dataclass
class Hit:
    url: str
    title: str = ""
    snippet: str = ""


class SearchNotConfigured(Exception):
    pass


def search_provider() -> str:
    if os.environ.get("BRAVE_API_KEY"):
        return "brave"
    if os.environ.get("GOOGLE_CSE_KEY") and os.environ.get("GOOGLE_CSE_CX"):
        return "google_cse"
    return ""


async def web_search(query: str, count: int = 10, timeout: float = 20.0) -> list[Hit]:
    """Search the web with Brave Search API or Google Programmable Search (whichever has a key)."""
    provider = search_provider()
    async with httpx.AsyncClient(timeout=timeout) as client:
        if provider == "brave":
            resp = await client.get(
                "https://api.search.brave.com/res/v1/web/search",
                params={"q": query, "count": min(count, 20)},
                headers={"X-Subscription-Token": os.environ["BRAVE_API_KEY"], "Accept": "application/json"},
            )
            resp.raise_for_status()
            results = (resp.json().get("web") or {}).get("results") or []
            return [Hit(r.get("url", ""), r.get("title", ""), r.get("description", "")) for r in results]
        if provider == "google_cse":
            resp = await client.get(
                "https://www.googleapis.com/customsearch/v1",
                params={"key": os.environ["GOOGLE_CSE_KEY"], "cx": os.environ["GOOGLE_CSE_CX"],
                        "q": query, "num": min(count, 10)},
            )
            resp.raise_for_status()
            return [Hit(i.get("link", ""), i.get("title", ""), i.get("snippet", ""))
                    for i in resp.json().get("items") or []]
    raise SearchNotConfigured(
        "No web search API key. Set BRAVE_API_KEY, or GOOGLE_CSE_KEY and GOOGLE_CSE_CX, to search marketplaces."
    )


# ---------------------------------------------------------------- eBay Browse API

_EBAY_TOKEN: dict = {}


def ebay_configured() -> bool:
    return bool(os.environ.get("EBAY_CLIENT_ID") and os.environ.get("EBAY_CLIENT_SECRET"))


async def _ebay_token(client: httpx.AsyncClient) -> str:
    if _EBAY_TOKEN.get("expires", 0) > time.time() + 60:
        return _EBAY_TOKEN["token"]
    creds = f"{os.environ['EBAY_CLIENT_ID']}:{os.environ['EBAY_CLIENT_SECRET']}".encode()
    resp = await client.post(
        "https://api.ebay.com/identity/v1/oauth2/token",
        headers={"Authorization": "Basic " + base64.b64encode(creds).decode(),
                 "Content-Type": "application/x-www-form-urlencoded"},
        data={"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"},
    )
    resp.raise_for_status()
    data = resp.json()
    _EBAY_TOKEN.update(token=data["access_token"], expires=time.time() + int(data.get("expires_in", 7200)))
    return _EBAY_TOKEN["token"]


async def ebay_search(query: str, limit: int = 20, marketplace: str = "EBAY_US") -> list[Product]:
    """Search eBay listings with the official Browse API (needs a free eBay developer key)."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        token = await _ebay_token(client)
        resp = await client.get(
            "https://api.ebay.com/buy/browse/v1/item_summary/search",
            params={"q": query, "limit": max(1, min(limit, 50))},
            headers={"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": marketplace},
        )
        resp.raise_for_status()
    out = []
    for it in resp.json().get("itemSummaries") or []:
        price = it.get("price") or {}
        amount, _ = parse_price(price.get("value"))
        seller = it.get("seller") or {}
        p = Product(name=it.get("title", ""), price=amount, currency=price.get("currency", "USD"),
                    url=it.get("itemWebUrl", ""), image=(it.get("image") or {}).get("imageUrl", ""),
                    seller=seller.get("username", ""))
        if it.get("condition"):
            p.extra["condition"] = it["condition"]
        if seller.get("feedbackPercentage"):
            p.extra["seller_feedback_pct"] = seller["feedbackPercentage"]
        out.append(p)
    return out
