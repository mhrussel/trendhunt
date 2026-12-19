"""The research tools the AI agent can call. Each returns plain JSON-ready data."""

from __future__ import annotations

from typing import Any

from .analysis import landed_cost, opportunity_score, price_summary
from .browser import BlockedAddress, Fetcher, RobotsBlocked
from .config import Settings
from .extract import extract_product
from .sources import load_sources, search_all
from .trends import google_trending

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "search_marketplaces",
        "description": (
            "Search online marketplaces for a product and return listings with price, units sold, "
            "reviews and rating, plus a price summary in the user's home currency and an opportunity "
            "score. Compare wholesale supplier prices (group 'wholesale') with retail selling prices (group 'retail') to judge the margin. For 1688, Chinese keywords work best. Use short product keywords, e.g. 'silicone kitchen spatula set'. Leave sources "
            "empty to use the default marketplaces. A source with status needs_setup has no search "
            "API key; blocked_by_robots means the site does not allow bots there."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Product search words"},
                "sources": {"type": "array", "items": {"type": "string"},
                            "description": "Optional source names from list_sources"},
                "group": {"type": "string", "enum": ["retail", "wholesale"],
                          "description": "Search only retail marketplaces (Daraz, eBay, AliExpress) or only wholesale sites (Alibaba, 1688, Made-in-China, DHgate). Leave out for both."},
                "limit": {"type": "integer", "description": "Listings per source, 1-30"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_product_page",
        "description": "Open one product page and read its name, price, currency, availability, rating and review count.",
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "Full https address of a product page"}},
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "google_trending",
        "description": "Today's trending Google searches in a country (two-letter code such as BD, IN, US). Good for spotting seasonal or viral demand.",
        "input_schema": {
            "type": "object",
            "properties": {"geo": {"type": "string", "description": "Two-letter country code"}},
            "required": ["geo"],
            "additionalProperties": False,
        },
    },
    {
        "name": "estimate_landed_cost",
        "description": (
            "Estimate the cost of importing a product into the user's country and a selling price for a "
            "target margin. Shipping and other costs are in the home currency. Duty is a percentage of "
            "product plus shipping value. Ask for or state your assumptions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "unit_price": {"type": "number"},
                "unit_currency": {"type": "string", "description": "e.g. CNY, USD"},
                "quantity": {"type": "integer"},
                "shipping_per_kg": {"type": "number"},
                "weight_kg_per_unit": {"type": "number"},
                "shipping_total": {"type": "number"},
                "duty_pct": {"type": "number"},
                "other_costs": {"type": "number"},
                "target_margin_pct": {"type": "number"},
                "platform_fee_pct": {"type": "number"},
            },
            "required": ["unit_price", "unit_currency", "quantity"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_sources",
        "description": "List the marketplaces TrendHunt can search and which are on by default.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


class Toolbox:
    def __init__(self, settings: Settings, fetcher: Fetcher):
        self.settings = settings
        self.fetcher = fetcher
        self.sources = load_sources(settings.sources_file)

    async def run(self, name: str, args: dict) -> dict:
        fn = getattr(self, f"t_{name}", None)
        if fn is None:
            return {"error": f"Unknown tool {name}"}
        try:
            return await fn(**args)
        except TypeError as e:
            return {"error": f"Bad arguments: {e}"}
        except (RobotsBlocked, BlockedAddress, ValueError) as e:
            return {"error": str(e)}

    async def t_list_sources(self) -> dict:
        return {"sources": [
            {"name": s.name, "label": s.label, "group": s.group, "country": s.country,
             "currency": s.currency, "enabled_by_default": s.enabled, "note": s.note}
            for s in self.sources.values()
        ]}

    async def t_search_marketplaces(self, query: str, sources: list[str] | None = None, limit: int = 15,
                                    group: str | None = None) -> dict:
        limit = max(1, min(int(limit or 15), 30))
        if group not in (None, "", "retail", "wholesale"):
            return {"error": "group must be retail or wholesale"}
        results = await search_all(self.fetcher, query, self.sources, sources or None, limit, group or None)
        groups = {s.name: s.group for s in self.sources.values()}
        products = [p for r in results for p in r.products]
        out = {
            "query": query,
            "results": [r.to_dict() for r in results],
            "price_summary": price_summary(products, self.settings.home_currency, self.settings.fx_to_usd),
            "opportunity": opportunity_score([p for p in products if groups.get(p.source) != "wholesale"] or products),
        }
        by_group = {}
        for g in ("retail", "wholesale"):
            items = [p for p in products if groups.get(p.source) == g]
            if items:
                by_group[g] = price_summary(items, self.settings.home_currency, self.settings.fx_to_usd)
        if len(by_group) == 2 and by_group["retail"].get("median") and by_group["wholesale"].get("median"):
            r, w = by_group["retail"]["median"], by_group["wholesale"]["median"]
            by_group["retail_vs_wholesale"] = {
                "median_retail": r, "median_wholesale": w, "gross_gap": round(r - w, 2),
                "note": "Before freight, duty and fees. Use estimate_landed_cost for the real margin.",
            }
        out["price_by_group"] = by_group
        return out

    async def t_read_product_page(self, url: str) -> dict:
        page = await self.fetcher.fetch(url)
        product = extract_product(page.html, page.final_url)
        return {"status": page.status, "product": product.to_dict()}

    async def t_google_trending(self, geo: str = "BD") -> dict:
        return await google_trending(self.fetcher, geo)

    async def t_estimate_landed_cost(self, unit_price: float, unit_currency: str, quantity: int, **kw) -> dict:
        lc = landed_cost(unit_price, unit_currency, int(quantity), self.settings.home_currency,
                         self.settings.fx_to_usd, **{k: float(v) for k, v in kw.items() if v is not None})
        out = lc.to_dict()
        out["note"] = "Estimate only. Check current freight quotes, customs duty for the HS code, and exchange rates."
        return out
