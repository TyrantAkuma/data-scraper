"""Scraper Engine coordinating fetcher, extractor, pagination, state, and exports."""

import json
import logging
from pathlib import Path
import sys
from typing import Any, Dict, Generator, List, Optional, Set
from urllib.parse import urljoin

from datascrap.config import parse_field_spec
from datascrap.exceptions import DataScrapException, ExtractionError, NetworkError
from datascrap.exporter import Exporter
from datascrap.extractor import Extractor
from datascrap.fetcher import Fetcher
from datascrap.models import FieldSpec, ScrapedRecord, ScrapeResult, ScraperJobConfig

logger = logging.getLogger("datascrap.engine")


class Scraper:
    """Core scraping coordinator running multi-page crawls, item extraction, and export."""

    def __init__(self, config: Optional[ScraperJobConfig] = None):
        self.config = config or ScraperJobConfig()
        self.fetcher = Fetcher(self.config)
        self.extractor = Extractor(
            item_selector=self.config.item_selector,
            fields=self.config.fields,
            include_metadata=self.config.include_metadata,
        )
        self.visited_urls: Set[str] = set()
        self.collected_records: List[Dict[str, Any]] = []

        # Load checkpoint state if configured
        if self.config.state_file:
            self._load_state(self.config.state_file)

    def _load_state(self, state_file_path: str) -> None:
        """Load previously visited URLs from checkpoint file."""
        p = Path(state_file_path)
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self.visited_urls.update(data.get("visited_urls", []))
                    sys.stderr.write(
                        f"[datascrap] INFO: Resumed from state file '{state_file_path}' ({len(self.visited_urls)} URLs previously completed).\n"
                    )
            except Exception as e:
                sys.stderr.write(
                    f"[datascrap] WARNING: Could not read state file '{state_file_path}': {e}\n"
                )

    def _save_state(self, state_file_path: str) -> None:
        """Write current progress to checkpoint file."""
        p = Path(state_file_path)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            state_data = {
                "visited_urls": sorted(list(self.visited_urls)),
                "records_count": len(self.collected_records),
            }
            p.write_text(json.dumps(state_data, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"Could not save state file: {e}")

    def run(self) -> ScrapeResult:
        """
        Execute scraping job, export results, and return ScrapeResult summary.

        Raises:
            DataScrapException: On fatal network, extraction, or configuration failure.
        """
        result = ScrapeResult()
        total_urls_to_process = len(self.config.start_urls)
        is_batch = total_urls_to_process > 1

        if self.config.dry_run:
            if not self.config.quiet:
                sys.stderr.write("[datascrap] INFO: Running in --dry-run mode (previewing first page).\n")

        # Determine crawl loop based on pagination type
        if self.config.pagination_type == "template" and self.config.page_template:
            self._run_template_pagination(result)
        else:
            for url in self.config.start_urls:
                if url in self.visited_urls:
                    if self.config.verbose:
                        sys.stderr.write(f"[datascrap] INFO: Skipping already visited URL '{url}'.\n")
                    continue

                result.total_urls += 1
                try:
                    if self.config.pagination_type == "link" and self.config.pagination_selector:
                        self._run_link_pagination(url, result)
                    else:
                        self._scrape_single_page(url, 1, result)
                    result.successful_urls += 1
                except (NetworkError, ExtractionError) as e:
                    result.failed_urls += 1
                    result.errors.append(f"{url}: {e}")
                    if is_batch:
                        # Non-fatal batch error isolation
                        sys.stderr.write(
                            f"[datascrap] WARNING: Failed processing '{url}': {e.message}\n"
                        )
                        continue
                    else:
                        # Single target failure is fatal
                        raise

                if self.config.dry_run:
                    break

                if self.config.max_items and len(self.collected_records) >= self.config.max_items:
                    break

        result.records = self.collected_records

        # Export collected data
        if not self.config.dry_run:
            Exporter.export(
                records=self.collected_records,
                format=self.config.output_format,
                output_path=self.config.output_path,
                append=self.config.append,
                indent=self.config.indent,
            )
            if self.config.output_path and not self.config.quiet:
                sys.stderr.write(
                    f"[datascrap] SUCCESS: Scraped {len(self.collected_records)} item(s). Saved to '{self.config.output_path}'.\n"
                )
        else:
            # In dry-run mode, print sample records to stdout
            preview_records = self.collected_records[:3]
            preview_json = json.dumps(preview_records, indent=2, ensure_ascii=False)
            sys.stdout.write(preview_json + "\n")
            sys.stderr.write(
                f"[datascrap] DRY-RUN PREVIEW: Extracted {len(self.collected_records)} item(s) total. Displaying {len(preview_records)} sample record(s).\n"
            )

        if self.config.state_file:
            self._save_state(self.config.state_file)

        return result

    def _scrape_single_page(
        self, url: str, page_number: int, result: ScrapeResult
    ) -> List[Dict[str, Any]]:
        """Fetch and extract records from a single page."""
        if not self.config.quiet and self.config.verbose:
            sys.stderr.write(f"[datascrap] INFO: Fetching '{url}' (page {page_number}) ...\n")

        resp = self.fetcher.fetch(url)
        self.visited_urls.add(url)

        records = self.extractor.extract(
            resp.text, base_url=resp.url, page_number=page_number
        )

        if self.config.max_items is not None:
            remaining = self.config.max_items - len(self.collected_records)
            if remaining <= 0:
                return []
            records = records[:remaining]

        self.collected_records.extend(records)

        if self.config.verbose and not self.config.quiet:
            sys.stderr.write(
                f"[datascrap] INFO: Extracted {len(records)} item(s) from page {page_number}.\n"
            )

        return records

    def _run_link_pagination(self, seed_url: str, result: ScrapeResult) -> None:
        """Follow next-page links extracted via pagination_selector."""
        current_url = seed_url
        page_number = 1
        max_pages = self.config.max_pages if not self.config.dry_run else 1

        while current_url and page_number <= max_pages:
            if current_url in self.visited_urls and page_number > 1:
                if not self.config.quiet:
                    sys.stderr.write(
                        f"[datascrap] WARNING: Pagination cycle detected at '{current_url}'. Halting pagination.\n"
                    )
                break

            resp = self.fetcher.fetch(current_url)
            self.visited_urls.add(current_url)

            records = self.extractor.extract(
                resp.text, base_url=resp.url, page_number=page_number
            )

            if self.config.max_items is not None:
                remaining = self.config.max_items - len(self.collected_records)
                records = records[:remaining]

            self.collected_records.extend(records)

            if self.config.max_items and len(self.collected_records) >= self.config.max_items:
                if not self.config.quiet:
                    sys.stderr.write(
                        f"[datascrap] INFO: Reached --max-items limit ({self.config.max_items}). Halting pagination.\n"
                    )
                break

            if page_number >= max_pages:
                break

            # Find next page link
            next_url = self._extract_next_page_link(resp.text, resp.url)
            if not next_url:
                if self.config.verbose and not self.config.quiet:
                    sys.stderr.write(
                        "[datascrap] INFO: No next page link found. Reached end of pagination.\n"
                    )
                break

            current_url = next_url
            page_number += 1

    def _extract_next_page_link(self, html: str, base_url: str) -> Optional[str]:
        """Extract and resolve next page link URL using pagination_selector."""
        sel = self.config.pagination_selector
        if not sel:
            return None

        # Build a temporary extractor for next page link
        link_spec = FieldSpec(
            name="_next",
            selector=sel,
            type="url",
            attribute="href" if "::" not in sel else None,
        )
        temp_extractor = Extractor(
            item_selector=None,
            fields={"_next": link_spec},
            include_metadata=False,
        )
        records = temp_extractor.extract(html, base_url=base_url)
        if records and records[0].get("_next"):
            raw_link = str(records[0]["_next"]).strip()
            if raw_link and not raw_link.startswith("javascript:"):
                return urljoin(base_url, raw_link)
        return None

    def _run_template_pagination(self, result: ScrapeResult) -> None:
        """Iterate through pages using URL template (e.g. https://example.com/items?page={page})."""
        template = self.config.page_template
        assert template is not None

        start_page = self.config.start_page
        step = self.config.page_step
        max_pages = self.config.max_pages if not self.config.dry_run else 1

        for idx in range(max_pages):
            page_num = start_page + idx * step
            try:
                page_url = template.format(page=page_num)
            except Exception as e:
                raise ExtractionError(
                    f"Invalid page template '{template}': {e}",
                    hint="Ensure template contains '{page}' placeholder.",
                ) from e

            if page_url in self.visited_urls:
                continue

            result.total_urls += 1
            try:
                records = self._scrape_single_page(page_url, page_num, result)
                result.successful_urls += 1
                if not records:
                    # Consecutive empty page might indicate end of pagination
                    if self.config.verbose and not self.config.quiet:
                        sys.stderr.write(
                            f"[datascrap] INFO: 0 items found on page {page_num}. Terminating template pagination.\n"
                        )
                    break
            except NetworkError as e:
                result.failed_urls += 1
                result.errors.append(f"{page_url}: {e}")
                if e.status_code == 404:
                    # Page beyond bounds typically gives 404, clean termination
                    if not self.config.quiet:
                        sys.stderr.write(
                            f"[datascrap] INFO: Reached end of pagination (HTTP 404 on page {page_num}).\n"
                        )
                    break
                raise

            if self.config.dry_run:
                break

            if self.config.max_items and len(self.collected_records) >= self.config.max_items:
                break


def scrape_url(
    url: str,
    fields: Optional[Dict[str, Any]] = None,
    item_selector: Optional[str] = None,
    output_format: str = "json",
    output_path: Optional[str] = None,
    timeout: float = 15.0,
    **kwargs: Any,
) -> List[Dict[str, Any]]:
    """
    High-level programmatic API for extracting structured data from a single URL.

    Example:
        >>> items = scrape_url("https://example.com", fields={"title": "h1"})
    """
    field_specs: Dict[str, FieldSpec] = {}
    if fields:
        for k, v in fields.items():
            field_specs[k] = parse_field_spec(k, v)

    config = ScraperJobConfig(
        start_urls=[url],
        fields=field_specs,
        item_selector=item_selector,
        output_format=output_format,
        output_path=output_path,
        timeout=timeout,
        **kwargs,
    )
    scraper = Scraper(config)
    res = scraper.run()
    return res.records
