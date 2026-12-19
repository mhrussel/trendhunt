"""End-to-end test against a small local shop, using the plain HTTP backend."""

import asyncio
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from trendhunt.browser import BlockedAddress, Fetcher, RobotsBlocked
from trendhunt.config import Settings
from trendhunt.sources import Source, search_all
from trendhunt.tools import Toolbox

FIXTURES = Path(__file__).parent / "fixtures"


class ShopHandler(SimpleHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        routes = {
            "/robots.txt": ("text/plain", b"User-agent: *\nDisallow: /private/\n"),
            "/catalog/": ("text/html", (FIXTURES / "daraz_search.html").read_bytes()),
            "/sch": ("text/html", (FIXTURES / "ebay_search.html").read_bytes()),
            "/p/1": ("text/html", (FIXTURES / "product_jsonld.html").read_bytes()),
            "/private/secret": ("text/html", b"<html>secret</html>"),
            "/products/spatula-i1.html": ("text/html", (FIXTURES / "product_jsonld.html").read_bytes()),
            "/products/lamp-i2.html": ("text/html", (FIXTURES / "product_meta.html").read_bytes()),
        }
        path = self.path.split("?")[0]
        if path not in routes:
            self.send_error(404)
            return
        ctype, body = routes[path]
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def shop():
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(ShopHandler, directory=str(FIXTURES)))
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def settings(**kw):
    s = Settings()
    s.browser = "http"
    s.min_delay_seconds = 0.2
    s.home_currency = "BDT"
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_private_addresses_are_refused_by_default(shop, monkeypatch):
    monkeypatch.delenv("TRENDHUNT_ALLOW_PRIVATE", raising=False)

    async def go():
        async with Fetcher(settings()) as f:
            await f.fetch(shop + "/p/1")

    with pytest.raises(BlockedAddress):
        asyncio.run(go())


def test_end_to_end_search_robots_and_rate_limit(shop, monkeypatch):
    monkeypatch.setenv("TRENDHUNT_ALLOW_PRIVATE", "1")
    sources = {
        "localdaraz": Source(name="localdaraz", label="Local Daraz", search_url=shop + "/catalog/?q={q}",
                             currency="BDT", parser="daraz_pagedata"),
        "localebay": Source(name="localebay", label="Local eBay", search_url=shop + "/sch?_nkw={q}",
                            currency="USD", parser="css",
                            css={"item": "li.s-item, li.s-card", "title": ".s-item__title, .s-card__title",
                                 "price": ".s-item__price, .s-card__price", "link": "a"}),
        "blocked": Source(name="blocked", label="Blocked", search_url=shop + "/private/secret?q={q}"),
    }

    async def go():
        st = settings()
        async with Fetcher(st) as f:
            results = {r.source: r for r in await search_all(f, "silicone spatula", sources, list(sources))}
            with pytest.raises(RobotsBlocked):
                await f.fetch(shop + "/private/secret")
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            await f.fetch(shop + "/p/1")
            await f.fetch(shop + "/p/1")
            gap = loop.time() - t0
            tb = Toolbox(st, f)
            tb.sources = sources
            summary = await tb.t_search_marketplaces("spatula", ["localdaraz", "localebay"])
            page = await tb.run("read_product_page", {"url": shop + "/p/1"})
            return results, gap, summary, page

    results, gap, summary, page = asyncio.run(go())
    assert results["localdaraz"].status == "ok" and len(results["localdaraz"].products) == 3
    assert results["localebay"].status == "ok" and len(results["localebay"].products) == 3
    assert results["blocked"].status == "blocked_by_robots"
    assert gap >= 0.2  # the second request to the same site waited its turn
    ps = summary["price_summary"]
    assert ps["currency"] == "BDT" and ps["count"] == 6
    assert 0 <= summary["opportunity"]["score"] <= 100
    assert page["product"]["price"] == 1250.0


