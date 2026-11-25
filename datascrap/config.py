"""Configuration parser, validator, and CLI flag merger for datascrap jobs."""

import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional
import urllib.parse
import yaml

from datascrap.exceptions import ConfigError
from datascrap.models import FieldSpec, ScraperJobConfig


def load_config_file(config_path: str) -> Dict[str, Any]:
    """
    Load a scraping job configuration file (YAML or JSON).

    Raises:
        ConfigError: If the file does not exist or has invalid syntax.
    """
    path = Path(config_path)
    if not path.exists():
        raise ConfigError(
            f"Configuration file not found: '{config_path}'",
            hint="Verify the file path and ensure it exists.",
        )

    try:
        content = path.read_text(encoding="utf-8")
    except OSError as e:
        raise ConfigError(
            f"Cannot read configuration file '{config_path}': {e}",
            hint="Check file read permissions.",
        ) from e

    if not content.strip():
        raise ConfigError(
            f"Configuration file '{config_path}' is empty.",
            hint="Provide a valid YAML or JSON scraper job definition.",
        )

    try:
        # YAML parser handles both YAML and JSON natively
        parsed = yaml.safe_load(content)
        if not isinstance(parsed, dict):
            raise ConfigError(
                f"Configuration in '{config_path}' must be a key-value mapping (dictionary).",
                hint="Wrap configuration settings in a top-level YAML or JSON object.",
            )
        return parsed
    except yaml.YAMLError as e:
        raise ConfigError(
            f"Syntax error in configuration file '{config_path}': {e}",
            hint="Check YAML/JSON indentation and formatting.",
        ) from e


def load_urls_from_file(urls_file_path: str) -> List[str]:
    """
    Read target URLs from a text file or stdin (if path is '-').

    Raises:
        ConfigError: If the file cannot be read.
    """
    urls: List[str] = []
    if urls_file_path == "-":
        lines = sys.stdin.read().splitlines()
    else:
        path = Path(urls_file_path)
        if not path.exists():
            raise ConfigError(
                f"URLs file not found: '{urls_file_path}'",
                hint="Verify file path.",
            )
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError as e:
            raise ConfigError(
                f"Cannot read URLs file '{urls_file_path}': {e}",
                hint="Check file read permissions.",
            ) from e

    for line in lines:
        cleaned = line.strip()
        if cleaned and not cleaned.startswith("#"):
            urls.append(cleaned)
    return urls


def parse_field_spec(field_name: str, raw_def: Any) -> FieldSpec:
    """Parse a field definition from string or dictionary into FieldSpec."""
    if isinstance(raw_def, str):
        return FieldSpec(name=field_name, selector=raw_def)
    elif isinstance(raw_def, dict):
        selector = raw_def.get("selector", "")
        sel_type = raw_def.get("selector_type", "auto")
        attribute = raw_def.get("attribute")
        field_type = raw_def.get("type", "string")
        regex = raw_def.get("regex")
        regex_group = raw_def.get("regex_group", 1)
        default = raw_def.get("default", None)
        multiple = bool(raw_def.get("multiple", False) or raw_def.get("list", False))
        required = bool(raw_def.get("required", False))
        strip = bool(raw_def.get("strip", True))

        if regex:
            try:
                re.compile(regex)
            except re.error as e:
                raise ConfigError(
                    f"Invalid regular expression '{regex}' for field '{field_name}': {e}",
                    hint="Check regex syntax and escape special characters.",
                ) from e

        return FieldSpec(
            name=field_name,
            selector=selector,
            selector_type=sel_type,
            attribute=attribute,
            type=field_type,
            regex=regex,
            regex_group=regex_group,
            default=default,
            multiple=multiple,
            required=required,
            strip=strip,
        )
    else:
        raise ConfigError(
            f"Invalid field definition for '{field_name}'. Expected selector string or mapping, got {type(raw_def).__name__}.",
            hint="Specify field selector as 'selector_string' or a dict with 'selector'.",
        )


