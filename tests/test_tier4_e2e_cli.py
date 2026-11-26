"""Tier 4: Real-World Workload Scenarios and Subprocess CLI E2E Verification."""

import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import pytest


def test_t4_1_ecommerce_catalog_crawl_scenario(mock_server: str, tmp_path: Path) -> None:
    """T4.1 Real-World Scenario: E-commerce multi-page catalog crawl to CSV."""
    out_csv = tmp_path / "catalog_export.csv"
    cmd = [
        sys.executable, "-m", "datascrap",
        f"{mock_server}/ecommerce_catalog.html",
        "--item", ".product-card",
        "-s", "title=h3.product-title a",
        "-s", "price=p.price",
        "-s", "rating=span.rating",
        "-s", "stock=span.stock",
        "-s", "link=h3.product-title a::attr(href)",
        "--next-page", "a.next::attr(href)",
        "-p", "3",
        "-o", str(out_csv),
        "-f", "csv",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0
    assert out_csv.exists()

    with open(out_csv, "r", encoding="utf-8-sig") as fp:
        rows = list(csv.DictReader(fp))

    assert len(rows) == 13
    assert rows[0]["title"] == "Quantum Wireless Earbuds"
    assert "$79.99" in rows[0]["price"]
    assert "4.8" in rows[0]["rating"]
    assert "In Stock" in rows[0]["stock"]
    assert f"{mock_server}/products/gh-001" in rows[0]["link"]


def test_t4_2_blog_archive_and_comments_scenario(mock_server: str, tmp_path: Path) -> None:
    """T4.2 Real-World Scenario: Publication blog article with XPath metadata & comments."""
    out_json = tmp_path / "blog_article.json"
    cmd = [
        sys.executable, "-m", "datascrap",
        f"{mock_server}/blog_post.html",
        "-s", "title=h1.entry-title",
        "--xpath", "author=//span[@class='author']//a/text()",
        "--xpath", "iso_date=//time[@class='published-date']/@datetime",
        "-s", "read_time=span.read-time",
        "-o", str(out_json),
        "-f", "json",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0
    assert out_json.exists()

    data = json.loads(out_json.read_text(encoding="utf-8-sig"))
    assert len(data) == 1
    assert data[0]["title"] == "Building Scalable Web Scrapers in Python"
    assert data[0]["author"] == "John Doe"
    assert data[0]["iso_date"] == "2026-03-15T08:00:00Z"
    assert "5 min read" in data[0]["read_time"]


def test_t4_3_financial_data_table_scenario(mock_server: str, tmp_path: Path) -> None:
    """T4.3 Real-World Scenario: Financial data table extraction to JSONL."""
    out_jsonl = tmp_path / "financial_data.jsonl"
    cmd = [
        sys.executable, "-m", "datascrap",
        f"{mock_server}/data_table.html",
        "--item", "table.financial-data tbody tr.row-stock",
        "-s", "ticker=td.ticker",
        "-s", "company=td.company",
        "-s", "price=td.price",
        "-s", "pe=td.pe",
        "-o", str(out_jsonl),
        "-f", "jsonl",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0
    assert out_jsonl.exists()

    lines = [json.loads(line) for line in out_jsonl.read_text(encoding="utf-8-sig").splitlines() if line]
    assert len(lines) == 5
    assert lines[0]["ticker"] == "AAPL"
    assert lines[0]["company"] == "Apple Inc."
    assert lines[1]["ticker"] == "MSFT"
    assert lines[4]["ticker"] == "NVDA"


def test_t4_4_subprocess_cli_exit_codes(mock_server: str) -> None:
    """T4.4 E2E CLI Subprocess: Verify deterministic POSIX exit codes."""
    # Exit Code 0: Success
    p0 = subprocess.run([sys.executable, "-m", "datascrap", "--help"], capture_output=True, text=True)
    assert p0.returncode == 0

    # Exit Code 0: Version
    pV = subprocess.run([sys.executable, "-m", "datascrap", "--version"], capture_output=True, text=True)
    assert pV.returncode == 0
    assert "1.0.0" in pV.stdout or "1.0.0" in pV.stderr

    # Exit Code 2: Missing arguments / config error
    p2 = subprocess.run([sys.executable, "-m", "datascrap"], capture_output=True, text=True)
    assert p2.returncode == 2
    assert "ConfigError" in p2.stderr

    # Exit Code 3: Network 404
    p3 = subprocess.run([sys.executable, "-m", "datascrap", f"{mock_server}/status/404"], capture_output=True, text=True)
    assert p3.returncode == 3
    assert "404 Not Found" in p3.stderr

    # Exit Code 4: Invalid selector
    p4 = subprocess.run([sys.executable, "-m", "datascrap", f"{mock_server}/blog_post.html", "-s", "bad=div[[broken"], capture_output=True, text=True)
    assert p4.returncode == 4
    assert "ExtractionError" in p4.stderr


def test_t4_5_subprocess_cli_stdout_vs_stderr_isolation(mock_server: str) -> None:
    """T4.5 E2E CLI Subprocess: stdout has pure structured data, logs are isolated to stderr."""
    cmd = [
        sys.executable, "-m", "datascrap",
        f"{mock_server}/ecommerce_catalog.html",
        "--item", ".product-card",
        "-s", "name=h3.product-title a",
        "--max-items", "3",
        "-f", "json",
        "-v",  # Verbose logs enabled
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0

    # stdout must be parseable JSON without log contamination
    stdout_data = json.loads(proc.stdout)
    assert isinstance(stdout_data, list)
    assert len(stdout_data) == 3
    assert stdout_data[0]["name"] == "Quantum Wireless Earbuds"

    # stderr must contain verbose logs
    assert "[datascrap]" in proc.stderr


def test_t4_6_subprocess_cli_urls_file_batch(mock_server: str, tmp_path: Path) -> None:
    """T4.6 E2E CLI Subprocess: Batch URL scraping via --urls-file."""
    batch_file = tmp_path / "urls.txt"
    batch_file.write_text(f"{mock_server}/blog_post.html\n{mock_server}/data_table.html\n")
    out_file = tmp_path / "batch_out.json"

    cmd = [
        sys.executable, "-m", "datascrap",
        "--urls-file", str(batch_file),
        "-s", "title=h1, h2",
        "-o", str(out_file),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0
    assert out_file.exists()
    records = json.loads(out_file.read_text(encoding="utf-8-sig"))
    assert len(records) == 2


def test_t4_7_subprocess_cli_stdin_url_piping(mock_server: str, tmp_path: Path) -> None:
    """T4.7 E2E CLI Subprocess: Piping URLs via stdin (--urls-file -)."""
    out_file = tmp_path / "stdin_out.json"
    stdin_input = f"{mock_server}/blog_post.html\n"

    cmd = [
        sys.executable, "-m", "datascrap",
        "--urls-file", "-",
        "-s", "title=h1",
        "-o", str(out_file),
    ]
    proc = subprocess.run(cmd, input=stdin_input, capture_output=True, text=True, check=False)
    assert proc.returncode == 0
    assert out_file.exists()
    records = json.loads(out_file.read_text(encoding="utf-8-sig"))
    assert len(records) == 1
    assert "Building Scalable Web Scrapers" in records[0]["title"]


def test_t4_8_high_volume_extraction_stress() -> None:
    """T4.8 Stress Test: Parse 2,000 synthetic records in memory measuring time and stability."""
    import time
    from datascrap.extractor import Extractor
    from datascrap.models import FieldSpec

    count = 2000
    rows = "".join(f"<div class='product' id='p-{i}'><h3>Title {i}</h3><span class='cost'>${i}.99</span></div>" for i in range(count))
    html = f"<html><body><section>{rows}</section></body></html>"

    extractor = Extractor(
        item_selector=".product",
        fields={
            "id": FieldSpec(name="id", selector="@id", selector_type="xpath"),
            "title": FieldSpec(name="title", selector="h3::text"),
            "cost": FieldSpec(name="cost", selector="span.cost", type="float"),
        },
        include_metadata=False,
    )

    t0 = time.time()
    records = extractor.extract(html)
    elapsed = time.time() - t0

    assert len(records) == count
    assert records[0]["title"] == "Title 0"
    assert records[1999]["title"] == "Title 1999"
    assert records[1999]["cost"] == 1999.99
    # Ensure 2,000 items extract in under 5.0 seconds
    assert elapsed < 5.0
