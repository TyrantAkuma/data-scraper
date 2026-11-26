"""Tier 1: Comprehensive Feature Coverage Tests (>=5 tests per core feature area)."""

import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict
import pytest

from datascrap.cli import build_parser, main
from datascrap.config import build_job_config, load_config_file, load_urls_from_file, parse_field_spec
from datascrap.engine import Scraper, scrape_url
from datascrap.exceptions import ConfigError, DataScrapException, ExtractionError, NetworkError
from datascrap.exporter import Exporter
from datascrap.extractor import Extractor
from datascrap.fetcher import Fetcher
from datascrap.models import FieldSpec, ScraperJobConfig


# =========================================================================
# Feature Area 1: CLI Arguments & Help (>=5 tests)
# =========================================================================

def test_cli_help_flag_returns_zero(capsys: pytest.CaptureFixture) -> None:
    """T1.1.1: Invoking CLI with --help prints usage manual and returns code 0."""
    code = main(["--help"])
    assert code == 0
    captured = capsys.readouterr()
    assert "usage: datascrap" in captured.out
    assert "--config" in captured.out
    assert "--select" in captured.out
    assert "--output" in captured.out


def test_cli_version_flag_returns_zero(capsys: pytest.CaptureFixture) -> None:
    """T1.1.2: Invoking CLI with --version displays version string and returns code 0."""
    try:
        code = main(["--version"])
        assert code == 0
    except SystemExit as e:
        assert e.code == 0
    captured = capsys.readouterr()
    assert "datascrap v1.0.0" in captured.out or "datascrap v1.0.0" in captured.err


def test_cli_empty_args_returns_code_2(capsys: pytest.CaptureFixture) -> None:
    """T1.1.3: Invoking CLI with no arguments exits with code 2."""
    code = main([])
    assert code == 2
    captured = capsys.readouterr()
    assert "ConfigError" in captured.err


def test_cli_custom_format_validation() -> None:
    """T1.1.4: Passing invalid output format returns exit code 2."""
    code = main(["https://example.com", "--format", "invalid_format"])
    assert code == 2


def test_cli_inline_selector_parsing() -> None:
    """T1.1.5: Inline selectors -s are parsed correctly into JobConfig fields."""
    parser = build_parser()
    args = parser.parse_args(["https://example.com", "-s", "title=h1.name", "-s", "link=a::attr(href)"])
    assert len(args.selectors) == 2
    cfg = build_job_config(cli_overrides={
        "urls": ["https://example.com"],
        "selectors": args.selectors,
    })
    assert "title" in cfg.fields
    assert cfg.fields["title"].selector == "h1.name"
    assert "link" in cfg.fields
    assert cfg.fields["link"].selector == "a::attr(href)"


# =========================================================================
# Feature Area 2: Target Ingestion (URLs, config files, batch files) (>=5 tests)
# =========================================================================

def test_target_ingestion_single_url() -> None:
    """T1.2.1: Direct URL positional argument ingested and normalized."""
    cfg = build_job_config(cli_overrides={"urls": ["example.com"]})
    assert cfg.start_urls == ["http://example.com"]


def test_target_ingestion_multiple_urls() -> None:
    """T1.2.2: Multiple URLs specified via positional arguments."""
    cfg = build_job_config(cli_overrides={"urls": ["https://a.com", "https://b.com", "https://c.com"]})
    assert len(cfg.start_urls) == 3


def test_target_ingestion_yaml_config(fixtures_path: Path) -> None:
    """T1.2.3: Ingestion of complete YAML configuration file."""
    yaml_file = fixtures_path / "sample_config.yaml"
    raw = load_config_file(str(yaml_file))
    cfg = build_job_config(raw_config=raw)
    assert len(cfg.start_urls) == 1
    assert "title" in cfg.fields
    assert cfg.output_format == "json"


def test_target_ingestion_json_config(fixtures_path: Path) -> None:
    """T1.2.4: Ingestion of JSON configuration file."""
    json_file = fixtures_path / "sample_config.json"
    raw = load_config_file(str(json_file))
    cfg = build_job_config(raw_config=raw)
    assert len(cfg.start_urls) == 1
    assert "ticker" in cfg.fields
    assert cfg.output_format == "csv"


