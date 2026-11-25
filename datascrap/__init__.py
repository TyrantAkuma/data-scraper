"""
datascrap - Production-Ready General-Purpose Command-Line Web Data Scraper

Public API:
    - Scraper: Main orchestration class for scraping pipelines
    - scrape_url: Quick function for extracting structured data from a single URL
    - ScraperJobConfig: Dataclass specifying scrape job parameters
    - FieldSpec: Dataclass specifying single field extraction rules
    - DataScrapException, ConfigError, NetworkError, ExtractionError, ExportError: Typed exception hierarchy
"""

from datascrap.cli import __version__
from datascrap.engine import Scraper, scrape_url
from datascrap.exceptions import (
    ConfigError,
    DataScrapException,
    ExportError,
    ExtractionError,
    NetworkError,
)
from datascrap.models import FieldSpec, ScrapedRecord, ScrapeResult, ScraperJobConfig

__all__ = [
    "__version__",
    "Scraper",
    "scrape_url",
    "ScraperJobConfig",
    "FieldSpec",
    "ScrapedRecord",
    "ScrapeResult",
    "DataScrapException",
    "ConfigError",
    "NetworkError",
    "ExtractionError",
    "ExportError",
]
