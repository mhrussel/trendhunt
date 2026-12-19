from pathlib import Path

from trendhunt.extract import extract_listing, extract_product, parse_count, parse_price

F = Path(__file__).parent / "fixtures"


def read(name):
    return (F / name).read_text(encoding="utf-8")


def test_parse_price_formats():
    assert parse_price("৳ 1,250") == (1250.0, "BDT")
    assert parse_price("US $12.99") == (12.99, "USD")
    assert parse_price("¥35.00") == (35.0, "CNY")
    assert parse_price("1.234,56 €") == (1234.56, "EUR")
    assert parse_price("Tk. 499") == (499.0, "BDT")
    assert parse_price(None) == (None, "")


def test_parse_count():
    assert parse_count("1.2K sold") == 1200
    assert parse_count("3,450 reviews") == 3450
    assert parse_count("10k+") == 10000
    assert parse_count(87) == 87
    assert parse_count("no data") is None


def test_product_from_jsonld():
    p = extract_product(read("product_jsonld.html"), "https://shop.example/p/1")
    assert p.name == "Silicone Spatula Set 5 pcs"
    assert p.price == 1250.0 and p.currency == "BDT"
    assert p.brand == "KitchenPro" and p.availability == "InStock"
    assert p.rating == 4.6 and p.review_count == 318
    assert p.seller == "Home Store"


def test_product_from_meta_and_text():
    p = extract_product(read("product_meta.html"), "https://x.example/lamp")
    assert (p.name, p.price, p.currency) == ("LED Desk Lamp", 24.99, "USD")
    p2 = extract_product(read("product_text.html"), "https://x.example/holder")
    assert p2.price == 1499.0 and p2.currency == "BDT"
    assert p2.extra.get("price_guessed_from_text")


def test_daraz_listing():
    items = extract_listing(read("daraz_search.html"), "https://www.daraz.com.bd/catalog/?q=spatula",
                            parser="daraz_pagedata", source="daraz_bd")
    assert len(items) == 3
    first = items[0]
    assert first.price == 450.0 and first.currency == "BDT"
    assert first.sold == 1200 and first.review_count == 212 and first.rating == 4.5
    assert first.url == "https://www.daraz.com.bd/products/spatula-i101.html"
    assert first.extra["original_price"] == 799.0


def test_css_listing_old_and_new_ebay_layouts():
    css = {"item": "li.s-item, li.s-card", "title": ".s-item__title, .s-card__title",
           "price": ".s-item__price, .s-card__price", "link": "a.s-item__link, a.su-link, a",
           "sold": ".s-item__quantitySold"}
    items = extract_listing(read("ebay_search.html"), "https://www.ebay.com/sch/i.html?_nkw=spatula",
                            parser="css", css=css, source="ebay")
    assert [i.price for i in items] == [12.99, 8.5, 15.0]
    assert items[0].sold == 245
    assert items[2].url == "https://www.ebay.com/itm/113"


def test_min_order_quantity():
    from trendhunt.extract import find_min_order

    assert find_min_order("US $1.20-1.80 / piece  Min. order: 500 pieces") == 500
    assert find_min_order("MOQ: 1,000 pcs") == 1000
    assert find_min_order("¥3.50  2件起批") == 2
    assert find_min_order("free shipping") is None
    html = ('<script type="application/ld+json">{"@type":"Product","name":"Spatula","offers":'
            '{"@type":"Offer","price":"0.85","priceCurrency":"USD","eligibleQuantity":{"minValue":300}}}</script>')
    p = extract_product(html, "https://www.alibaba.com/product-detail/x.html")
    assert p.min_order == 300 and p.price == 0.85
