"""Turn product pages and search result pages into structured product data.

The generic extractor reads the structured data most shops publish for search engines
(JSON-LD schema.org Product/Offer, microdata and Open Graph price tags), so it works on
many sites without site-specific code. Search result pages use the parser named in
sources.json.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable
from urllib.parse import urljoin

from bs4 import BeautifulSoup

CURRENCY_SYMBOLS = {
    "৳": "BDT", "Tk": "BDT", "TK": "BDT", "BDT": "BDT",
    "$": "USD", "US $": "USD", "US$": "USD", "USD": "USD",
    "¥": "CNY", "￥": "CNY", "CN¥": "CNY", "RMB": "CNY", "CNY": "CNY",
    "€": "EUR", "£": "GBP", "₹": "INR", "Rs": "INR", "C$": "CAD", "A$": "AUD",
}


@dataclass
class Product:
    name: str = ""
    price: float | None = None
    price_max: float | None = None
    currency: str = ""
    url: str = ""
    image: str = ""
    brand: str = ""
    sku: str = ""
    availability: str = ""
    rating: float | None = None
    review_count: int | None = None
    sold: int | None = None
    min_order: int | None = None  # minimum order quantity (wholesale sites)
    seller: str = ""
    source: str = ""
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, "", {}, [])}


# ---------------------------------------------------------------- number parsing

_NUM_RE = re.compile(r"\d[\d,.\s]*")


def parse_price(text: Any) -> tuple[float | None, str]:
    """Parse '৳ 1,250', 'US $12.99', '¥35.00' or 12.5 into (amount, currency code)."""
    if text is None:
        return None, ""
    if isinstance(text, (int, float)):
        return float(text), ""
    s = str(text).strip()
    currency = ""
    for sym in sorted(CURRENCY_SYMBOLS, key=len, reverse=True):
        if sym in s:
            currency = CURRENCY_SYMBOLS[sym]
            break
    m = _NUM_RE.search(s)
    if not m:
        return None, currency
    num = m.group(0).strip().replace(" ", "")
    # "1.234,56" (European) vs "1,234.56"
    if "," in num and "." in num:
        if num.rfind(",") > num.rfind("."):
            num = num.replace(".", "").replace(",", ".")
        else:
            num = num.replace(",", "")
    elif "," in num:
        head, _, tail = num.rpartition(",")
        num = num.replace(",", "") if len(tail) == 3 else head.replace(",", "") + "." + tail
    try:
        return float(num.rstrip(".")), currency
    except ValueError:
        return None, currency


def parse_count(text: Any) -> int | None:
    """Parse '1.2K sold', '3,450 reviews', '10k+' or 87 into an integer."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return int(text)
    s = str(text).lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([km万千]?)", s)
    if not m:
        return None
    n = float(m.group(1))
    mult = {"k": 1_000, "m": 1_000_000, "万": 10_000, "千": 1_000}.get(m.group(2), 1)
    return int(n * mult)


def _float(v: Any) -> float | None:
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- JSON-LD

def _jsonld_nodes(soup: BeautifulSoup) -> Iterable[dict]:
    for tag in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        raw = tag.string or tag.get_text() or ""
        try:
            data = json.loads(raw.strip())
        except ValueError:
            continue
        yield from _walk(data)


def _walk(data: Any) -> Iterable[dict]:
    if isinstance(data, list):
        for item in data:
            yield from _walk(item)
    elif isinstance(data, dict):
        yield data
        for key in ("@graph", "itemListElement", "item", "mainEntity"):
            if key in data:
                yield from _walk(data[key])


def _types(node: dict) -> set[str]:
    t = node.get("@type", "")
    return {x.lower() for x in (t if isinstance(t, list) else [t]) if isinstance(x, str)}


def _first(v: Any) -> Any:
    return v[0] if isinstance(v, list) and v else v


