"""Tier 2: Boundary, Stress, and Corner Case Tests (>=30 tests across 6 categories)."""

import csv
import io
import json
from pathlib import Path
import pytest

from datascrap.cli import main
from datascrap.config import build_job_config, load_config_file
from datascrap.engine import Scraper
from datascrap.exceptions import ConfigError, ExportError, ExtractionError, NetworkError
from datascrap.exporter import Exporter
from datascrap.extractor import Extractor
from datascrap.fetcher import Fetcher
from datascrap.models import FieldSpec, ScraperJobConfig


# =========================================================================
# Category 1: Empty and Zero-Length Inputs (>=5 tests)
# =========================================================================

def test_empty_html_input_returns_empty_list() -> None:
    """T2.1.1: 0-byte HTML string returns empty list without error."""
    extractor = Extractor(fields={"title": FieldSpec(name="title", selector="h1")})
    records = extractor.extract("")
    assert records == []


def test_whitespace_only_html_body() -> None:
    """T2.1.2: Whitespace-only HTML string returns empty list."""
    extractor = Extractor(
        item_selector=".item",
        fields={"title": FieldSpec(name="title", selector="h1")},
    )
    records = extractor.extract("   \n\t   ")
    assert records == []


def test_selector_matches_zero_elements() -> None:
    """T2.1.3: Selector matching nothing returns default value or None."""
    html = "<div><p>Hello</p></div>"
    extractor = Extractor(fields={
        "missing": FieldSpec(name="missing", selector=".non-existent", default="EMPTY")
    })
    records = extractor.extract(html)
    assert records[0]["missing"] == "EMPTY"


def test_empty_config_file_raises_config_error(tmp_path: Path) -> None:
    """T2.1.4: 0-byte configuration file raises ConfigError."""
    empty_file = tmp_path / "empty.yaml"
    empty_file.write_text("")
    with pytest.raises(ConfigError) as exc_info:
        load_config_file(str(empty_file))
    assert "is empty" in exc_info.value.message


def test_export_empty_record_list_to_csv() -> None:
    """T2.1.5: Exporting empty record list to CSV produces empty or newline string without crash."""
    out = Exporter.export([], format="csv")
    assert out.strip() == ""


# =========================================================================
# Category 2: Extreme Structural Complexity & Size (>=5 tests)
# =========================================================================

def test_deeply_nested_html_traversal() -> None:
    """T2.2.1: DOM tree nested >60 levels is traversed without recursion limit error."""
    levels = 70
    html = "<div>" * levels + "<span id='treasure'>Gold</span>" + "</div>" * levels
    extractor = Extractor(fields={"item": FieldSpec(name="item", selector="#treasure::text")})
    records = extractor.extract(html)
    assert records[0]["item"] == "Gold"


def test_large_html_document_performance() -> None:
    """T2.2.2: Extracting 1,000 synthetic rows executes efficiently."""
    rows = "".join(f"<tr class='data-row'><td>Item {i}</td><td>${i * 1.5:.2f}</td></tr>" for i in range(1000))
    html = f"<table><tbody>{rows}</tbody></table>"
    extractor = Extractor(
        item_selector=".data-row",
        fields={
            "name": FieldSpec(name="name", selector="td:first-child"),
            "price": FieldSpec(name="price", selector="td:nth-child(2)", type="float"),
        },
        include_metadata=False,
    )
    records = extractor.extract(html)
    assert len(records) == 1000
    assert records[999]["name"] == "Item 999"
    assert records[999]["price"] == 1498.50


def test_very_long_attribute_value() -> None:
    """T2.2.3: Attribute exceeding 10,000 characters is extracted without truncation."""
    long_data = "X" * 15000
    html = f'<div data-payload="{long_data}">Content</div>'
    extractor = Extractor(fields={"payload": FieldSpec(name="payload", selector="div::attr(data-payload)")})
    records = extractor.extract(html)
    assert len(records[0]["payload"]) == 15000


def test_complex_css_pseudo_selectors(fixtures_path: Path) -> None:
    """T2.2.4: Complex CSS pseudo-selectors (first-child, nth-of-type)."""
    html = (fixtures_path / "data_table.html").read_text(encoding="utf-8")
    extractor = Extractor(
        fields={
            "first_ticker": FieldSpec(name="first_ticker", selector="table.financial-data tbody tr:first-child td.ticker"),
            "third_price": FieldSpec(name="third_price", selector="table.financial-data tbody tr:nth-of-type(3) td.price"),
        }
    )
    records = extractor.extract(html)
    assert records[0]["first_ticker"] == "AAPL"
    assert "$175.80" in records[0]["third_price"]


def test_base_tag_relative_url_resolution(fixtures_path: Path) -> None:
    """T2.2.5: <base href="..."> resolution takes precedence over source URL."""
    html = (fixtures_path / "edge_cases.html").read_text(encoding="utf-8")
    extractor = Extractor(
        fields={"target": FieldSpec(name="target", selector="a.link-item::attr(href)", type="url")}
    )
    records = extractor.extract(html, base_url="http://fallback.com/ignored/")
    # Base href in fixture is https://example.com/base/path/
    assert "https://example.com/base/relative/target.html" in records[0]["target"]