def test_landed_cost_tool():
    tb = Toolbox(settings(), None)
    out = asyncio.run(tb.run("estimate_landed_cost", {"unit_price": 10, "unit_currency": "CNY", "quantity": 50,
                                                      "duty_pct": 10}))
    assert out["quantity"] == 50 and out["currency"] == "BDT" and out["total_cost"] > 0
    bad = asyncio.run(tb.run("estimate_landed_cost", {"unit_price": 10, "unit_currency": "ZZZ", "quantity": 5}))
    assert "error" in bad


def test_web_search_source_reads_product_pages(shop, monkeypatch):
    import trendhunt.sources as sources_mod
    from trendhunt.discovery import Hit

    monkeypatch.setenv("TRENDHUNT_ALLOW_PRIVATE", "1")
    seen_queries = []

    async def fake_search(query, count=10):
        seen_queries.append(query)
        return [Hit(shop + "/products/spatula-i1.html?from=search&spm=1"),
                Hit(shop + "/products/spatula-i1.html"),  # duplicate after removing the query
                Hit(shop + "/products/lamp-i2.html"),
                Hit(shop + "/catalog/?q=spatula"),        # not a product page
                Hit("https://elsewhere.example/products/x")]  # other site

    monkeypatch.setattr(sources_mod, "web_search", fake_search)
    src = Source(name="localshop", label="Local", type="web_search", domain="127.0.0.1",
                 product_url_pattern="/products/", strip_query=True, currency="BDT")

    async def go():
        async with Fetcher(settings()) as f:
            return await sources_mod.search_source(f, src, "spatula")

    r = asyncio.run(go())
    assert seen_queries == ["spatula site:127.0.0.1"]
    assert r.status == "ok" and r.method == "web_search"
    assert [p.name for p in r.products] == ["Silicone Spatula Set 5 pcs", "LED Desk Lamp"]
    assert r.products[1].currency == "USD" and r.products[0].currency == "BDT"


def test_web_search_without_key_reports_needs_setup(monkeypatch):
    import trendhunt.sources as sources_mod

    for k in ("BRAVE_API_KEY", "GOOGLE_CSE_KEY", "GOOGLE_CSE_CX"):
        monkeypatch.delenv(k, raising=False)
    src = Source(name="daraz_bd", label="Daraz", type="web_search", domain="daraz.com.bd")

    async def go():
        async with Fetcher(settings()) as f:
            return await sources_mod.search_source(f, src, "spatula")

    r = asyncio.run(go())
    assert r.status == "needs_setup" and "BRAVE_API_KEY" in r.message


def test_retail_vs_wholesale_comparison(shop, monkeypatch):
    monkeypatch.setenv("TRENDHUNT_ALLOW_PRIVATE", "1")
    sources = {
        "retail_shop": Source(name="retail_shop", label="Retail", search_url=shop + "/catalog/?q={q}",
                              currency="BDT", parser="daraz_pagedata", group="retail"),
        "wholesale_shop": Source(name="wholesale_shop", label="Wholesale", search_url=shop + "/sch?_nkw={q}",
                                 currency="USD", parser="css", group="wholesale",
                                 css={"item": "li.s-item, li.s-card", "title": ".s-item__title, .s-card__title",
                                      "price": ".s-item__price, .s-card__price", "link": "a"}),
    }

    async def go():
        st = settings()
        st.fx_to_usd = {"USD": 1.0, "BDT": 0.01}
        async with Fetcher(st) as f:
            tb = Toolbox(st, f)
            tb.sources = sources
            both = await tb.t_search_marketplaces("spatula")
            only_wholesale = await tb.t_search_marketplaces("spatula", group="wholesale")
            return both, only_wholesale

    both, only_wholesale = asyncio.run(go())
    groups = both["price_by_group"]
    assert groups["retail"]["median"] == 450 and groups["wholesale"]["median"] == 1299
    assert groups["retail_vs_wholesale"]["gross_gap"] == -849
    assert [r["source"] for r in only_wholesale["results"]] == ["wholesale_shop"]
