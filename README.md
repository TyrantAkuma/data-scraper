# datascrap

A production-ready, general-purpose command-line web data scraper and Python library for continuous and ad-hoc data extraction.

---

## Features

- **Dual Selector Engine**: Standard CSS3 selectors (via BeautifulSoup4 and SoupSieve) and XPath 1.0 (via lxml).
- **Attribute Extraction Directives**:
  - `::text` — Normalized inner text (collapsed whitespace and trimmed).
  - `::raw_text` — Raw, untouched text preserving newlines and spacing.
  - `::html` / `::inner_html` — Inner HTML markup of matched element.
  - `::outer_html` — Outer HTML markup including element tags.
  - `::attr(name)` — Specific attribute value (e.g. `::attr(href)`, `::attr(src)`, `::attr(data-id)`).
- **Automatic URL Resolution**: Relative links (`href`, `src`, or fields typed as `url`) are automatically resolved to fully-qualified absolute URLs against base URL or `<base href="...">`.
- **Repeating Container Parsing**: Extract multiple structured records per page using `--item` / `--item-selector` (e.g. `.product-card`, `table tbody tr`).
- **Flexible Ongoing Pagination**:
  - Link-following pagination via next-page selector (`--next-page "a.next::attr(href)"`).
  - URL template pagination with `{page}` iteration (`--page-template "https://example.com/items?page={page}"`).
  - Safety limits: `--max-pages` and `--max-items`.
  - Visited URL cycle detection preventing infinite crawl loops.
- **Structured Data Export**:
  - Formatted JSON array (`--format json`, `--indent 2`).
  - Streaming JSON Lines (`--format jsonl` / NDJSON) for memory-efficient pipelines.
  - RFC 4180 compliant CSV (`--format csv`) with dynamic header discovery and nested structure flattening.
  - Atomic file writes using temporary files and safe replacement.
  - Pure stdout streaming with all diagnostic logs isolated to stderr.
- **Polite & Resilient Networking**:
  - Configurable timeouts (`--timeout`).
  - Request throttling delay (`--delay`) with randomized jitter (`--delay-jitter`).
  - Automatic exponential backoff retries on HTTP 429, 500, 502, 503, 504 and transient drops (`--retries`).
  - Custom headers (`-H`) and realistic default browser User-Agent pool (`-A`).
  - SSL verification toggle (`--insecure`) and HTTP proxy support (`--proxy`).
- **Deterministic POSIX Exit Codes**:
  - `0`: Success
  - `1`: General / unhandled exception
  - `2`: CLI usage / configuration error (`ConfigError`)
  - `3`: Network / HTTP error (`NetworkError`)
  - `4`: Extraction / selector error (`ExtractionError`)
  - `130`: Interrupted by user (`SIGINT` / Ctrl+C) with graceful data flush.

---

## Installation

```bash
pip install -e .
```

---

## Quick Start (CLI)

### 1. Extract Fields from Single URL to Stdout

```bash
python -m datascrap "https://example.com" -s "title=h1" -s "description=p.lead"
```

### 2. Container Extraction with Link-Following Pagination to CSV

```bash
python -m datascrap "https://example.com/catalog" \
  --item ".product-card" \
  -s "title=h3.title a" \
  -s "price=p.price" \
  -s "link=h3.title a::attr(href)" \
  --next-page "a.next::attr(href)" \
  --max-pages 5 \
  -o products.csv \
  -f csv
```

### 3. Template Pagination with JSON Lines Streaming

```bash
python -m datascrap \
  --page-template "https://example.com/articles?page={page}" \
  --item "article.post" \
  -s "headline=h2" \
  -s "author=span.author" \
  --max-pages 10 \
  -o articles.jsonl \
  -f jsonl
```

### 4. Preview Extraction (Dry-Run Mode)

```bash
python -m datascrap "https://example.com/catalog" --item ".product-card" -s "title=h3" --dry-run
```

---

## Declarative Configuration File (YAML / JSON)

Instead of passing complex CLI strings, jobs can be defined in YAML or JSON files:

```yaml
version: "1.0"
name: "ecommerce_scraper"

request:
  headers:
    Accept-Language: "en-US,en;q=0.9"
  user_agent: "MyCustomScraper/1.0"
  timeout: 15.0
  delay: 1.0
  delay_jitter: 0.2
  retries: 3

targets:
  start_urls:
    - "https://example.com/catalog"

pagination:
  type: "link"
  selector: "a.next::attr(href)"
  max_pages: 5
  max_items: 100

extraction:
  item_selector: ".product-card"
  fields:
    title:
      selector: "h3.title a::text"
      type: "string"
      required: true
    price:
      selector: "p.price::text"
      type: "float"
      regex: "([0-9]+\\.[0-9]{2})"
      default: 0.0
    link:
      selector: "h3.title a::attr(href)"
      type: "url"
    in_stock:
      selector: "span.stock::text"
      type: "boolean"
      default: false

output:
  format: "csv"
  file: "products.csv"
  include_metadata: true
```

Run with:
```bash
python -m datascrap --config job.yaml
```

CLI flags can also override settings from the configuration file:
```bash
python -m datascrap --config job.yaml -o override_output.json -f json
```

---

## Python Programmatic API

```python
from datascrap import Scraper, scrape_url, ScraperJobConfig, FieldSpec

# 1. Quick scrape of a single URL
records = scrape_url(
    "https://example.com/catalog",
    item_selector=".product-card",
    fields={
        "title": "h3.title a",
        "price": {"selector": "p.price", "type": "float"},
        "link": {"selector": "h3.title a::attr(href)", "type": "url"},
    },
)
for item in records:
    print(item["title"], item["price"], item["link"])

# 2. Advanced configured pipeline
config = ScraperJobConfig(
    start_urls=["https://example.com/catalog"],
    item_selector=".product-card",
    fields={
        "title": FieldSpec(name="title", selector="h3.title a"),
        "price": FieldSpec(name="price", selector="p.price", type="float"),
    },
    pagination_type="link",
    pagination_selector="a.next::attr(href)",
    max_pages=3,
    output_path="results.json",
    output_format="json",
)
scraper = Scraper(config)
result = scraper.run()
print(f"Scraped {len(result.records)} records across {result.successful_urls} pages.")
```

---

## Running Automated Tests

```bash
# Run all 4 test tiers
python -m pytest -v

# Run individual test tiers
python -m pytest tests/test_tier1_features.py -v
python -m pytest tests/test_tier2_boundaries.py -v
python -m pytest tests/test_tier3_combinations.py -v
python -m pytest tests/test_tier4_e2e_cli.py -v
```
