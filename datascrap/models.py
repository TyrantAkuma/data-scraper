"""Data models and schemas for datascrap jobs, field specifications, and extraction results."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class FieldSpec:
    """Specification for extracting a single data field from an HTML document or container."""
    selector: str
    name: str = ""
    selector_type: str = "auto"  # "auto", "css", "xpath"
    attribute: Optional[str] = None  # None (or parsed from directive), "text", "raw_text", "html", "outer_html", or attribute name (e.g. "href", "src")
    type: str = "string"  # "string", "int", "float", "boolean", "url", "json"
    regex: Optional[str] = None
    regex_group: int = 1
    default: Any = None
    multiple: bool = False
    required: bool = False
    strip: bool = True


@dataclass
class ScraperJobConfig:
    """Complete specification for a scraping job execution."""
    start_urls: List[str] = field(default_factory=list)
    item_selector: Optional[str] = None
    fields: Dict[str, FieldSpec] = field(default_factory=dict)
    pagination_type: str = "none"  # "none", "link", "template"
    pagination_selector: Optional[str] = None
    page_template: Optional[str] = None
    start_page: int = 1
    page_step: int = 1
    max_pages: int = 1
    max_items: Optional[int] = None
    output_path: Optional[str] = None
    output_format: str = "json"  # "json", "jsonl", "csv"
    indent: int = 2
    timeout: float = 15.0
    delay: float = 0.0
    delay_jitter: float = 0.0
    retries: int = 3
    headers: Dict[str, str] = field(default_factory=dict)
    user_agent: Optional[str] = None
    include_metadata: bool = True
    append: bool = False
    verify_ssl: bool = True
    proxy: Optional[str] = None
    state_file: Optional[str] = None
    dry_run: bool = False
    verbose: bool = False
    quiet: bool = False


@dataclass
class ScrapedRecord:
    """A single scraped structured record."""
    url: str
    data: Dict[str, Any]
    page_number: int = 1


@dataclass
class ScrapeResult:
    """Summary and extracted records for a completed scraper run."""
    records: List[Dict[str, Any]] = field(default_factory=list)
    total_urls: int = 0
    successful_urls: int = 0
    failed_urls: int = 0
    errors: List[str] = field(default_factory=list)
