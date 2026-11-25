"""Hybrid HTML Extractor supporting CSS selectors, XPath 1.0, attribute directives, and type coercion."""

from datetime import datetime, timezone
import json
import re
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag
import lxml.html

from datascrap.exceptions import ExtractionError
from datascrap.models import FieldSpec, ScraperJobConfig


DIRECTIVE_REGEX = re.compile(r"::(text|raw_text|html|inner_html|outer_html|attr\(([^)]+)\))$")


def parse_selector_and_directive(selector: str) -> Tuple[str, Optional[str], Optional[str]]:
    """
    Parses a selector string into (base_selector, directive_type, attr_name).
    Examples:
        'h1::text' -> ('h1', 'text', None)
        'a::attr(href)' -> ('a', 'attr', 'href')
        'div::html' -> ('div', 'html', None)
        '//a/@href' -> ('//a/@href', None, None)
    """
    selector = selector.strip()
    match = DIRECTIVE_REGEX.search(selector)
    if match:
        base_sel = selector[:match.start()].strip()
        full_dir = match.group(1)
        if full_dir.startswith("attr(") and full_dir.endswith(")"):
            attr_name = full_dir[5:-1].strip()
            return base_sel, "attr", attr_name
        return base_sel, full_dir, None
    return selector, None, None


def is_xpath(selector: str) -> bool:
    """Determine if a selector expression is XPath 1.0."""
    sel = selector.strip()
    return (
        sel.startswith("/")
        or sel.startswith("./")
        or sel.startswith(".//")
        or sel.startswith("(")
        or "/text()" in sel
        or "/@" in sel
        or "//" in sel
    )


