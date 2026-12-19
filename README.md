# TrendHunt

**An open-source AI agent for product research.** TrendHunt browses marketplaces, checks prices, reads demand signals, watches trending searches and estimates import costs, then writes a plain report you can act on. It is built for people who choose products to import for an online business, and for people about to start marketing a product.

It runs on the [Obscura](https://github.com/h4ckf0r0day/obscura) headless browser (Apache-2.0), driven over the Chrome DevTools Protocol, and installs on any cloud server with Docker.

> বাংলা নির্দেশনা নিচে আছে: [বাংলায় পড়ুন](#বাংলা-নির্দেশনা)

---

## What it does

| Feature | What you get |
|---|---|
| **AI research report** | Ask a question like "Is importing silicone spatula sets from China worth it for Daraz?" The agent searches, compares, estimates costs and replies in Bangla or English. |
| **Marketplace search** | Retail listings from Daraz, eBay, AliExpress and more, with price, units sold, reviews and rating. |
| **Wholesale sourcing** | Supplier prices and minimum order quantities from Alibaba, 1688, Made-in-China and DHgate (Global Sources and IndiaMART can be switched on), compared side by side with retail prices. |
| **Price check** | Paste any product link; TrendHunt reads the name, price, currency, stock and rating from the page. |
| **Price summary** | Lowest, typical (median) and highest price across marketplaces, converted to your home currency, outliers removed. |
| **Opportunity score** | A rough 0-100 score from demand, number of sellers, price spread and rating gaps. |
| **Trends** | Today's trending Google searches for any country, from Google Trends' public feed. |
| **Import (landed) cost** | Supplier price + freight + duty + other costs, cost per unit, break-even price and a suggested selling price for your target margin and platform fee. |
| **Web app + API** | A simple Bangla web page and a JSON API protected by a token. |
| **Command line** | `trendhunt search`, `price`, `trends`, `cost`, `research`. |

## How it treats websites

TrendHunt is polite by default, and you should keep it that way:

- **robots.txt is checked before every page.** If a site does not allow bots on a page, TrendHunt skips it and tells you.
- **One request every 3 seconds per site** (change with `TRENDHUNT_MIN_DELAY`).
- **It identifies itself** with its own user agent and never signs in to any account.
- **No private addresses:** it refuses links that point inside your own network, such as a cloud server's metadata service.

Big marketplaces (Daraz, eBay, Amazon and others) do not allow bots on their own **search** pages, while their **product** pages are usually allowed. So TrendHunt finds product pages in an allowed way:

1. A web search API you have a key for ([Brave Search API](https://brave.com/search/api/) or Google Programmable Search), searching `your words site:daraz.com.bd`, or
2. eBay's official [Browse API](https://developer.ebay.com/api-docs/buy/browse/overview.html) (free developer account), or
3. When the AI agent runs on Claude, Anthropic's built-in web search.

Then it opens each product page (robots.txt checked again) and reads its structured data.

## How it works

```
 you ──> web app / API / CLI ──> AI agent (Claude or Ollama)
                                    │ calls tools
                                    ▼
          search_marketplaces · read_product_page · google_trending · estimate_landed_cost
                                    │
                    robots.txt + rate limit + private-address check
                                    │
                     Obscura headless browser (CDP)  ── or Chromium / plain HTTP
```

- `trendhunt/browser.py` connects to Obscura with Playwright's `connect_over_cdp` (or launches Chromium, or uses plain HTTP).
- `trendhunt/extract.py` reads schema.org JSON-LD, microdata and Open Graph price tags, so it works on most shops without site-specific code.
- `trendhunt/sources.json` lists the marketplaces. Add your own without writing code.
- `trendhunt/agent.py` is the AI agent loop.

---

## Install on a cloud server (recommended)

Any Ubuntu 22.04 or 24.04 server with 1 vCPU and 2 GB RAM is enough (DigitalOcean, Hetzner, AWS Lightsail, Vultr and so on).

**1. Install Docker**

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && newgrp docker
```

**2. Get TrendHunt**

```bash
git clone https://github.com/<your-github-username>/trendhunt.git
cd trendhunt
cp .env.example .env
```

**3. Fill in `.env`**

```bash
# Tokens for the browser and for the web app:
sed -i "s/^OBSCURA_CDP_TOKEN=.*/OBSCURA_CDP_TOKEN=$(openssl rand -hex 32)/" .env
sed -i "s/^TRENDHUNT_API_TOKEN=.*/TRENDHUNT_API_TOKEN=$(openssl rand -hex 24)/" .env
nano .env   # add ANTHROPIC_API_KEY, and BRAVE_API_KEY or the eBay keys
```

You need either an Anthropic API key (sign in at [console.anthropic.com](https://console.anthropic.com) and create a key) or your own Ollama server for the AI reports. Search, price check, trends and cost work without any AI key.

**4. Start it**

```bash
docker compose up -d --build
docker compose logs -f trendhunt     # Ctrl+C to stop watching
curl http://127.0.0.1:8080/healthz
```

The app listens on the server itself only (port 8080). The Obscura browser has no public port at all.

**5. Open it from the internet with HTTPS (Caddy)**

Point a domain or subdomain (for example `research.yourdomain.com`) at the server's IP, then:

```bash
sudo apt install -y caddy
echo 'research.yourdomain.com {
  reverse_proxy 127.0.0.1:8080
}' | sudo tee /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Open `https://research.yourdomain.com` and paste your `TRENDHUNT_API_TOKEN` into the token box at the top.

**Update later**

```bash
git pull && docker compose up -d --build
```

## Run on your own computer

```bash
pip install .                       # Python 3.10+
# Start Obscura (download from https://github.com/h4ckf0r0day/obscura/releases):
./obscura serve --port 9222
# In another terminal:
export ANTHROPIC_API_KEY=...        # or TRENDHUNT_LLM=ollama
export BRAVE_API_KEY=...            # optional, to search marketplaces
trendhunt serve                     # http://127.0.0.1:8080
```

No Obscura? Use `--browser http` (no JavaScript) or install Playwright's Chromium (`playwright install chromium`) and use `--browser chromium`.

## Command line

```bash
trendhunt search "silicone spatula set"
trendhunt search "wireless earbuds" --sources daraz_bd,aliexpress
trendhunt search "硅胶铲" --group wholesale        # wholesale only; Chinese words work best on 1688
trendhunt price "https://www.daraz.com.bd/products/..."
trendhunt trends --geo BD
trendhunt cost --price 12 --currency CNY --qty 100 --shipping-per-kg 700 --weight-kg 0.2 --duty 25 --margin 30 --fee 5
trendhunt research "চীন থেকে সিলিকন স্প্যাচুলা সেট এনে দারাজে বিক্রি করলে লাভ হবে?" --lang bn
trendhunt sources
```

## API

All endpoints except `/` and `/healthz` need `Authorization: Bearer <TRENDHUNT_API_TOKEN>` when the token is set.

| Method | Path | Body / query |
|---|---|---|
| POST | `/api/search` | `{"query": "...", "group": "wholesale", "sources": ["1688"], "limit": 15}` (group is `retail`, `wholesale` or left out) |
| POST | `/api/price` | `{"url": "https://..."}` |
| GET | `/api/trends?geo=BD` | |
| POST | `/api/cost` | `{"unit_price": 12, "unit_currency": "CNY", "quantity": 100, "shipping_per_kg": 700, "weight_kg_per_unit": 0.2, "duty_pct": 25, "target_margin_pct": 30, "platform_fee_pct": 5}` |
| POST | `/api/research` | `{"question": "...", "language": "bn"}` returns a `job_id` |
| GET | `/api/jobs/{job_id}` | status, tool steps and the final report |
| GET | `/api/sources` | |

## Configuration

Set these in `.env` (see `.env.example`).

| Variable | Default | Meaning |
|---|---|---|
| `TRENDHUNT_LLM` | `claude` | `claude` or `ollama` |
| `ANTHROPIC_API_KEY` | | Key for Claude |
| `TRENDHUNT_CLAUDE_MODEL` | `claude-opus-5-5` | Claude model |
| `TRENDHUNT_CLAUDE_EFFORT` | `medium` | `low`, `medium`, `high`: more effort means deeper research and higher cost |
| `TRENDHUNT_CLAUDE_WEB_SEARCH` | `true` | Let the agent use Anthropic's web search (billed per search) |
| `OLLAMA_URL`, `TRENDHUNT_OLLAMA_MODEL` | `http://127.0.0.1:11434`, `qwen3:8b` | Self-hosted model; pick one that supports tool calling |
| `BRAVE_API_KEY` or `GOOGLE_CSE_KEY` + `GOOGLE_CSE_CX` | | Web search API to find product pages |
| `EBAY_CLIENT_ID`, `EBAY_CLIENT_SECRET` | | eBay Browse API |
| `TRENDHUNT_BROWSER` | `obscura` | `obscura`, `chromium` or `http` |
| `OBSCURA_CDP_URL`, `OBSCURA_CDP_TOKEN` | `ws://127.0.0.1:9222` | Where Obscura listens, and its token |
| `TRENDHUNT_API_TOKEN` | | Protects the web app and API. Always set it on a server. |
| `TRENDHUNT_HOME_CURRENCY` | `BDT` | Currency for summaries and cost estimates |
| `TRENDHUNT_FX_RATES` | rough built-in rates | Your exchange rates to USD as JSON, e.g. `{"BDT":0.0082,"CNY":0.14}` |
| `TRENDHUNT_RESPECT_ROBOTS` | `true` | Keep this on |
| `TRENDHUNT_MIN_DELAY` | `3` | Seconds between requests to one site |
| `TRENDHUNT_SOURCES_FILE` | built-in | Path to your own sources.json |

## Wholesale and retail

Every source in `sources.json` has a `group`: `retail` (Daraz, eBay, AliExpress, Amazon) or `wholesale` (Alibaba, 1688, Made-in-China, DHgate, Global Sources, IndiaMART). Search one group with `--group` or `"group"`, or both at once: the result then shows the typical wholesale price next to the typical retail price, so you can see the gap before freight and duty. The AI agent does this comparison on its own and then estimates the landed cost.

Notes on wholesale sites:
- 1688 prices are in CNY and its search works best with Chinese words; the AI agent can translate your product name.
- Minimum order quantity (MOQ) is read when the page shows it.
- Some wholesale pages need a sign-in or block bots. TrendHunt never signs in for you and skips pages it is not allowed to read.

## Add a marketplace

Copy `trendhunt/sources.json`, add an entry and point `TRENDHUNT_SOURCES_FILE` at your copy.

```json
{
  "name": "my_shop",
  "label": "My favourite shop",
  "currency": "BDT",
  "enabled": true,
  "type": "web_search",
  "domain": "example.com.bd",
  "product_url_pattern": "/product/"
}
```

Use `"type": "listing"` with a `search_url` (with `{q}` for the search words) for sites whose robots.txt allows their search or category pages, and choose `"parser": "auto"` (schema.org data) or `"parser": "css"` with selectors (see the eBay example in the git history or the tests).

## Limits to know

- Numbers come only from the listings TrendHunt could read. Sold counts and reviews are what marketplaces show, not true sales.
- Exchange rates, freight and duty are your inputs or rough defaults. Check them before you buy.
- Some sites build prices with JavaScript; Obscura handles most of them, plain HTTP does not.
- Obscura's rendering engine is young; if a site renders badly, try `TRENDHUNT_BROWSER=chromium`.
- Respect each site's terms of service as well as its robots.txt.

## Development

```bash
pip install ".[dev]"
pytest -q
```

## License

Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Obscura is a separate project under Apache-2.0 and is pulled as a Docker image, not bundled.

---

## বাংলা নির্দেশনা

**TrendHunt** একটা ওপেন-সোর্স এআই এজেন্ট, যেটা প্রোডাক্ট রিসার্চ করে: মার্কেটপ্লেসে দাম দেখে, কতটা বিক্রি হচ্ছে বোঝে, ট্রেন্ডিং সার্চ দেখায় আর ইম্পোর্ট খরচ হিসাব করে দেয়। যারা পরের অনলাইন বিজনেসের জন্য প্রোডাক্ট ইম্পোর্ট করবেন, বা মার্কেটিং শুরু করবেন, তাদের জন্য বানানো।

### কী কী করতে পারে

- **এআই রিসার্চ রিপোর্ট:** প্রশ্ন করুন, যেমন "চীন থেকে স্প্যাচুলা সেট এনে দারাজে বিক্রি করলে লাভ হবে?" এজেন্ট নিজে খুঁজে, তুলনা করে বাংলায় রিপোর্ট দেবে।
- **মার্কেটপ্লেস সার্চ:** দারাজ, eBay, AliExpress থেকে দাম, বিক্রি, রিভিউ আর রেটিং।
- **হোলসেল সোর্সিং:** Alibaba, 1688, Made-in-China আর DHgate থেকে সাপ্লায়ারের দাম আর সর্বনিম্ন অর্ডার (MOQ), রিটেইল দামের পাশাপাশি তুলনা করে। শুধু হোলসেল খুঁজতে `--group wholesale` দিন।
- **দাম যাচাই:** যেকোনো প্রোডাক্টের লিংক দিলে দাম আর তথ্য বের করে।
- **ট্রেন্ড:** যেকোনো দেশের আজকের ট্রেন্ডিং গুগল সার্চ।
- **ইম্পোর্ট খরচ:** সাপ্লায়ারের দাম, শিপিং, ডিউটি মিলিয়ে প্রতি পিসের খরচ, ব্রেক-ইভেন দাম আর প্রস্তাবিত বিক্রয়মূল্য।

### সাইটের নিয়ম মেনে চলে

প্রতিটা পেজ খোলার আগে robots.txt দেখে, একই সাইটে প্রতি ৩ সেকেন্ডে একটার বেশি রিকোয়েস্ট পাঠায় না, আর কোনো অ্যাকাউন্টে লগইন করে না। দারাজ আর eBay তাদের সার্চ পেজে বট ঢুকতে দেয় না, তাই TrendHunt সার্চ API (Brave বা Google) দিয়ে প্রোডাক্ট পেজ খুঁজে নেয়, তারপর সেই পেজগুলো পড়ে।

### ক্লাউড সার্ভারে ইনস্টল (সংক্ষেপে)

১. একটা Ubuntu সার্ভার নিন (১ vCPU, ২ GB RAM যথেষ্ট)।

২. Docker ইনস্টল করুন:
```bash
curl -fsSL https://get.docker.com | sudo sh
```

৩. কোড নামান আর সেটিংস ফাইল বানান:
```bash
git clone https://github.com/<your-github-username>/trendhunt.git
cd trendhunt
cp .env.example .env
sed -i "s/^OBSCURA_CDP_TOKEN=.*/OBSCURA_CDP_TOKEN=$(openssl rand -hex 32)/" .env
sed -i "s/^TRENDHUNT_API_TOKEN=.*/TRENDHUNT_API_TOKEN=$(openssl rand -hex 24)/" .env
nano .env
```
`.env` ফাইলে `ANTHROPIC_API_KEY` (এআই রিপোর্টের জন্য) আর `BRAVE_API_KEY` (মার্কেটপ্লেস খোঁজার জন্য) বসান।

৪. চালু করুন:
```bash
docker compose up -d --build
```

৫. ডোমেইন দিয়ে HTTPS-এ খুলতে উপরের "Open it from the internet with HTTPS (Caddy)" ধাপটা অনুসরণ করুন। তারপর ব্রাউজারে সাইট খুলে উপরের বক্সে আপনার `TRENDHUNT_API_TOKEN` দিন।

### খেয়াল রাখবেন

- বিক্রির সংখ্যা আর রিভিউ মার্কেটপ্লেস যা দেখায় সেটাই, আসল বিক্রি নয়।
- এক্সচেঞ্জ রেট, শিপিং আর ডিউটি আনুমানিক। কেনার আগে যাচাই করে নিন।
- `.env` ফাইল কখনো গিটহাবে আপলোড করবেন না, এতে আপনার কী থাকে।