def build_job_config(
    raw_config: Optional[Dict[str, Any]] = None,
    cli_overrides: Optional[Dict[str, Any]] = None,
) -> ScraperJobConfig:
    """
    Merge file configuration with CLI arguments and produce a validated ScraperJobConfig.

    Raises:
        ConfigError: If validation fails.
    """
    raw = raw_config or {}
    overrides = cli_overrides or {}

    # Extract target URLs
    urls: List[str] = []
    # 1. From config: start_urls or targets.start_urls or urls
    if "start_urls" in raw:
        urls.extend(raw["start_urls"])
    elif "urls" in raw:
        urls.extend(raw["urls"])
    elif "targets" in raw and isinstance(raw["targets"], dict):
        targets = raw["targets"]
        if "start_urls" in targets:
            urls.extend(targets["start_urls"])
        elif "urls" in targets:
            urls.extend(targets["urls"])

    # 2. From CLI overrides
    if "urls" in overrides and overrides["urls"]:
        urls = list(overrides["urls"])

    # Extract container selector
    item_selector = raw.get("item_selector") or raw.get("container")
    if "extraction" in raw and isinstance(raw["extraction"], dict):
        item_selector = raw["extraction"].get("item_selector", item_selector)
    if "item_selector" in overrides and overrides["item_selector"] is not None:
        item_selector = overrides["item_selector"]

    # Extract fields
    fields: Dict[str, FieldSpec] = {}
    raw_fields = raw.get("fields")
    if "extraction" in raw and isinstance(raw["extraction"], dict):
        raw_fields = raw["extraction"].get("fields", raw_fields)

    if isinstance(raw_fields, list):
        for f in raw_fields:
            if isinstance(f, dict) and "name" in f:
                fields[f["name"]] = parse_field_spec(f["name"], f)
    elif isinstance(raw_fields, dict):
        for name, spec in raw_fields.items():
            fields[name] = parse_field_spec(name, spec)

    # CLI inline selectors (e.g. -s "title=h1" -s "link=a::attr(href)")
    if "selectors" in overrides and overrides["selectors"]:
        for sel_expr in overrides["selectors"]:
            if "=" not in sel_expr:
                raise ConfigError(
                    f"Invalid selector argument '{sel_expr}'. Must be in 'field_name=selector' format.",
                    hint="Example: -s 'title=h1.name' or -s 'link=a::attr(href)'.",
                )
            name, sel = sel_expr.split("=", 1)
            name = name.strip()
            sel = sel.strip()
            fields[name] = FieldSpec(name=name, selector=sel)

    # CLI inline xpath selectors (e.g. --xpath "title=//h1/text()")
    if "xpath_selectors" in overrides and overrides["xpath_selectors"]:
        for sel_expr in overrides["xpath_selectors"]:
            if "=" not in sel_expr:
                raise ConfigError(
                    f"Invalid xpath argument '{sel_expr}'. Must be in 'field_name=xpath' format.",
                    hint="Example: --xpath 'title=//h1/text()'.",
                )
            name, sel = sel_expr.split("=", 1)
            name = name.strip()
            sel = sel.strip()
            fields[name] = FieldSpec(name=name, selector=sel, selector_type="xpath")

    # Pagination
    pag_type = "none"
    pag_selector = None
    page_template = None
    max_pages = 1
    max_items = None
    start_page = 1
    page_step = 1

    if "pagination" in raw and isinstance(raw["pagination"], dict):
        p = raw["pagination"]
        pag_type = p.get("type", "none")
        pag_selector = p.get("selector")
        page_template = p.get("template")
        max_pages = int(p.get("max_pages", 1))
        max_items = p.get("max_items")
        if max_items is not None:
            max_items = int(max_items)
        start_page = int(p.get("start_page", 1))
        page_step = int(p.get("page_step", 1))

    if overrides.get("next_page"):
        pag_type = "link"
        pag_selector = overrides["next_page"]
    if overrides.get("page_template"):
        pag_type = "template"
        page_template = overrides["page_template"]
    if overrides.get("max_pages") is not None:
        max_pages = int(overrides["max_pages"])
    if overrides.get("max_items") is not None:
        max_items = int(overrides["max_items"])

    # Output settings
    out_format = "json"
    out_path = None
    indent = 2
    append = False
    include_metadata = True

    if "output" in raw and isinstance(raw["output"], dict):
        o = raw["output"]
        out_format = o.get("format", "json")
        out_path = o.get("path") or o.get("file")
        indent = int(o.get("indent", 2))
        append = bool(o.get("append", False))
        include_metadata = bool(o.get("include_metadata", True))

    if overrides.get("output_format"):
        out_format = overrides["output_format"]
    if overrides.get("output_path") is not None:
        out_path = overrides["output_path"]
        # Incur format from extension if not explicitly specified
        if not overrides.get("output_format") and out_path:
            ext = Path(out_path).suffix.lower()
            if ext == ".csv":
                out_format = "csv"
            elif ext in (".jsonl", ".ndjson"):
                out_format = "jsonl"
            elif ext == ".json":
                out_format = "json"
    if overrides.get("indent") is not None:
        indent = int(overrides["indent"])
    if overrides.get("append") is not None:
        append = bool(overrides["append"])
    if overrides.get("no_metadata"):
        include_metadata = False

    # Request / Networking settings
    headers: Dict[str, str] = {}
    user_agent = None
    timeout = 15.0
    delay = 0.0
    delay_jitter = 0.0
    retries = 3
    verify_ssl = True
    proxy = None

    req_section = raw.get("request") or raw.get("request_settings") or {}
    if isinstance(req_section, dict):
        if "headers" in req_section and isinstance(req_section["headers"], dict):
            headers.update(req_section["headers"])
        user_agent = req_section.get("user_agent")
        timeout = float(req_section.get("timeout", 15.0))
        delay = float(req_section.get("delay", 0.0))
        delay_jitter = float(req_section.get("delay_jitter", 0.0))
        retries = int(req_section.get("retries", 3))
        verify_ssl = bool(req_section.get("verify_ssl", True))
        proxy = req_section.get("proxy")

    if overrides.get("headers"):
        for h in overrides["headers"]:
            if ":" not in h:
                raise ConfigError(
                    f"Invalid header format '{h}'. Must be 'Header-Name: Value'.",
                    hint="Example: -H 'Accept: text/html'.",
                )
            k, v = h.split(":", 1)
            headers[k.strip()] = v.strip()

    if overrides.get("user_agent"):
        user_agent = overrides["user_agent"]
    if overrides.get("timeout") is not None:
        timeout = float(overrides["timeout"])
    if overrides.get("delay") is not None:
        delay = float(overrides["delay"])
    if overrides.get("delay_jitter") is not None:
        delay_jitter = float(overrides["delay_jitter"])
    if overrides.get("retries") is not None:
        retries = int(overrides["retries"])
    if overrides.get("insecure"):
        verify_ssl = False
    if overrides.get("proxy"):
        proxy = overrides["proxy"]

    # State file & operational modes
    state_file = overrides.get("state_file")
    dry_run = bool(overrides.get("dry_run", False))
    verbose = bool(overrides.get("verbose", False))
    quiet = bool(overrides.get("quiet", False))

    # Pre-flight Validation
    if not urls and not page_template:
        raise ConfigError(
            "No target URL specified.",
            hint="Provide a target URL via argument, --url, --urls-file, or in configuration file.",
        )

    # Normalize URLs (add http:// if scheme missing)
    normalized_urls: List[str] = []
    for u in urls:
        u_str = str(u).strip()
        if not u_str:
            continue
        parsed_url = urllib.parse.urlparse(u_str)
        if not parsed_url.scheme:
            u_str = "http://" + u_str
        normalized_urls.append(u_str)

    if not normalized_urls and not page_template:
        raise ConfigError(
            "All provided URLs are empty or invalid.",
            hint="Check URL inputs.",
        )

    out_format = out_format.lower().strip()
    if out_format in ("ndjson", "jsonlines"):
        out_format = "jsonl"
    if out_format not in ("json", "jsonl", "csv"):
        raise ConfigError(
            f"Invalid output format '{out_format}'. Must be one of: json, jsonl, csv.",
            hint="Pass --format json, --format jsonl, or --format csv.",
        )

    return ScraperJobConfig(
        start_urls=normalized_urls,
        item_selector=item_selector,
        fields=fields,
        pagination_type=pag_type,
        pagination_selector=pag_selector,
        page_template=page_template,
        start_page=start_page,
        page_step=page_step,
        max_pages=max_pages,
        max_items=max_items,
        output_path=out_path,
        output_format=out_format,
        indent=indent,
        timeout=timeout,
        delay=delay,
        delay_jitter=delay_jitter,
        retries=retries,
        headers=headers,
        user_agent=user_agent,
        include_metadata=include_metadata,
        append=append,
        verify_ssl=verify_ssl,
        proxy=proxy,
        state_file=state_file,
        dry_run=dry_run,
        verbose=verbose,
        quiet=quiet,
    )
