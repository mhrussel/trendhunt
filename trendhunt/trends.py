"""Market trend signals: Google Trends' public daily feed plus demand signals from marketplaces."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from xml.etree import ElementTree

from .browser import Fetcher, RobotsBlocked

GOOGLE_TRENDS_RSS = "https://trends.google.com/trending/rss?geo={geo}"
HT_NS = "{https://trends.google.com/trending/rss}"


@dataclass
class TrendItem:
    title: str
    traffic: str = ""
    published: str = ""
    news: str = ""
    link: str = ""


def parse_trends_rss(xml_text: str, limit: int = 25) -> list[TrendItem]:
    root = ElementTree.fromstring(xml_text)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        traffic = ""
        news = ""
        for child in item:
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "approx_traffic":
                traffic = (child.text or "").strip()
            elif tag == "news_item" and not news:
                news = (child.findtext(f"{HT_NS}news_item_title") or "").strip()
                if not news:
                    for sub in child:
                        if sub.tag.endswith("news_item_title"):
                            news = (sub.text or "").strip()
                            break
        out.append(TrendItem(title=title, traffic=traffic, published=(item.findtext("pubDate") or "").strip(),
                             news=news, link=(item.findtext("link") or "").strip()))
        if len(out) >= limit:
            break
    return out


async def google_trending(fetcher: Fetcher, geo: str = "BD", limit: int = 25) -> dict:
    """Today's trending searches in a country from Google Trends' public RSS feed."""
    url = GOOGLE_TRENDS_RSS.format(geo=geo.upper())
    try:
        page = await fetcher.fetch_text(url)
    except RobotsBlocked as e:
        return {"geo": geo, "status": "blocked_by_robots", "message": str(e), "items": []}
    except Exception as e:
        return {"geo": geo, "status": "error", "message": f"{type(e).__name__}: {e}"[:300], "items": []}
    if page.status != 200:
        return {"geo": geo, "status": "error", "message": f"HTTP {page.status}", "items": []}
    try:
        items = parse_trends_rss(page.html, limit)
    except ElementTree.ParseError as e:
        return {"geo": geo, "status": "error", "message": f"Could not read the feed: {e}", "items": []}
    return {"geo": geo, "status": "ok", "source": url, "items": [asdict(i) for i in items]}