# =========================================================================
# Category 3: Special Characters, Unicode, and Malformed HTML (>=5 tests)
# =========================================================================

def test_multilingual_unicode_preservation(fixtures_path: Path) -> None:
    """T2.3.1: Cyrillic, currency symbols (€, ¥), and emojis are preserved accurately."""
    html = (fixtures_path / "malformed.html").read_text(encoding="utf-8")
    extractor = Extractor(
        fields={
            "currency": FieldSpec(name="currency", selector="span.price"),
            "emoji": FieldSpec(name="emoji", selector="span.emoji"),
            "cyrillic": FieldSpec(name="cyrillic", selector="span.cyrillic"),
        }
    )
    records = extractor.extract(html)
    assert "€49.99 / ¥6,500" in records[0]["currency"]
    assert "🚀✨" in records[0]["emoji"]
    assert "Привет, мир!" in records[0]["cyrillic"]


def test_html_entities_unescaping() -> None:
    """T2.3.2: Standard and numerical HTML entities are unescaped into readable characters."""
    html = "<div>Tom &amp; Jerry &quot;Classic&#39;s&quot; &copy; 2026</div>"
    extractor = Extractor(fields={"title": FieldSpec(name="title", selector="div::text")})
    records = extractor.extract(html)
    assert records[0]["title"] == "Tom & Jerry \"Classic's\" © 2026"


def test_malformed_unclosed_tags_lenient_parsing(fixtures_path: Path) -> None:
    """T2.3.3: Lenient parser parses unclosed tags without crashing."""
    html = (fixtures_path / "malformed.html").read_text(encoding="utf-8")
    extractor = Extractor(fields={"h1": FieldSpec(name="h1", selector="h1")})
    records = extractor.extract(html)
    assert "Broken HTML & Special Characters" in records[0]["h1"]


def test_script_tag_content_not_polluting_text(fixtures_path: Path) -> None:
    """T2.3.4: Text inside script and style tags does not pollute extracted body text."""
    html = (fixtures_path / "malformed.html").read_text(encoding="utf-8")
    extractor = Extractor(fields={"text": FieldSpec(name="text", selector="p")})
    records = extractor.extract(html)
    assert "This should not be extracted" not in records[0]["text"]


def test_csv_formula_injection_and_line_breaks() -> None:
    """T2.3.5: Values with line breaks, commas, and leading '=' are safely serialized in CSV."""
    records = [{"formula": "=SUM(1,2)", "multiline": "Line 1\nLine 2", "quotes": 'He said "Hello"'}]
    out = Exporter.export(records, format="csv")
    reader = csv.DictReader(io.StringIO(out))
    row = next(reader)
    assert row["formula"] == "=SUM(1,2)"
    assert row["multiline"] == "Line 1\nLine 2"
    assert row["quotes"] == 'He said "Hello"'


# =========================================================================
# Category 4: HTTP Status Codes & Network Faults (>=5 tests)
# =========================================================================

def test_network_404_raises_network_error(mock_server: str) -> None:
    """T2.4.1: HTTP 404 Not Found raises NetworkError with 404 status code."""
    fetcher = Fetcher(ScraperJobConfig(retries=0))
    with pytest.raises(NetworkError) as exc_info:
        fetcher.fetch(f"{mock_server}/status/404")
    assert exc_info.value.status_code == 404
    assert "404 Not Found" in exc_info.value.message


def test_network_403_raises_network_error(mock_server: str) -> None:
    """T2.4.2: HTTP 403 Forbidden raises NetworkError with 403 status code."""
    fetcher = Fetcher(ScraperJobConfig(retries=0))
    with pytest.raises(NetworkError) as exc_info:
        fetcher.fetch(f"{mock_server}/status/403")
    assert exc_info.value.status_code == 403
    assert "403 Forbidden" in exc_info.value.message


def test_network_500_server_error_exhausted(mock_server: str) -> None:
    """T2.4.3: HTTP 500 error raises NetworkError after retries exhausted."""
    fetcher = Fetcher(ScraperJobConfig(retries=1))
    with pytest.raises(NetworkError) as exc_info:
        fetcher.fetch(f"{mock_server}/status/500")
    assert exc_info.value.status_code == 500


def test_network_invalid_domain_raises_network_error() -> None:
    """T2.4.4: Non-existent host domain raises NetworkError."""
    fetcher = Fetcher(ScraperJobConfig(timeout=1.0, retries=0))
    with pytest.raises(NetworkError) as exc_info:
        fetcher.fetch("http://this-domain-definitely-does-not-exist-12345.xyz")
    assert "Failed to establish connection" in exc_info.value.message or "error" in exc_info.value.message.lower()