def _product_from_jsonld(node: dict, base_url: str) -> Product:
    p = Product(name=str(node.get("name", "")).strip())
    p.url = urljoin(base_url, str(node.get("url") or base_url))
    img = _first(node.get("image"))
    p.image = img.get("url", "") if isinstance(img, dict) else str(img or "")
    brand = node.get("brand")
    p.brand = brand.get("name", "") if isinstance(brand, dict) else str(brand or "")
    p.sku = str(node.get("sku") or node.get("mpn") or "")
    offers = node.get("offers")
    offer_list = offers if isinstance(offers, list) else [offers] if offers else []
    prices = []
    for off in offer_list:
        if not isinstance(off, dict):
            continue
        for key in ("price", "lowPrice"):
            if off.get(key) not in (None, ""):
                prices.append(_float(off[key]))
        if off.get("highPrice") not in (None, ""):
            p.price_max = _float(off["highPrice"])
        spec = off.get("priceSpecification")
        if isinstance(spec, dict) and spec.get("price") not in (None, ""):
            prices.append(_float(spec["price"]))
            p.currency = p.currency or str(spec.get("priceCurrency") or "")
        p.currency = p.currency or str(off.get("priceCurrency") or "")
        p.availability = p.availability or str(off.get("availability") or "").rsplit("/", 1)[-1]
        qty = off.get("eligibleQuantity")
        if isinstance(qty, dict) and qty.get("minValue") not in (None, ""):
            p.min_order = parse_count(qty["minValue"])
        seller = off.get("seller")
        if isinstance(seller, dict):
            p.seller = p.seller or str(seller.get("name") or "")
    prices = [x for x in prices if x is not None]
    if prices:
        p.price = min(prices)
        if len(prices) > 1 and max(prices) != p.price:
            p.price_max = max(prices)
    rating = node.get("aggregateRating")
    if isinstance(rating, dict):
        p.rating = _float(rating.get("ratingValue"))
        p.review_count = parse_count(rating.get("reviewCount") or rating.get("ratingCount"))
    return p


# ---------------------------------------------------------------- single product page

_MOQ_RE = re.compile(
    r"(?:min(?:imum)?\.?\s*order(?:\s*quantity)?|MOQ)\s*[:：]?\s*(\d[\d,]*)"
    r"|(\d[\d,]*)\s*(?:件|个|套|只|双)?\s*起批", re.I)


def find_min_order(text: str) -> int | None:
    """Find a minimum order quantity such as 'Min. order: 100 pieces' or '2件起批'."""
    m = _MOQ_RE.search(text)
    if not m:
        return None
    return parse_count(m.group(1) or m.group(2))


def extract_product(html: str, url: str) -> Product:
    """Best-effort product data from one product page."""
    soup = BeautifulSoup(html, "lxml")
    p = None
    for node in _jsonld_nodes(soup):
        if "product" in _types(node) or "productgroup" in _types(node):
            cand = _product_from_jsonld(node, url)
            if cand.name or cand.price is not None:
                cand.url = url
                p = _fill_from_meta(cand, soup)
                break
    if p is None:
        p = Product(url=url)
        _fill_from_microdata(p, soup)
        _fill_from_meta(p, soup)
        if p.price is None:
            _fill_from_text(p, soup)
    if p.min_order is None:
        p.min_order = find_min_order(soup.get_text(" ", strip=True))
    return p


def _meta(soup: BeautifulSoup, *names: str) -> str:
    for n in names:
        tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
        if tag and tag.get("content"):
            return tag["content"].strip()
    return ""


def _fill_from_meta(p: Product, soup: BeautifulSoup) -> Product:
    p.name = p.name or _meta(soup, "og:title", "twitter:title") or (soup.title.get_text(strip=True) if soup.title else "")
    p.image = p.image or _meta(soup, "og:image")
    if p.price is None:
        amount = _meta(soup, "product:price:amount", "og:price:amount")
        if amount:
            p.price = _float(amount)
            p.currency = p.currency or _meta(soup, "product:price:currency", "og:price:currency")
    return p


def _fill_from_microdata(p: Product, soup: BeautifulSoup) -> None:
    def prop(name: str) -> str:
        tag = soup.find(attrs={"itemprop": name})
        if not tag:
            return ""
        return (tag.get("content") or tag.get_text(" ", strip=True) or "").strip()

    p.name = p.name or prop("name")
    price = prop("price") or prop("lowPrice")
    if price:
        amount, cur = parse_price(price)
        p.price = amount
        p.currency = prop("priceCurrency") or cur
    p.brand = p.brand or prop("brand")
    if prop("ratingValue"):
        p.rating = _float(prop("ratingValue"))
        p.review_count = parse_count(prop("reviewCount") or prop("ratingCount"))


