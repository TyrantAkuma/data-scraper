"""Tier 3: Cross-Feature Integration and Combination Tests."""

import csv
import io
import json
from pathlib import Path
import time
import pytest

from datascrap.cli import main
from datascrap.config import build_job_config, load_config_file
from datascrap.engine import Scraper, scrape_url
from datascrap.models import FieldSpec, ScraperJobConfig


def test_t3_1_yaml_config_with_mock_server_csv_export(mock_server: str, fixtures_path: Path, tmp_path: Path) -> None:
    """T3.1: YAML configuration file scraping from mock server exporting to CSV."""
    # Write a dynamic YAML pointing to mock_server
    cfg_file = tmp_path / "dynamic_job.yaml"
    out_file = tmp_path / "output.csv"
    cfg_content = f"""
targets:
  start_urls:
    - "{mock_server}/ecommerce_catalog.html"
extraction:
  item_selector: ".product-card"
  fields:
    title: "h3.product-title a::text"
    price:
      selector: "p.price::text"
      type: "float"
output:
  format: "csv"
  file: "{out_file.as_posix()}"
"""
    cfg_file.write_text(cfg_content, encoding="utf-8")
    code = main(["--config", str(cfg_file)])
    assert code == 0
    assert out_file.exists()

    with open(out_file, "r", encoding="utf-8-sig") as fp:
        rows = list(csv.DictReader(fp))
    assert len(rows) == 10
    assert rows[0]["title"] == "Quantum Wireless Earbuds"
    assert float(rows[0]["price"]) == 79.99


def test_t3_2_retry_503_recovery_with_json_output(mock_server: str, tmp_path: Path) -> None:
    """T3.2: Scrape endpoint that fails with 503 on first try, recovers on retry, outputs JSON."""
    out_file = tmp_path / "recovered.json"
    code = main([
        f"{mock_server}/flaky-503",
        "-s", "title=h1",
        "-o", str(out_file),
        "-r", "2",
    ])
    assert code == 0
    assert out_file.exists()
    data = json.loads(out_file.read_text(encoding="utf-8-sig"))
    assert len(data) == 1
    assert "Recovered from 503" in data[0]["title"]


def test_t3_3_cli_flags_override_config_file(mock_server: str, tmp_path: Path) -> None:
    """T3.3: CLI flags override settings in configuration file."""
    cfg_file = tmp_path / "base_job.yaml"
    cfg_out = tmp_path / "from_config.csv"
    cli_out = tmp_path / "from_cli.json"

    cfg_content = f"""
targets:
  start_urls:
    - "{mock_server}/ecommerce_catalog.html"
output:
  format: "csv"
  file: "{cfg_out.as_posix()}"
"""
    cfg_file.write_text(cfg_content, encoding="utf-8")

    # CLI overrides output to JSON and max-pages to 1
    code = main([
        "--config", str(cfg_file),
        "-o", str(cli_out),
        "-f", "json",
        "-s", "h1=h1",
    ])
    assert code == 0
    assert cli_out.exists()
    assert not cfg_out.exists()
    data = json.loads(cli_out.read_text(encoding="utf-8-sig"))
    assert len(data) >= 1


def test_t3_4_batch_scraping_with_rate_limiting(mock_server: str) -> None:
    """T3.4: Programmatic batch scraping respects rate limit delays between pages."""
    urls = [
        f"{mock_server}/ecommerce_catalog.html",
        f"{mock_server}/blog_post.html",
        f"{mock_server}/data_table.html",
    ]
    cfg = ScraperJobConfig(
        start_urls=urls,
        delay=0.15,
        fields={"title": FieldSpec(name="title", selector="h1")},
    )
    scraper = Scraper(cfg)
    t0 = time.time()
    res = scraper.run()
    elapsed = time.time() - t0
    # 3 requests with 0.15s delay between sequential fetches -> at least 0.3s
    assert elapsed >= 0.28
    assert res.total_urls == 3
    assert res.successful_urls == 3


def test_t3_5_mixed_batch_success_and_failure_isolation(mock_server: str, capsys: pytest.CaptureFixture) -> None:
    """T3.5: In multi-URL batch, single 404 failure does not terminate remaining URLs."""
    urls = [
        f"{mock_server}/blog_post.html",
        f"{mock_server}/status/404",
        f"{mock_server}/data_table.html",
    ]
    cfg = ScraperJobConfig(
        start_urls=urls,
        fields={"h1": FieldSpec(name="h1", selector="h1, h2")},
    )
    scraper = Scraper(cfg)
    res = scraper.run()
    assert res.total_urls == 3
    assert res.successful_urls == 2
    assert res.failed_urls == 1
    assert len(res.records) == 2


def test_t3_6_malformed_html_hybrid_extraction_to_jsonl(mock_server: str, tmp_path: Path) -> None:
    """T3.6: Malformed HTML with CSS + XPath hybrid extraction streamed to JSONL."""
    out_file = tmp_path / "malformed.jsonl"
    code = main([
        f"{mock_server}/malformed.html",
        "-s", "h1=h1",
        "--xpath", "link=//a[@class='item-link']/@href",
        "-o", str(out_file),
        "-f", "jsonl",
    ])
    assert code == 0
    assert out_file.exists()
    lines = [json.loads(line) for line in out_file.read_text(encoding="utf-8-sig").splitlines() if line]
    assert len(lines) == 1
    assert "Broken HTML" in lines[0]["h1"]
    assert "/item?id=123" in lines[0]["link"]