def test_network_connect_timeout_raises_network_error(mock_server: str) -> None:
    """T2.4.5: Exceeding read timeout raises NetworkError."""
    fetcher = Fetcher(ScraperJobConfig(timeout=0.2, retries=0))
    with pytest.raises(NetworkError) as exc_info:
        fetcher.fetch(f"{mock_server}/slow?delay=0.8")
    assert "timed out" in exc_info.value.message.lower()


# =========================================================================
# Category 5: Selector Mismatches & Partial Data (>=5 tests)
# =========================================================================

def test_container_items_partial_missing_fields(fixtures_path: Path) -> None:
    """T2.5.1: Container items with missing optional elements receive configured defaults."""
    html = (fixtures_path / "edge_cases.html").read_text(encoding="utf-8")
    extractor = Extractor(
        item_selector=".card-item",
        fields={
            "title": FieldSpec(name="title", selector="h4.card-title"),
            "price": FieldSpec(name="price", selector="span.card-price", default="$0.00"),
        },
    )
    records = extractor.extract(html)
    assert len(records) == 2
    assert records[0]["price"] == "$10.00"
    assert records[1]["price"] == "$0.00"


def test_attribute_missing_on_matched_element() -> None:
    """T2.5.2: Querying attribute that doesn't exist on element returns default."""
    html = '<span class="item">Text without data attribute</span>'
    extractor = Extractor(fields={
        "data_id": FieldSpec(name="data_id", selector="span.item::attr(data-id)", default="NONE")
    })
    records = extractor.extract(html)
    assert records[0]["data_id"] == "NONE"


def test_invalid_css_selector_raises_extraction_error() -> None:
    """T2.5.3: Invalid CSS selector syntax raises ExtractionError."""
    html = "<div>Content</div>"
    extractor = Extractor(fields={"f": FieldSpec(name="f", selector="div[[[broken")})
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(html)
    assert "failed" in exc_info.value.message.lower()


def test_invalid_xpath_syntax_raises_extraction_error() -> None:
    """T2.5.4: Invalid XPath syntax raises ExtractionError."""
    html = "<div>Content</div>"
    extractor = Extractor(fields={"f": FieldSpec(name="f", selector="//div[unclosed", selector_type="xpath")})
    with pytest.raises(ExtractionError) as exc_info:
        extractor.extract(html)
    assert "xpath" in exc_info.value.message.lower()


def test_multiple_flag_empty_match_returns_empty_list() -> None:
    """T2.5.5: Field with multiple=True on non-existent selector returns [] instead of None."""
    html = "<div>No tags here</div>"
    extractor = Extractor(fields={
        "tags": FieldSpec(name="tags", selector="span.tag", multiple=True)
    })
    records = extractor.extract(html)
    assert records[0]["tags"] == []


# =========================================================================
# Category 6: Filesystem & Export Boundaries (>=5 tests)
# =========================================================================

def test_export_creates_nested_directories(tmp_path: Path) -> None:
    """T2.6.1: Destination file in deep non-existent directory creates parents automatically."""
    target_file = tmp_path / "a" / "b" / "c" / "output.csv"
    records = [{"key": "val"}]
    Exporter.export(records, format="csv", output_path=str(target_file))
    assert target_file.exists()


def test_export_overwrites_existing_file_safely(tmp_path: Path) -> None:
    """T2.6.2: Existing file is cleanly overwritten when append=False."""
    target_file = tmp_path / "overwrite_me.json"
    target_file.write_text(json.dumps([{"old": "data"}]))
    new_records = [{"new": "data"}]
    Exporter.export(new_records, format="json", output_path=str(target_file), append=False)
    content = json.loads(target_file.read_text(encoding="utf-8-sig"))
    assert content == [{"new": "data"}]


def test_export_csv_append_mode(tmp_path: Path) -> None:
    """T2.6.3: CSV append=True appends rows without repeating headers."""
    target_file = tmp_path / "append_test.csv"
    Exporter.export([{"id": 1, "name": "A"}], format="csv", output_path=str(target_file))
    Exporter.export([{"id": 2, "name": "B"}], format="csv", output_path=str(target_file), append=True)

    with open(target_file, "r", encoding="utf-8-sig") as fp:
        reader = list(csv.DictReader(fp))
    assert len(reader) == 2
    assert reader[0]["id"] == "1"
    assert reader[1]["id"] == "2"


def test_export_json_array_append_mode(tmp_path: Path) -> None:
    """T2.6.4: JSON append=True merges new records into existing JSON array."""
    target_file = tmp_path / "append_test.json"
    Exporter.export([{"id": 1}], format="json", output_path=str(target_file))
    Exporter.export([{"id": 2}], format="json", output_path=str(target_file), append=True)

    data = json.loads(target_file.read_text(encoding="utf-8-sig"))
    assert len(data) == 2
    assert data[0]["id"] == 1
    assert data[1]["id"] == 2


def test_export_unsupported_format_raises_export_error() -> None:
    """T2.6.5: Unsupported export format raises ExportError."""
    with pytest.raises(ExportError) as exc_info:
        Exporter.export([{"id": 1}], format="parquet")
    assert "Unsupported export format" in exc_info.value.message
