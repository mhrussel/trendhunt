from pathlib import Path

import pytest

from trendhunt.analysis import convert, landed_cost, opportunity_score, price_summary
from trendhunt.config import DEFAULT_FX_TO_USD
from trendhunt.extract import Product
from trendhunt.trends import parse_trends_rss

FX = {"USD": 1.0, "BDT": 0.01, "CNY": 0.14}


def test_convert():
    assert convert(100, "BDT", "BDT", FX) == 100
    assert convert(1, "USD", "BDT", FX) == pytest.approx(100)
    assert convert(1, "XYZ", "BDT", FX) is None


def test_price_summary_converts_and_finds_cheapest():
    products = [Product(name="a", price=450, currency="BDT", source="daraz_bd"),
                Product(name="b", price=5, currency="USD", source="ebay"),
                Product(name="c", price=320, currency="BDT", source="daraz_bd")]
    s = price_summary(products, "BDT", FX)
    assert s["count"] == 3 and s["min"] == 320 and s["max"] == 500
    assert s["cheapest"]["name"] == "c"
    assert set(s["median_by_source"]) == {"daraz_bd", "ebay"}


def test_landed_cost_math():
    # 100 units at 10 CNY (=140 BDT each with FX above), 0.2 kg each at 700 BDT/kg, 25% duty.
    lc = landed_cost(10, "CNY", 100, "BDT", FX, shipping_per_kg=700, weight_kg_per_unit=0.2,
                     duty_pct=25, target_margin_pct=30)
    assert lc.product_cost == pytest.approx(14000)
    assert lc.shipping == pytest.approx(14000)
    assert lc.duty_and_taxes == pytest.approx(7000)
    assert lc.landed_cost_per_unit == pytest.approx(350)
    assert lc.suggested_price_per_unit == pytest.approx(500)
    with pytest.raises(ValueError):
        landed_cost(1, "CNY", 0, "BDT", FX)


def test_opportunity_score_range():
    hot = [Product(name=str(i), price=100 + i * 30, sold=2000, review_count=300, rating=4.0) for i in range(6)]
    cold = [Product(name=str(i), price=100, rating=4.9) for i in range(40)]
    assert 0 <= opportunity_score(cold)["score"] < opportunity_score(hot)["score"] <= 100
    assert opportunity_score([])["score"] == 0


def test_default_rates_cover_home_currency():
    assert "BDT" in DEFAULT_FX_TO_USD and "CNY" in DEFAULT_FX_TO_USD


def test_trends_rss():
    xml = (Path(__file__).parent / "fixtures" / "trends.xml").read_text(encoding="utf-8")
    items = parse_trends_rss(xml)
    assert [i.title for i in items] == ["bpl 2027", "winter jacket"]
    assert items[0].traffic == "50000+" and items[0].news == "BPL schedule announced"
