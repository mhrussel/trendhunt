"""Price comparison, import (landed) cost and a simple opportunity score."""

from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass

from .extract import Product


def convert(amount: float, from_cur: str, to_cur: str, fx_to_usd: dict) -> float | None:
    f, t = (from_cur or "").upper(), (to_cur or "").upper()
    if not f or not t:
        return None
    if f == t:
        return amount
    if f not in fx_to_usd or t not in fx_to_usd:
        return None
    return amount * fx_to_usd[f] / fx_to_usd[t]


def price_summary(products: list[Product], target_currency: str, fx_to_usd: dict) -> dict:
    """Min, median, average and max price of the products, converted to one currency."""
    converted = []
    for p in products:
        if p.price is None or p.price <= 0:
            continue
        v = convert(p.price, p.currency, target_currency, fx_to_usd)
        if v is not None:
            converted.append((v, p))
    if not converted:
        return {"currency": target_currency, "count": 0}
    values = sorted(v for v, _ in converted)
    # Drop extreme outliers (accessories, bundles) using the interquartile range.
    if len(values) >= 8:
        q1, q3 = values[len(values) // 4], values[(3 * len(values)) // 4]
        iqr = q3 - q1
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        kept = [v for v in values if lo <= v <= hi] or values
    else:
        kept = values
    cheapest = min(converted, key=lambda x: x[0])[1]
    by_source: dict[str, list[float]] = {}
    for v, p in converted:
        by_source.setdefault(p.source or "unknown", []).append(v)
    return {
        "currency": target_currency,
        "count": len(values),
        "min": round(min(kept), 2),
        "median": round(statistics.median(kept), 2),
        "average": round(statistics.fmean(kept), 2),
        "max": round(max(kept), 2),
        "outliers_dropped": len(values) - len(kept),
        "cheapest": {"name": cheapest.name, "price": cheapest.price, "currency": cheapest.currency,
                     "url": cheapest.url, "source": cheapest.source},
        "median_by_source": {k: round(statistics.median(v), 2) for k, v in by_source.items()},
        "note": "Converted with the rates in TRENDHUNT_FX_RATES (or rough defaults). Check rates before buying.",
    }


@dataclass
class LandedCost:
    currency: str
    unit_cost_source: float
    quantity: int
    product_cost: float
    shipping: float
    duty_and_taxes: float
    other_costs: float
    total_cost: float
    landed_cost_per_unit: float
    suggested_price_per_unit: float
    target_margin_pct: float
    break_even_price_per_unit: float

    def to_dict(self) -> dict:
        return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def landed_cost(unit_price: float, unit_currency: str, quantity: int, home_currency: str,
                fx_to_usd: dict, shipping_total: float = 0.0, shipping_per_kg: float = 0.0,
                weight_kg_per_unit: float = 0.0, duty_pct: float = 0.0, other_costs: float = 0.0,
                target_margin_pct: float = 30.0, platform_fee_pct: float = 0.0) -> LandedCost:
    """Estimate the cost of importing `quantity` units and a selling price for a target margin.

    shipping_total, shipping_per_kg and other_costs are in home_currency. Duty is charged on
    product + shipping (CIF value), as customs usually does. platform_fee_pct is the share of
    the selling price a marketplace or payment gateway keeps.
    """
    if quantity <= 0:
        raise ValueError("quantity must be at least 1")
    unit_home = convert(unit_price, unit_currency, home_currency, fx_to_usd)
    if unit_home is None:
        raise ValueError(f"No exchange rate for {unit_currency} or {home_currency}")
    product = unit_home * quantity
    shipping = shipping_total + shipping_per_kg * weight_kg_per_unit * quantity
    duty = (product + shipping) * duty_pct / 100.0
    total = product + shipping + duty + other_costs
    per_unit = total / quantity
    keep = 1 - (target_margin_pct + platform_fee_pct) / 100.0
    suggested = per_unit / keep if keep > 0 else math.inf
    break_even = per_unit / (1 - platform_fee_pct / 100.0) if platform_fee_pct < 100 else math.inf
    return LandedCost(home_currency, unit_home, quantity, product, shipping, duty, other_costs, total,
                      per_unit, suggested, target_margin_pct, break_even)


def opportunity_score(products: list[Product]) -> dict:
    """A rough 0-100 score: strong demand, few sellers and a wide price spread score higher.

    It is a starting point for your own judgment, not a forecast.
    """
    if not products:
        return {"score": 0, "reason": "No products found"}
    sold = sum(p.sold or 0 for p in products)
    reviews = sum(p.review_count or 0 for p in products)
    ratings = [p.rating for p in products if p.rating]
    demand_raw = sold + 3 * reviews
    demand = min(1.0, math.log10(demand_raw + 1) / 5)  # ~100k signals = full marks
    listings = len(products)
    competition = min(1.0, listings / 40)
    prices = sorted(p.price for p in products if p.price)
    spread = 0.0
    if len(prices) >= 3 and prices[0] > 0:
        spread = min(1.0, (prices[len(prices) * 3 // 4] / prices[len(prices) // 4] - 1) / 2)
    avg_rating = statistics.fmean(ratings) if ratings else None
    quality_gap = 0.5 if avg_rating is None else max(0.0, min(1.0, (4.6 - avg_rating) / 1.5))
    score = round(100 * (0.45 * demand + 0.2 * (1 - competition) + 0.2 * spread + 0.15 * quality_gap))
    return {
        "score": score,
        "demand_signals": {"units_sold_shown": sold, "reviews": reviews},
        "listings_seen": listings,
        "average_rating": round(avg_rating, 2) if avg_rating else None,
        "price_spread": round(spread, 2),
        "how_to_read": "Higher means more demand with room to compete on price or quality. Based only on the listings seen.",
    }