class Extractor:
    """HTML Data Extractor with dual CSS/XPath engines, regex filters, and type coercion."""

    def __init__(
        self,
        item_selector: Optional[str] = None,
        fields: Optional[Dict[str, FieldSpec]] = None,
        include_metadata: bool = True,
    ):
        self.item_selector = item_selector.strip() if item_selector else None
        self.fields = fields or {}
        self.include_metadata = include_metadata

    def extract(
        self,
        html: str,
        base_url: str = "",
        page_number: int = 1,
    ) -> List[Dict[str, Any]]:
        """
        Extract records from an HTML string.

        Args:
            html: Raw HTML document string.
            base_url: Source page URL (used for relative link resolution).
            page_number: Pagination page number for metadata injection.

        Returns:
            List of extracted item dictionaries.
        """
        if not html:
            return []

        # Determine effective base URL (honoring <base href="..."> if present)
        effective_base_url = self._extract_base_href(html, base_url)

        # Parse with BeautifulSoup for CSS and lxml for XPath
        soup = BeautifulSoup(html, "html.parser")
        try:
            lxml_tree = lxml.html.fromstring(html)
        except Exception:
            # Fallback for empty or severely broken HTML
            lxml_tree = lxml.html.fromstring("<html><body></body></html>")

        now_iso = datetime.now(timezone.utc).isoformat()

        if self.item_selector:
            records = self._extract_container_items(
                soup, lxml_tree, effective_base_url
            )
        else:
            record = self._extract_single_item(
                soup, lxml_tree, effective_base_url
            )
            records = [record] if record else []

        # Metadata injection
        if self.include_metadata:
            for rec in records:
                rec["_url"] = base_url
                rec["_scraped_at"] = now_iso
                rec["_page_number"] = page_number

        return records

    def _extract_base_href(self, html: str, default_url: str) -> str:
        """Find <base href="..."> if defined, else use default_url."""
        match = re.search(r"<base\s+[^>]*href=[\"']([^\"']+)[\"']", html, re.IGNORECASE)
        if match:
            return urljoin(default_url, match.group(1))
        return default_url

    def _extract_container_items(
        self,
        soup: BeautifulSoup,
        lxml_tree: Any,
        base_url: str,
    ) -> List[Dict[str, Any]]:
        """Extract repeating items matching self.item_selector."""
        item_sel = self.item_selector
        assert item_sel is not None

        use_xpath = is_xpath(item_sel)
        results: List[Dict[str, Any]] = []

        if use_xpath:
            try:
                containers = lxml_tree.xpath(item_sel)
            except Exception as e:
                raise ExtractionError(
                    f"Invalid XPath item_selector '{item_sel}': {e}",
                    hint="Check XPath syntax against target HTML DOM.",
                ) from e

            for container in containers:
                if not hasattr(container, "xpath"):
                    continue
                # Convert container to BeautifulSoup fragment for hybrid selector support
                container_html = lxml.html.tostring(container, encoding="unicode")
                container_soup = BeautifulSoup(container_html, "html.parser")
                rec = self._extract_fields_for_node(
                    container_soup, container, base_url
                )
                if rec is not None:
                    results.append(rec)
        else:
            # CSS selector via BeautifulSoup
            base_sel, _, _ = parse_selector_and_directive(item_sel)
            try:
                containers = soup.select(base_sel)
            except Exception as e:
                raise ExtractionError(
                    f"Invalid CSS item_selector '{item_sel}': {e}",
                    hint="Check CSS selector syntax against target HTML DOM.",
                ) from e

            for container in containers:
                container_html = str(container)
                try:
                    c_lxml = lxml.html.fromstring(container_html)
                except Exception:
                    c_lxml = None
                rec = self._extract_fields_for_node(
                    container, c_lxml, base_url
                )
                if rec is not None:
                    results.append(rec)

        return results

    def _extract_single_item(
        self,
        soup: BeautifulSoup,
        lxml_tree: Any,
        base_url: str,
    ) -> Optional[Dict[str, Any]]:
        """Extract a single document-level record."""
        return self._extract_fields_for_node(soup, lxml_tree, base_url)

    def _extract_fields_for_node(
        self,
        bs_node: Any,
        lxml_node: Any,
        base_url: str,
    ) -> Optional[Dict[str, Any]]:
        """Extract all specified fields relative to a container or document node."""
        if not self.fields:
            # If no fields specified, extract default text if container, or return empty dict
            if isinstance(bs_node, Tag):
                return {"text": bs_node.get_text(strip=True)}
            return {}

        item: Dict[str, Any] = {}

        for field_name, field_spec in self.fields.items():
            value = self._extract_single_field(
                field_name, field_spec, bs_node, lxml_node, base_url
            )
            if field_spec.required and (value is None or value == ""):
                # Missing required field skips or errors
                return None
            item[field_name] = value

        return item

    def _extract_single_field(
        self,
        field_name: str,
        spec: FieldSpec,
        bs_node: Any,
        lxml_node: Any,
        base_url: str,
    ) -> Any:
        """Extract, process, and cast a single field."""
        sel = spec.selector
        base_sel, directive, attr_name = parse_selector_and_directive(sel)
        if spec.attribute:
            attr_name = spec.attribute
            if not directive:
                directive = "attr"

        xpath_mode = (
            spec.selector_type == "xpath"
            or (spec.selector_type == "auto" and is_xpath(base_sel))
        )

        raw_values: List[Any] = []

        if xpath_mode and lxml_node is not None:
            raw_values = self._eval_xpath(
                base_sel, directive, attr_name, lxml_node
            )
        else:
            raw_values = self._eval_css(
                base_sel, directive, attr_name, bs_node
            )

        if not raw_values:
            if spec.multiple:
                return []
            return spec.default

        # Process each raw value through regex, URL resolution, and type casting
        processed_values = [
            self._process_value(val, spec, base_url) for val in raw_values
        ]

        if spec.multiple:
            return processed_values
        return processed_values[0]

    def _eval_css(
        self,
        selector: str,
        directive: Optional[str],
        attr_name: Optional[str],
        bs_node: Any,
    ) -> List[Any]:
        """Evaluate CSS selector against BeautifulSoup node."""
        if not selector:
            matched_nodes = [bs_node] if bs_node else []
        else:
            try:
                matched_nodes = bs_node.select(selector) if hasattr(bs_node, "select") else []
            except Exception as e:
                raise ExtractionError(
                    f"CSS selector '{selector}' failed: {e}",
                    hint="Verify CSS selector syntax.",
                ) from e

        results = []
        for node in matched_nodes:
            val = self._extract_value_from_bs_node(node, directive, attr_name)
            if val is not None:
                results.append(val)
        return results

    def _extract_value_from_bs_node(
        self,
        node: Any,
        directive: Optional[str],
        attr_name: Optional[str],
    ) -> Optional[str]:
        """Extract text, HTML, or attribute from a BeautifulSoup element."""
        if node is None:
            return None

        if directive == "text":
            raw = node.get_text(separator=" ", strip=True)
            return re.sub(r"\s+", " ", raw).strip()
        elif directive == "raw_text":
            return node.get_text()
        elif directive in ("html", "inner_html"):
            return "".join(str(c) for c in node.children)
        elif directive == "outer_html":
            return str(node)
        elif directive == "attr" and attr_name:
            attr_val = node.get(attr_name)
            if isinstance(attr_val, list):
                return " ".join(attr_val)
            return attr_val
        elif attr_name:
            attr_val = node.get(attr_name)
            if isinstance(attr_val, list):
                return " ".join(attr_val)
            return attr_val
        else:
            # Default to stripped inner text
            raw = node.get_text(separator=" ", strip=True)
            return re.sub(r"\s+", " ", raw).strip()

    def _eval_xpath(
        self,
        selector: str,
        directive: Optional[str],
        attr_name: Optional[str],
        lxml_node: Any,
    ) -> List[Any]:
        """Evaluate XPath expression against lxml node."""
        # Ensure relative XPath starts with '.' if looking within a container node
        query = selector
        if hasattr(lxml_node, "getparent") and lxml_node.getparent() is not None:
            if query.startswith("//"):
                query = "." + query
            elif query.startswith("/") and not query.startswith("./"):
                query = "." + query

        try:
            raw_matches = lxml_node.xpath(query)
        except Exception as e:
            raise ExtractionError(
                f"XPath expression '{selector}' failed: {e}",
                hint="Verify XPath 1.0 syntax.",
            ) from e

        if not isinstance(raw_matches, list):
            raw_matches = [raw_matches]

        results = []
        for match in raw_matches:
            if isinstance(match, str):
                results.append(match.strip())
            elif hasattr(match, "xpath"):
                # It's an lxml Element
                val = self._extract_value_from_lxml_element(match, directive, attr_name)
                if val is not None:
                    results.append(val)
            else:
                results.append(str(match).strip())
        return results

    def _extract_value_from_lxml_element(
        self,
        elem: Any,
        directive: Optional[str],
        attr_name: Optional[str],
    ) -> Optional[str]:
        """Extract text, HTML, or attribute from an lxml Element."""
        if directive == "text":
            raw = "".join(elem.itertext())
            return re.sub(r"\s+", " ", raw).strip()
        elif directive == "raw_text":
            return "".join(elem.itertext())
        elif directive in ("html", "inner_html"):
            inner = [lxml.html.tostring(child, encoding="unicode") for child in elem]
            return (elem.text or "") + "".join(inner)
        elif directive == "outer_html":
            return lxml.html.tostring(elem, encoding="unicode")
        elif (directive == "attr" and attr_name) or attr_name:
            return elem.get(attr_name)
        else:
            raw = "".join(elem.itertext())
            return re.sub(r"\s+", " ", raw).strip()

    def _process_value(self, raw_value: Any, spec: FieldSpec, base_url: str) -> Any:
        """Apply regex filtering, URL resolution, and type coercion."""
        if raw_value is None:
            return spec.default

        str_val = str(raw_value)
        if spec.strip:
            str_val = str_val.strip()

        # Regex filtering
        if spec.regex:
            match = re.search(spec.regex, str_val)
            if match:
                groups = match.groups()
                if groups:
                    group_idx = min(spec.regex_group, len(groups))
                    str_val = match.group(group_idx)
                else:
                    str_val = match.group(0)
            else:
                return spec.default

        # URL resolution
        is_url_field = (
            spec.type == "url"
            or spec.attribute in ("href", "src")
            or "::attr(href)" in spec.selector
            or "::attr(src)" in spec.selector
        )
        if is_url_field and base_url and str_val:
            str_val = urljoin(base_url, str_val)

        # Type casting
        return self._coerce_type(str_val, spec)

    def _coerce_type(self, val: str, spec: FieldSpec) -> Any:
        """Cast string value to requested data type."""
        t = spec.type.lower()
        if t == "string":
            return val
        elif t == "int":
            try:
                # Remove common separators (commas, currency symbols, spaces)
                cleaned = re.sub(r"[^\d\-+]", "", val)
                return int(cleaned)
            except (ValueError, TypeError):
                return spec.default
        elif t == "float":
            try:
                # Strip currency symbols and letters, keeping digits, dot, minus
                cleaned = re.search(r"[-+]?\d*\.?\d+", val.replace(",", ""))
                if cleaned:
                    return float(cleaned.group(0))
                return spec.default
            except (ValueError, TypeError):
                return spec.default
        elif t == "boolean":
            truthy = {"true", "1", "yes", "in stock", "available", "on"}
            falsy = {"false", "0", "no", "out of stock", "unavailable", "off"}
            lower = val.lower().strip()
            if lower in truthy:
                return True
            if lower in falsy:
                return False
            return bool(val)
        elif t == "json":
            try:
                return json.loads(val)
            except Exception:
                return spec.default
        elif t == "url":
            return val
        return val