def test_target_ingestion_urls_file(tmp_path: Path) -> None:
    """T1.2.5: Ingestion of batch URLs file with comments and blanks stripped."""
    urls_file = tmp_path / "urls.txt"
    urls_file.write_text("https://site1.com\n# Comment line\n\nhttps://site2.com\n   https://site3.com   \n")
    urls = load_urls_from_file(str(urls_file))
    assert urls == ["https://site1.com", "https://site2.com", "https://site3.com"]


# =========================================================================
# Feature Area 3: CSS & XPath Selector Extraction (>=5 tests)
# =========================================================================

def test_css_selector_text_extraction(fixtures_path: Path) -> None:
    """T1.3.1: CSS selector text extraction."""
    html = (fixtures_path / "blog_post.html").read_text(encoding="utf-8")
    extractor = Extractor(
        fields={"title": FieldSpec(name="title", selector="h1.entry-title")}
    )
    results = extractor.extract(html, base_url="https://example.com/blog")
    assert len(results) == 1
    assert results[0]["title"] == "Building Scalable Web Scrapers in Python"


def test_css_selector_descendant_and_class(fixtures_path: Path) -> None:
    """T1.3.2: CSS selector with hierarchy and classes."""
    html = (fixtures_path / "blog_post.html").read_text(encoding="utf-8")
    extractor = Extractor(
        fields={"author": FieldSpec(name="author", selector="span.author a")}
    )
    results = extractor.extract(html)
    assert results[0]["author"] == "John Doe"


def test_xpath_selector_extraction(fixtures_path: Path) -> None:
    """T1.3.3: Native XPath 1.0 extraction using lxml."""
    html = (fixtures_path / "blog_post.html").read_text(encoding="utf-8")
    extractor = Extractor(
        fields={"time": FieldSpec(name="time", selector="//time[@class='published-date']/text()", selector_type="xpath")}
    )
    results = extractor.extract(html)
    assert results[0]["time"] == "March 15, 2026"


def test_xpath_attribute_extraction(fixtures_path: Path) -> None:
    """T1.3.4: XPath attribute extraction via /@attr."""
    html = (fixtures_path / "blog_post.html").read_text(encoding="utf-8")
    extractor = Extractor(
        fields={"iso_date": FieldSpec(name="iso_date", selector="//time[@class='published-date']/@datetime", selector_type="xpath")}
    )
    results = extractor.extract(html)
    assert results[0]["iso_date"] == "2026-03-15T08:00:00Z"


def test_hybrid_css_and_xpath_in_same_job(fixtures_path: Path) -> None:
    """T1.3.5: Hybrid job with both CSS and XPath selectors."""
    html = (fixtures_path / "blog_post.html").read_text(encoding="utf-8")
    extractor = Extractor(
        fields={
            "css_title": FieldSpec(name="css_title", selector="h1.entry-title"),
            "xpath_author": FieldSpec(name="xpath_author", selector="//span[@class='author']//a/text()", selector_type="xpath"),
        }
    )
    results = extractor.extract(html)
    assert results[0]["css_title"] == "Building Scalable Web Scrapers in Python"
    assert results[0]["xpath_author"] == "John Doe"


# =========================================================================
# Feature Area 4: Directives (::text, ::raw_text, ::html, ::attr) & Regex (>=5 tests)
# =========================================================================

def test_directive_text_normalized() -> None:
    """T1.4.1: Directive ::text collapses whitespace and trims."""
    html = "<div>   Hello   \n\n   World   </div>"
    extractor = Extractor(fields={"msg": FieldSpec(name="msg", selector="div::text")})
    res = extractor.extract(html)
    assert res[0]["msg"] == "Hello World"


def test_directive_raw_text() -> None:
    """T1.4.2: Directive ::raw_text preserves unstripped whitespace."""
    html = "<div>   Hello   \n   World   </div>"
    extractor = Extractor(fields={"msg": FieldSpec(name="msg", selector="div::raw_text", strip=False)})
    res = extractor.extract(html)
    assert "   Hello   \n   World   " in res[0]["msg"]


