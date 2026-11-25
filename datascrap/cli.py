"""Command-Line Interface for datascrap with POSIX exit codes and graceful signal handling."""

import argparse
import signal
import sys
from typing import Any, List, Optional

from datascrap.config import build_job_config, load_config_file, load_urls_from_file
from datascrap.engine import Scraper
from datascrap.exceptions import ConfigError, DataScrapException, ExtractionError, NetworkError

__version__ = "1.0.0"

_ACTIVE_SCRAPER: Optional[Scraper] = None


def sigint_handler(signum: int, frame: Any) -> None:  # type: ignore
    """Graceful SIGINT (Ctrl+C) handler preserving collected data and exiting with code 130."""
    sys.stderr.write("\n[datascrap] ABORT: Scrape interrupted by user (SIGINT). Exiting cleanly.\n")
    if _ACTIVE_SCRAPER and _ACTIVE_SCRAPER.collected_records:
        if _ACTIVE_SCRAPER.config.output_path:
            try:
                from datascrap.exporter import Exporter
                Exporter.export(
                    _ACTIVE_SCRAPER.collected_records,
                    format=_ACTIVE_SCRAPER.config.output_format,
                    output_path=_ACTIVE_SCRAPER.config.output_path,
                    append=_ACTIVE_SCRAPER.config.append,
                )
                sys.stderr.write(
                    f"[datascrap] INFO: Flushed {len(_ACTIVE_SCRAPER.collected_records)} item(s) to '{_ACTIVE_SCRAPER.config.output_path}'.\n"
                )
            except Exception as e:
                sys.stderr.write(f"[datascrap] WARNING: Could not flush data on interrupt: {e}\n")
    sys.exit(130)


class CustomArgumentParser(argparse.ArgumentParser):
    """Custom parser raising ConfigError instead of default sys.exit(2) with unformatted message."""

    def error(self, message: str) -> None:
        raise ConfigError(
            message,
            hint="Run 'datascrap --help' to see all supported options and usage examples.",
        )