def test_t3_7_user_agent_and_header_forwarding(mock_server: str) -> None:
    """T3.7: Custom User-Agent and headers forwarded cleanly through full scraper pipeline."""
    cfg = ScraperJobConfig(
        start_urls=[f"{mock_server}/echo-headers"],
        user_agent="EnterpriseScraper/5.0",
        headers={"X-Department": "Research", "Authorization": "Token secret123"},
    )
    fetcher = Scraper(cfg).fetcher
    resp = fetcher.fetch(f"{mock_server}/echo-headers")
    headers = resp.json()
    assert headers.get("User-Agent") == "EnterpriseScraper/5.0"
    assert headers.get("X-Department") == "Research"
    assert headers.get("Authorization") == "Token secret123"


def test_t3_8_programmatic_scrape_url_helper(mock_server: str) -> None:
    """T3.8: Direct scrape_url function extracts, coerces types, and resolves URLs."""
    records = scrape_url(
        f"{mock_server}/ecommerce_catalog.html",
        item_selector=".product-card",
        fields={
            "title": "h3.product-title a",
            "price": {"selector": "p.price", "type": "float"},
            "link": {"selector": "h3.product-title a::attr(href)", "type": "url"},
        },
        include_metadata=False,
    )
    assert len(records) == 10
    assert records[0]["price"] == 79.99
    assert records[0]["link"].startswith(f"{mock_server}/products/gh-001")


def test_t3_9_link_pagination_csv_with_metadata(mock_server: str, tmp_path: Path) -> None:
    """T3.9: Link-following pagination exported to CSV with metadata fields attached."""
    out_file = tmp_path / "paginated.csv"
    code = main([
        f"{mock_server}/ecommerce_catalog.html",
        "--item", ".product-card",
        "-s", "title=h3.product-title a",
        "--next-page", "a.next::attr(href)",
        "-p", "2",
        "-o", str(out_file),
    ])
    assert code == 0
    assert out_file.exists()

    with open(out_file, "r", encoding="utf-8-sig") as fp:
        rows = list(csv.DictReader(fp))
    # Page 1 (10) + Page 2 (2) = 12 items
    assert len(rows) == 12
    assert "_url" in rows[0]
    assert "_scraped_at" in rows[0]
    assert rows[0]["_page_number"] == "1"
    assert rows[11]["_page_number"] == "2"


def test_t3_10_template_pagination_jsonl_streaming(mock_server: str, tmp_path: Path) -> None:
    """T3.10: Template pagination streaming to JSONL."""
    out_file = tmp_path / "template.jsonl"
    code = main([
        "--page-template", f"{mock_server}/template/page/{{page}}",
        "--item", ".item",
        "-s", "heading=h3",
        "-p", "3",
        "-o", str(out_file),
    ])
    assert code == 0
    lines = [json.loads(line) for line in out_file.read_text(encoding="utf-8-sig").splitlines() if line]
    assert len(lines) == 3
    assert lines[0]["heading"] == "Item Page 1"
    assert lines[2]["heading"] == "Item Page 3"


def test_t3_11_state_checkpoint_and_resume(mock_server: str, tmp_path: Path) -> None:
    """T3.11: Checkpoint state file enables resumption without duplicate requests."""
    state_file = tmp_path / "job.state.json"
    out_file = tmp_path / "resume_test.json"

    url1 = f"{mock_server}/ecommerce_catalog.html"
    url2 = f"{mock_server}/blog_post.html"

    # Run 1: Scrapes URL 1 and writes checkpoint
    code1 = main([
        url1,
        "-s", "h1=h1",
        "--state-file", str(state_file),
        "-o", str(out_file),
    ])
    assert code1 == 0
    assert state_file.exists()

    # Run 2: With both URLs; URL 1 is skipped because it's in state file
    code2 = main([
        url1, url2,
        "-s", "h1=h1",
        "--state-file", str(state_file),
        "-o", str(out_file),
    ])
    assert code2 == 0
    state_data = json.loads(state_file.read_text(encoding="utf-8"))
    assert len(state_data["visited_urls"]) == 2


def test_t3_12_dry_run_mode_does_not_mutate_files(mock_server: str, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """T3.12: --dry-run prints sample records to stdout and creates no output file."""
    out_file = tmp_path / "should_not_exist.json"
    code = main([
        f"{mock_server}/ecommerce_catalog.html",
        "--item", ".product-card",
        "-s", "title=h3.product-title a",
        "--dry-run",
        "-o", str(out_file),
    ])
    assert code == 0
    assert not out_file.exists()
    captured = capsys.readouterr()
    assert "DRY-RUN PREVIEW" in captured.err
    assert "Quantum Wireless Earbuds" in captured.out