def test_directive_html() -> None:
    """T1.4.3: Directive ::html extracts inner markup."""
    html = "<div class='content'><strong>Bold</strong> and <em>Italic</em></div>"
    extractor = Extractor(fields={"markup": FieldSpec(name="markup", selector="div.content::html")})
    res = extractor.extract(html)
    assert res[0]["markup"] == "<strong>Bold</strong> and <em>Italic</em>"


def test_directive_attr() -> None:
    """T1.4.4: Directive ::attr(name) extracts attribute value."""
    html = '<a href="/catalog/item-42" data-sku="SKU-42">Click</a>'
    extractor = Extractor(fields={
        "link": FieldSpec(name="link", selector="a::attr(href)", type="string"),
        "sku": FieldSpec(name="sku", selector="a::attr(data-sku)"),
    })
    res = extractor.extract(html, base_url="https://example.com")
    assert res[0]["sku"] == "SKU-42"
    assert "/catalog/item-42" in res[0]["link"]


def test_regex_filter_group_capture() -> None:
    """T1.4.5: Regex filter isolates captured pattern."""
    html = '<span class="price">Price: $149.95 USD</span>'
    extractor = Extractor(fields={
        "price": FieldSpec(name="price", selector="span.price", regex=r"\$([0-9]+\.[0-9]{2})", type="float")
    })
    res = extractor.extract(html)
    assert res[0]["price"] == 149.95


# =========================================================================
# Feature Area 5: Data Type Coercion & Default Values (>=5 tests)
# =========================================================================

def test_type_coercion_int() -> None:
    """T1.5.1: Type casting to int cleans commas and currency."""
    html = '<span>1,250 items</span>'
    extractor = Extractor(fields={"count": FieldSpec(name="count", selector="span", type="int")})
    res = extractor.extract(html)
    assert res[0]["count"] == 1250


def test_type_coercion_float() -> None:
    """T1.5.2: Type casting to float cleans currency symbols."""
    html = '<span>$ 3,499.50</span>'
    extractor = Extractor(fields={"amount": FieldSpec(name="amount", selector="span", type="float")})
    res = extractor.extract(html)
    assert res[0]["amount"] == 3499.50


def test_type_coercion_boolean() -> None:
    """T1.5.3: Type casting to boolean identifies truthy/falsy values."""
    html = '<div><span class="a">In Stock</span><span class="b">Out of Stock</span></div>'
    extractor = Extractor(fields={
        "in_stock": FieldSpec(name="in_stock", selector="span.a", type="boolean"),
        "out_stock": FieldSpec(name="out_stock", selector="span.b", type="boolean"),
    })
    res = extractor.extract(html)
    assert res[0]["in_stock"] is True
    assert res[0]["out_stock"] is False


def test_type_coercion_url_absolute_resolution() -> None:
    """T1.5.4: Type 'url' automatically resolves relative link to absolute."""
    html = '<a href="sub/page.html">Link</a>'
    extractor = Extractor(fields={"link": FieldSpec(name="link", selector="a::attr(href)", type="url")})
    res = extractor.extract(html, base_url="https://example.com/base/")
    assert res[0]["link"] == "https://example.com/base/sub/page.html"


def test_default_fallback_on_missing_selector() -> None:
    """T1.5.5: Non-matching selector yields configured default value."""
    html = '<div><p>Some text</p></div>'
    extractor = Extractor(fields={
        "rating": FieldSpec(name="rating", selector="span.rating", default="N/A", type="string"),
        "count": FieldSpec(name="count", selector="span.count", default=0, type="int"),
    })
    res = extractor.extract(html)
    assert res[0]["rating"] == "N/A"
    assert res[0]["count"] == 0


# =========================================================================
# Feature Area 6: Repeating Container Item Parsing (>=5 tests)
# =========================================================================