def build_parser() -> argparse.ArgumentParser:
    """Build the unified command-line argument parser."""
    parser = CustomArgumentParser(
        prog="datascrap",
        description="Production-Ready General-Purpose Command-Line Web Data Scraper",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Quick inline scrape to stdout:
  datascrap "https://example.com" -s "title=h1" -s "link=a::attr(href)"

  # Container scraping to CSV:
  datascrap "https://example.com/products" --item ".product-card" \\
            -s "name=h2" -s "price=.price" -o products.csv

  # Ongoing link-following pagination:
  datascrap "https://example.com/catalog" --next-page "a.next::attr(href)" \\
            --max-pages 5 -o catalog.jsonl

  # Declarative configuration file:
  datascrap --config job.yaml --output data.json

Exit Codes:
  0   Success
  1   General / Unhandled error
  2   CLI usage or configuration syntax error
  3   Network or HTTP failure (timeout, 404, 500)
  4   Extraction or selector syntax failure
  130 Interrupted by user (Ctrl+C / SIGINT)
        """,
    )

    # Positional target URL
    parser.add_argument(
        "positional_urls",
        nargs="*",
        metavar="URL",
        help="Target web page URL(s) to scrape.",
    )

    # Configuration & Targets
    target_group = parser.add_argument_group("Target & Configuration Options")
    target_group.add_argument(
        "-c", "--config",
        dest="config_path",
        metavar="PATH",
        help="Path to YAML or JSON scraping job configuration file.",
    )
    target_group.add_argument(
        "-u", "--url",
        dest="flag_urls",
        action="append",
        metavar="URL",
        help="Target URL (can be specified multiple times).",
    )
    target_group.add_argument(
        "--urls-file",
        dest="urls_file",
        metavar="PATH",
        help="Path to text file containing target URLs (one per line, '-' for stdin).",
    )

    # Extraction
    extract_group = parser.add_argument_group("Extraction Options")
    extract_group.add_argument(
        "-s", "--select", "--selector",
        dest="selectors",
        action="append",
        metavar="FIELD=SELECTOR",
        help="Inline CSS selector extraction rule (e.g. -s 'title=h1' -s 'link=a::attr(href)').",
    )
    extract_group.add_argument(
        "--item", "--item-selector", "--container",
        dest="item_selector",
        metavar="SELECTOR",
        help="Repeating item container selector (e.g. '.product-card').",
    )
    extract_group.add_argument(
        "--xpath",
        dest="xpath_selectors",
        action="append",
        metavar="FIELD=XPATH",
        help="Inline XPath extraction rule (e.g. --xpath 'title=//h1/text()').",
    )

    # Pagination
    pag_group = parser.add_argument_group("Pagination Options")
    pag_group.add_argument(
        "--next-page",
        dest="next_page",
        metavar="SELECTOR",
        help="Next page link selector for continuous link-following pagination.",
    )
    pag_group.add_argument(
        "--page-template",
        dest="page_template",
        metavar="TEMPLATE",
        help="URL template with {page} parameter (e.g. 'https://example.com/items?page={page}').",
    )
    pag_group.add_argument(
        "-p", "--max-pages",
        dest="max_pages",
        type=int,
        metavar="INT",
        help="Maximum number of pages to crawl [default: 1].",
    )
    pag_group.add_argument(
        "--max-items",
        dest="max_items",
        type=int,
        metavar="INT",
        help="Maximum total records to extract across all pages.",
    )

    # Output
    out_group = parser.add_argument_group("Output Options")
    out_group.add_argument(
        "-o", "--output",
        dest="output_path",
        metavar="PATH",
        help="Destination output file path [default: stdout].",
    )
    out_group.add_argument(
        "-f", "--format",
        dest="output_format",
        choices=["json", "jsonl", "csv"],
        help="Output serialization format [default: inferred from filename or json].",
    )
    out_group.add_argument(
        "--indent",
        dest="indent",
        type=int,
        default=2,
        metavar="INT",
        help="JSON indentation spaces [default: 2].",
    )
    out_group.add_argument(
        "-a", "--append",
        dest="append",
        action="store_true",
        help="Append records to destination file instead of overwriting.",
    )
    out_group.add_argument(
        "--no-metadata",
        dest="no_metadata",
        action="store_true",
        help="Do not include _url, _scraped_at, and _page_number in extracted records.",
    )

    # Network & Politeness
    net_group = parser.add_argument_group("Network & Politeness Options")
    net_group.add_argument(
        "-H", "--header",
        dest="headers",
        action="append",
        metavar="'KEY: VALUE'",
        help="Custom HTTP header (can be specified multiple times).",
    )
    net_group.add_argument(
        "-A", "--user-agent",
        dest="user_agent",
        metavar="STRING",
        help="Custom User-Agent header string.",
    )
    net_group.add_argument(
        "-t", "--timeout",
        dest="timeout",
        type=float,
        metavar="SECONDS",
        help="Request timeout in seconds [default: 15.0].",
    )
    net_group.add_argument(
        "-d", "--delay",
        dest="delay",
        type=float,
        metavar="SECONDS",
        help="Polite delay between consecutive requests in seconds [default: 0.0].",
    )
    net_group.add_argument(
        "--delay-jitter",
        dest="delay_jitter",
        type=float,
        metavar="SECONDS",
        help="Random delay variation in seconds [default: 0.0].",
    )
    net_group.add_argument(
        "-r", "--retries",
        dest="retries",
        type=int,
        metavar="INT",
        help="Maximum retries on transient errors [default: 3].",
    )
    net_group.add_argument(
        "--insecure",
        dest="insecure",
        action="store_true",
        help="Disable SSL certificate verification.",
    )
    net_group.add_argument(
        "--proxy",
        dest="proxy",
        metavar="URL",
        help="HTTP/HTTPS proxy server URL.",
    )

    # General & Diagnostics
    gen_group = parser.add_argument_group("General Options")
    gen_group.add_argument(
        "--state-file",
        dest="state_file",
        metavar="PATH",
        help="Path to progress checkpoint file for resumption.",
    )
    gen_group.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="Fetch and extract first page only, preview sample records without saving.",
    )
    gen_group.add_argument(
        "-v", "--verbose",
        dest="verbose",
        action="store_true",
        help="Enable detailed diagnostic logging to stderr.",
    )
    gen_group.add_argument(
        "-q", "--quiet",
        dest="quiet",
        action="store_true",
        help="Suppress informational stderr logs.",
    )
    gen_group.add_argument(
        "-V", "--version",
        action="version",
        version=f"datascrap v{__version__}",
        help="Show package version and exit.",
    )

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Main CLI entrypoint returning POSIX exit code."""
    global _ACTIVE_SCRAPER
    if argv is None:
        argv = sys.argv[1:]

    # Register SIGINT graceful handler
    try:
        signal.signal(signal.SIGINT, sigint_handler)
    except (ValueError, AttributeError):
        pass

    # Check for empty invocation
    if not argv:
        parser = build_parser()
        parser.print_usage(sys.stderr)
        sys.stderr.write("[datascrap] ERROR [ConfigError]: No target URL or configuration provided.\n")
        sys.stderr.write("[datascrap] HINT: Run 'datascrap --help' to see all supported options.\n")
        return 2

    parser = build_parser()

    try:
        args = parser.parse_args(argv)

        # Ingest configuration file if specified
        raw_config = {}
        if args.config_path:
            raw_config = load_config_file(args.config_path)

        # Ingest URLs from file / stdin
        file_urls: List[str] = []
        if args.urls_file:
            file_urls = load_urls_from_file(args.urls_file)

        # Consolidate target URLs
        combined_urls: List[str] = []
        if args.positional_urls:
            combined_urls.extend(args.positional_urls)
        if args.flag_urls:
            combined_urls.extend(args.flag_urls)
        if file_urls:
            combined_urls.extend(file_urls)

        cli_overrides = {
            "urls": combined_urls,
            "selectors": args.selectors,
            "xpath_selectors": args.xpath_selectors,
            "item_selector": args.item_selector,
            "next_page": args.next_page,
            "page_template": args.page_template,
            "max_pages": args.max_pages,
            "max_items": args.max_items,
            "output_path": args.output_path,
            "output_format": args.output_format,
            "indent": args.indent,
            "append": args.append if args.append else None,
            "no_metadata": args.no_metadata,
            "headers": args.headers,
            "user_agent": args.user_agent,
            "timeout": args.timeout,
            "delay": args.delay,
            "delay_jitter": args.delay_jitter,
            "retries": args.retries,
            "insecure": args.insecure,
            "proxy": args.proxy,
            "state_file": args.state_file,
            "dry_run": args.dry_run,
            "verbose": args.verbose,
            "quiet": args.quiet,
        }

        job_config = build_job_config(raw_config=raw_config, cli_overrides=cli_overrides)
        scraper = Scraper(job_config)
        _ACTIVE_SCRAPER = scraper
        scraper.run()
        return 0

    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 0

    except DataScrapException as exc:
        sys.stderr.write(exc.format_user_message() + "\n")
        return exc.exit_code

    except Exception as exc:
        sys.stderr.write(f"[datascrap] ERROR [UnhandledException]: {exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
