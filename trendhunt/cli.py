"""Command line: trendhunt search | price | trends | cost | research | serve | sources."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from .config import get_settings


def _print(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


async def _with_toolbox(fn):
    from .browser import Fetcher
    from .tools import Toolbox

    settings = get_settings()
    async with Fetcher(settings) as fetcher:
        return await fn(Toolbox(settings, fetcher))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="trendhunt", description="Product research agent on the Obscura headless browser")
    ap.add_argument("--browser", choices=["obscura", "chromium", "http"], help="Override TRENDHUNT_BROWSER")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="Search marketplaces for a product")
    s.add_argument("query")
    s.add_argument("--sources", help="Comma-separated source names (default: the enabled ones)")
    s.add_argument("--limit", type=int, default=15)
    s.add_argument("--group", choices=["retail", "wholesale"], help="Only retail or only wholesale sites")

    p = sub.add_parser("price", help="Read the price on one product page")
    p.add_argument("url")

    t = sub.add_parser("trends", help="Today's trending Google searches in a country")
    t.add_argument("--geo", default="BD")

    c = sub.add_parser("cost", help="Estimate import (landed) cost and a selling price")
    c.add_argument("--price", type=float, required=True, help="Supplier price per unit")
    c.add_argument("--currency", default="CNY")
    c.add_argument("--qty", type=int, default=100)
    c.add_argument("--shipping-per-kg", type=float, default=0.0)
    c.add_argument("--weight-kg", type=float, default=0.0, help="Weight per unit")
    c.add_argument("--shipping-total", type=float, default=0.0)
    c.add_argument("--duty", type=float, default=0.0, help="Duty and taxes, percent")
    c.add_argument("--other", type=float, default=0.0)
    c.add_argument("--margin", type=float, default=30.0)
    c.add_argument("--fee", type=float, default=0.0, help="Marketplace or payment fee, percent")

    r = sub.add_parser("research", help="Let the AI agent research a product and write a report")
    r.add_argument("question")
    r.add_argument("--lang", choices=["bn", "en"], default="bn")

    sub.add_parser("sources", help="List marketplaces")

    v = sub.add_parser("serve", help="Run the web app and API")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=8080)

    args = ap.parse_args(argv)
    if args.browser:
        import os
        os.environ["TRENDHUNT_BROWSER"] = args.browser

    if args.cmd == "serve":
        import uvicorn
        uvicorn.run("trendhunt.web:app", host=args.host, port=args.port)
        return 0

    if args.cmd == "cost":
        from .analysis import landed_cost
        st = get_settings()
        _print(landed_cost(args.price, args.currency, args.qty, st.home_currency, st.fx_to_usd,
                           shipping_total=args.shipping_total, shipping_per_kg=args.shipping_per_kg,
                           weight_kg_per_unit=args.weight_kg, duty_pct=args.duty, other_costs=args.other,
                           target_margin_pct=args.margin, platform_fee_pct=args.fee).to_dict())
        return 0

    if args.cmd == "research":
        from .agent import ResearchAgent

        def show(step):
            print(f"  -> {step['tool']} {json.dumps(step['input'], ensure_ascii=False)}", file=sys.stderr)

        result = asyncio.run(ResearchAgent(get_settings(), on_step=show).run(args.question, args.lang))
        print(result.report)
        return 0

    sources = args.sources.split(",") if getattr(args, "sources", None) else None
    calls = {
        "search": lambda tb: tb.t_search_marketplaces(args.query, sources, args.limit, args.group),
        "price": lambda tb: tb.run("read_product_page", {"url": args.url}),
        "trends": lambda tb: tb.t_google_trending(args.geo),
        "sources": lambda tb: tb.t_list_sources(),
    }
    _print(asyncio.run(_with_toolbox(calls[args.cmd])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