def test_container_item_parsing_count(fixtures_path: Path) -> None:
    """T1.6.1: Container selector extracts multiple records (10 products in catalog)."""
    html = (fixtures_path / "ecommerce_catalog.html").read_text(encoding="utf-8")
    extractor = Extractor(
        item_selector=".product-card",
        fields={"title": FieldSpec(name="title", selector="h3.product-title a")},
    )
    records = extractor.extract(html, base_url="https://example.com/catalog")
    assert len(records) == 10
    assert records[0]["title"] == "Quantum Wireless Earbuds"
    assert records[9]["title"] == "Wireless Charging Pad 15W"


def test_container_item_scoped_fields(fixtures_path: Path) -> None:
    """T1.6.2: Field selectors evaluate scoped to each container."""
    html = (fixtures_path / "ecommerce_catalog.html").read_text(encoding="utf-8")
    extractor = Extractor(
        item_selector=".product-card",
        fields={
            "title": FieldSpec(name="title", selector="h3.product-title a"),
            "price": FieldSpec(name="price", selector="p.price", type="float"),
            "rating": FieldSpec(name="rating", selector="span.rating", type="float"),
        },
    )
    records = extractor.extract(html)
    assert records[0]["price"] == 79.99
    assert records[0]["rating"] == 4.8
    assert records[1]["price"] == 129.50


def test_container_item_xpath_container(fixtures_path: Path) -> None:
    """T1.6.3: XPath container selector parses records cleanly."""
    html = (fixtures_path / "ecommerce_catalog.html").read_text(encoding="utf-8")
    extractor = Extractor(
        item_selector="//article[contains(@class, 'product-card')]",
        fields={"sku": FieldSpec(name="sku", selector="@data-sku", selector_type="xpath")},
    )
    records = extractor.extract(html)
    assert len(records) == 10
    assert records[0]["sku"] == "GH-001"


def test_container_item_with_missing_optional_field() -> None:
    """T1.6.4: Container item missing optional field receives default."""
    html = """
    <div class="item"><h3>Item 1</h3><span class="sale">Sale!</span></div>
    <div class="item"><h3>Item 2</h3></div>
    """
    extractor = Extractor(
        item_selector=".item",
        fields={
            "title": FieldSpec(name="title", selector="h3"),
            "sale": FieldSpec(name="sale", selector="span.sale", default="Regular"),
        },
    )
    records = extractor.extract(html)
    assert len(records) == 2
    assert records[0]["sale"] == "Sale!"
    assert records[1]["sale"] == "Regular"


def test_container_item_multiple_values_inside_container() -> None:
    """T1.6.5: List field (multiple=True) inside container returns list."""
    html = """
    <div class="item">
      <h3>Item</h3>
      <span class="tag">electronics</span>
      <span class="tag">sale</span>
    </div>
    """
    extractor = Extractor(
        item_selector=".item",
        fields={"tags": FieldSpec(name="tags", selector="span.tag", multiple=True)},
    )
    records = extractor.extract(html)
    assert records[0]["tags"] == ["electronics", "sale"]


# =========================================================================
# Feature Area 7: Pagination (Link-Following & Template Iteration) (>=5 tests)
# =========================================================================

def test_pagination_link_following(mock_server: str) -> None:
    """T1.7.1: Link-following pagination traverses next page links."""
    start_url = f"{mock_server}/ecommerce_catalog.html"
    config = ScraperJobConfig(
        start_urls=[start_url],
        item_selector=".product-card",
        fields={"title": FieldSpec(name="title", selector="h3.product-title a")},
        pagination_type="link",
        pagination_selector="a.next::attr(href)",
        max_pages=3,
        include_metadata=False,
    )
    scraper = Scraper(config)
    res = scraper.run()
    # Page 1: 10 items, Page 2: 2 items, Page 3: 1 item -> 13 items total
    assert len(res.records) == 13
    assert scraper.config.max_pages == 3


def test_pagination_max_pages_ceiling(mock_server: str) -> None:
    """T1.7.2: --max-pages 1 restricts crawling to single page."""
    start_url = f"{mock_server}/ecommerce_catalog.html"
    config = ScraperJobConfig(
        start_urls=[start_url],
        item_selector=".product-card",
        fields={"title": FieldSpec(name="title", selector="h3.product-title a")},
        pagination_type="link",
        pagination_selector="a.next::attr(href)",
        max_pages=1,
    )
    scraper = Scraper(config)
    res = scraper.run()
    assert len(res.records) == 10