_PRICE_TEXT_RE = re.compile(r"(৳|Tk\.?|BDT|US\s?\$|\$|¥|￥|€|£|₹)\s?\d[\d,]*(?:\.\d{1,2})?")


def _fill_from_text(p: Product, soup: BeautifulSoup) -> None:
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    m = _PRICE_TEXT_RE.search(soup.get_text(" ", strip=True))
    if m:
        p.price, p.currency = parse_price(m.group(0))
        p.extra["price_guessed_from_text"] = True


# ---------------------------------------------------------------- search result pages

def extract_listing(html: str, url: str, parser: str = "auto", css: dict | None = None,
                    source: str = "", limit: int = 40) -> list[Product]:
    """Products from a search/category page, using the given parser."""
    soup = BeautifulSoup(html, "lxml")
    items: list[Product] = []
    if parser in ("daraz_pagedata", "auto"):
        items = _parse_daraz(html, url)
    if not items and parser in ("css", "auto") and css:
        items = _parse_css(soup, url, css)
    if not items:
        items = _parse_jsonld_list(soup, url)
    for it in items:
        it.source = source
    return [it for it in items if it.name][:limit]


def _parse_jsonld_list(soup: BeautifulSoup, url: str) -> list[Product]:
    out, seen = [], set()
    for node in _jsonld_nodes(soup):
        if "product" in _types(node):
            p = _product_from_jsonld(node, url)
            key = (p.name, p.url)
            if p.name and key not in seen:
                seen.add(key)
                out.append(p)
    return out


def _parse_css(soup: BeautifulSoup, url: str, css: dict) -> list[Product]:
    out = []
    for card in soup.select(css.get("item", "")):
        def text(sel: str) -> str:
            if not sel:
                return ""
            el = card.select_one(sel)
            return el.get_text(" ", strip=True) if el else ""

        def attr(sel: str, name: str) -> str:
            if not sel:
                return ""
            el = card.select_one(sel)
            return (el.get(name) or "") if el else ""

        p = Product(name=text(css.get("title", "")))
        p.price, p.currency = parse_price(text(css.get("price", "")))
        link = attr(css.get("link", "a"), "href")
        p.url = urljoin(url, link) if link else ""
        p.image = attr(css.get("image", ""), "src") or attr(css.get("image", ""), "data-src")
        if css.get("rating"):
            p.rating = parse_price(text(css["rating"]))[0]
        if css.get("reviews"):
            p.review_count = parse_count(text(css["reviews"]))
        if css.get("sold"):
            p.sold = parse_count(text(css["sold"]))
        out.append(p)
    return out


_DARAZ_RE = re.compile(r"window\.pageData\s*=\s*(\{.*?\})\s*;?\s*</script>", re.S)


def _parse_daraz(html: str, url: str) -> list[Product]:
    """Daraz search pages embed results as JSON in window.pageData."""
    m = _DARAZ_RE.search(html)
    data = None
    if m:
        try:
            data = json.loads(m.group(1))
        except ValueError:
            data = None
    if data is None:
        try:
            data = json.loads(html)  # the same data served as JSON (?ajax=true)
        except ValueError:
            return []
    items = (data.get("mods") or {}).get("listItems") or []
    out = []
    for it in items:
        price, cur = parse_price(it.get("priceShow") or it.get("price"))
        p = Product(
            name=str(it.get("name", "")).strip(),
            price=price if price is not None else _float(it.get("price")),
            currency=cur or "BDT",
            url=urljoin(url, str(it.get("itemUrl") or it.get("productUrl") or "")),
            image=str(it.get("image", "")),
            brand=str(it.get("brandName", "")),
            rating=_float(it.get("ratingScore")),
            review_count=parse_count(it.get("review")),
            sold=parse_count(it.get("itemSoldCntShow")),
            seller=str(it.get("sellerName", "")),
        )
        orig = _float(it.get("originalPrice"))
        if orig:
            p.extra["original_price"] = orig
        out.append(p)
    return out