def test_pagination_max_items_limit(mock_server: str) -> None:
    """T1.7.3: --max-items halts pagination when record count reaches ceiling."""
    start_url = f"{mock_server}/ecommerce_catalog.html"
    config = ScraperJobConfig(
        start_urls=[start_url],
        item_selector=".product-card",
        fields={"title": FieldSpec(name="title", selector="h3.product-title a")},
        pagination_type="link",
        pagination_selector="a.next::attr(href)",
        max_pages=5,
        max_items=11,
    )
    scraper = Scraper(config)
    res = scraper.run()
    assert len(res.records) == 11


def test_pagination_template_iteration(mock_server: str) -> None:
    """T1.7.4: Template URL pagination {page} iterates through numbered pages."""
    template_url = f"{mock_server}/template/page/{{page}}"
    config = ScraperJobConfig(
        page_template=template_url,
        pagination_type="template",
        item_selector=".item",
        fields={"item": FieldSpec(name="item", selector="h3")},
        max_pages=3,
    )
    scraper = Scraper(config)
    res = scraper.run()
    assert len(res.records) == 3
    assert res.records[0]["item"] == "Item Page 1"
    assert res.records[2]["item"] == "Item Page 3"


def test_pagination_cycle_detection(mock_server: str) -> None:
    """T1.7.5: Visited URL tracking detects and halts pagination cycle."""
    start_url = f"{mock_server}/cycle-1"
    config = ScraperJobConfig(
        start_urls=[start_url],
        pagination_type="link",
        pagination_selector="a.next::attr(href)",
        max_pages=10,
    )
    scraper = Scraper(config)
    res = scraper.run()
    # Cycle 1 -> Cycle 2 -> Cycle 1 (detected, halts)
    assert len(scraper.visited_urls) == 2


# =========================================================================
# Feature Area 8: Output Serialization (JSON, JSONL, CSV) (>=5 tests)
# =========================================================================

def test_export_json_format_string() -> None:
    """T1.8.1: JSON export creates valid formatted JSON string."""
    records = [{"id": 1, "name": "Alpha"}, {"id": 2, "name": "Beta"}]
    out = Exporter.export(records, format="json")
    parsed = json.loads(out)
    assert len(parsed) == 2
    assert parsed[0]["name"] == "Alpha"


def test_export_jsonl_streaming_string() -> None:
    """T1.8.2: JSONL export outputs one JSON object per newline."""
    records = [{"id": 1, "name": "Alpha"}, {"id": 2, "name": "Beta"}]
    out = Exporter.export(records, format="jsonl")
    lines = [line for line in out.strip().split("\n") if line]
    assert len(lines) == 2
    assert json.loads(lines[0]) == {"id": 1, "name": "Alpha"}
    assert json.loads(lines[1]) == {"id": 2, "name": "Beta"}


def test_export_csv_with_quotes_and_commas() -> None:
    """T1.8.3: CSV export escapes commas and quotes per RFC 4180."""
    records = [{"title": 'Hello, "World"', "category": "Tech"}]
    out = Exporter.export(records, format="csv")
    assert '"Hello, ""World"""' in out


def test_export_csv_flattens_nested_structures() -> None:
    """T1.8.4: CSV export serializes nested dicts/lists to JSON strings."""
    import csv
    import io
    records = [{"id": 1, "tags": ["a", "b"], "meta": {"key": "val"}}]
    out = Exporter.export(records, format="csv")
    reader = csv.DictReader(io.StringIO(out))
    row = next(reader)
    assert json.loads(row["tags"]) == ["a", "b"]
    assert json.loads(row["meta"]) == {"key": "val"}


def test_export_atomic_file_write(tmp_path: Path) -> None:
    """T1.8.5: Atomic file write creates output file safely."""
    target_file = tmp_path / "nested" / "results.json"
    records = [{"msg": "Atomic write success"}]
    Exporter.export(records, format="json", output_path=str(target_file))
    assert target_file.exists()
    assert "Atomic write success" in target_file.read_text(encoding="utf-8")


# =========================================================================
# Feature Area 9: Network Robustness (Timeouts, retries, backoff, headers) (>=5 tests)
# =========================================================================

def test_network_custom_headers_forwarded(mock_server: str) -> None:
    """T1.9.1: Fetcher forwards custom HTTP headers to target server."""
    config = ScraperJobConfig(
        headers={"X-Test-Header": "DataScrap123"},
        user_agent="CustomTestAgent/2.0",
    )
    fetcher = Fetcher(config)
    resp = fetcher.fetch(f"{mock_server}/echo-headers")
    headers_received = resp.json()
    assert headers_received.get("X-Test-Header") == "DataScrap123"
    assert headers_received.get("User-Agent") == "CustomTestAgent/2.0"


def test_network_timeout_enforcement(mock_server: str) -> None:
    """T1.9.2: Request exceeding timeout raises NetworkError."""
    config = ScraperJobConfig(timeout=0.3, retries=0)
    fetcher = Fetcher(config)
    with pytest.raises(NetworkError) as exc_info:
        fetcher.fetch(f"{mock_server}/slow?delay=1.0")
    assert "timed out" in exc_info.value.message.lower()


def test_network_retry_503_recovery(mock_server: str) -> None:
    """T1.9.3: Transient 503 error is automatically retried and recovers."""
    config = ScraperJobConfig(retries=2)
    fetcher = Fetcher(config)
    resp = fetcher.fetch(f"{mock_server}/flaky-503")
    assert resp.status_code == 200
    assert "Recovered from 503" in resp.text


def test_network_retry_429_backoff_recovery(mock_server: str) -> None:
    """T1.9.4: HTTP 429 rate limit is retried with backoff and recovers."""
    config = ScraperJobConfig(retries=2)
    fetcher = Fetcher(config)
    resp = fetcher.fetch(f"{mock_server}/flaky-429")
    assert resp.status_code == 200
    assert "Recovered from 429" in resp.text


def test_network_rate_limit_delay(mock_server: str) -> None:
    """T1.9.5: Polite delay between requests is enforced."""
    import time
    config = ScraperJobConfig(delay=0.2, retries=0)
    fetcher = Fetcher(config)
    t0 = time.time()
    fetcher.fetch(f"{mock_server}/status/200")
    fetcher.fetch(f"{mock_server}/status/200")
    elapsed = time.time() - t0
    assert elapsed >= 0.2


# =========================================================================
# Feature Area 10: Error Handling & POSIX Exit Codes (>=5 tests)
# =========================================================================

def test_exit_code_0_on_success(mock_server: str) -> None:
    """T1.10.1: Successful CLI execution returns code 0."""
    code = main([f"{mock_server}/ecommerce_catalog.html", "-s", "title=h1", "--dry-run"])
    assert code == 0


def test_exit_code_2_on_config_error() -> None:
    """T1.10.2: Invalid configuration / CLI flags return exit code 2."""
    code = main(["--config", "non_existent_job_file.yaml"])
    assert code == 2


def test_exit_code_3_on_http_404(mock_server: str) -> None:
    """T1.10.3: HTTP 404 Not Found returns exit code 3."""
    code = main([f"{mock_server}/status/404"])
    assert code == 3


def test_exit_code_3_on_http_500(mock_server: str) -> None:
    """T1.10.4: HTTP 500 Server Error returns exit code 3."""
    code = main([f"{mock_server}/status/500", "-r", "0"])
    assert code == 3


def test_exit_code_4_on_invalid_css_selector(mock_server: str) -> None:
    """T1.10.5: Malformed CSS selector syntax returns exit code 4."""
    code = main([f"{mock_server}/ecommerce_catalog.html", "-s", "bad=div[[broken"])
    assert code == 4


def test_sigint_handler_type_hints_resolve() -> None:
    """T1.10.6: typing.get_type_hints on sigint_handler resolves without NameError."""
    import typing
    import datascrap.cli

    hints = typing.get_type_hints(datascrap.cli.sigint_handler)
    assert hints.get("signum") is int
    assert hints.get("frame") is typing.Any
    assert hints.get("return") is type(None)
