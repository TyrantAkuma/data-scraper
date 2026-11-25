"""Structured data exporters for JSON, JSON Lines (NDJSON), and RFC 4180 CSV with atomic file writes."""

import csv
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any, Dict, List, Optional, Sequence

from datascrap.exceptions import ExportError


class Exporter:
    """Serializes extracted records to JSON, JSONL, or CSV format with atomic file writes."""

    @classmethod
    def export(
        cls,
        records: List[Dict[str, Any]],
        format: str = "json",
        output_path: Optional[str] = None,
        append: bool = False,
        indent: int = 2,
    ) -> Optional[str]:
        """
        Export records to stdout or a destination file.

        Args:
            records: List of scraped item dictionaries.
            format: "json", "jsonl" / "ndjson", or "csv".
            output_path: File path or None for stdout.
            append: Append to existing output file if True.
            indent: Indentation level for formatted JSON.

        Returns:
            The serialized string if output_path is None, else None.
        """
        fmt = (format or "json").lower().strip()
        if fmt in ("ndjson", "jsonlines"):
            fmt = "jsonl"

        if fmt not in ("json", "jsonl", "csv"):
            raise ExportError(
                f"Unsupported export format '{format}'.",
                hint="Supported formats are: json, jsonl, csv.",
            )

        # Output to stdout if output_path is None or "-"
        if not output_path or output_path == "-":
            serialized = cls._serialize_to_string(records, fmt, indent=indent)
            try:
                sys.stdout.write(serialized)
                if not serialized.endswith("\n"):
                    sys.stdout.write("\n")
                sys.stdout.flush()
            except (BrokenPipeError, IOError):
                pass
            return serialized

        # Output to file
        path = Path(output_path).resolve()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise ExportError(
                f"Cannot create parent directory for '{output_path}': {e}",
                hint="Verify disk write permissions.",
            ) from e

        if append and path.exists() and path.stat().st_size > 0:
            cls._export_append(records, fmt, path, indent=indent)
        else:
            cls._export_atomic(records, fmt, path, indent=indent)

        return None

    @classmethod
    def _serialize_to_string(
        cls, records: List[Dict[str, Any]], fmt: str, indent: int = 2
    ) -> str:
        """Serialize records to an in-memory string representation."""
        if fmt == "json":
            return json.dumps(records, indent=indent, ensure_ascii=False)
        elif fmt == "jsonl":
            lines = [json.dumps(r, ensure_ascii=False) for r in records]
            return "\n".join(lines) + ("\n" if lines else "")
        elif fmt == "csv":
            buffer = io.StringIO()
            cls._write_csv(records, buffer, write_header=True)
            return buffer.getvalue()
        return ""

    @classmethod
    def _export_atomic(
        cls,
        records: List[Dict[str, Any]],
        fmt: str,
        target_path: Path,
        indent: int = 2,
    ) -> None:
        """Write records to a temporary file, then atomically replace destination file."""
        tmp_fd, tmp_file = tempfile.mkstemp(
            dir=target_path.parent,
            prefix=f".tmp_{target_path.name}_",
            text=True,
        )
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8-sig", newline="") as fp:
                if fmt == "json":
                    json.dump(records, fp, indent=indent, ensure_ascii=False)
                elif fmt == "jsonl":
                    for record in records:
                        fp.write(json.dumps(record, ensure_ascii=False) + "\n")
                elif fmt == "csv":
                    cls._write_csv(records, fp, write_header=True)

            # Atomic rename / replace
            os.replace(tmp_file, target_path)
        except OSError as e:
            if os.path.exists(tmp_file):
                try:
                    os.remove(tmp_file)
                except OSError:
                    pass
            raise ExportError(
                f"Failed writing export to '{target_path}': {e}",
                hint="Check disk space and write permissions.",
            ) from e

    @classmethod
    def _export_append(
        cls,
        records: List[Dict[str, Any]],
        fmt: str,
        target_path: Path,
        indent: int = 2,
    ) -> None:
        """Append records to an existing file."""
        try:
            if fmt == "json":
                # For JSON array append, read existing records, merge, and re-write atomically
                existing: List[Dict[str, Any]] = []
                try:
                    with open(target_path, "r", encoding="utf-8-sig") as fp:
                        content = fp.read().strip()
                        if content:
                            existing = json.loads(content)
                            if not isinstance(existing, list):
                                existing = [existing]
                except Exception:
                    existing = []
                merged = existing + records
                cls._export_atomic(merged, "json", target_path, indent=indent)

            elif fmt == "jsonl":
                with open(target_path, "a", encoding="utf-8-sig", newline="") as fp:
                    for record in records:
                        fp.write(json.dumps(record, ensure_ascii=False) + "\n")

            elif fmt == "csv":
                with open(target_path, "a", encoding="utf-8-sig", newline="") as fp:
                    # Append without writing header
                    cls._write_csv(records, fp, write_header=False)

        except OSError as e:
            raise ExportError(
                f"Failed appending to '{target_path}': {e}",
                hint="Verify disk write permissions.",
            ) from e

    @classmethod
    def _write_csv(
        cls,
        records: List[Dict[str, Any]],
        fp: Any,
        write_header: bool = True,
    ) -> None:
        """Write RFC 4180 CSV with dynamic header discovery and nested field flattening."""
        if not records:
            if write_header:
                fp.write("\n")
            return

        # Discover all unique keys across all records in stable order
        discovered_keys: List[str] = []
        for r in records:
            for k in r.keys():
                if k not in discovered_keys:
                    discovered_keys.append(k)

        # Re-order: non-underscore fields first, metadata fields (_*) last
        primary_keys = [k for k in discovered_keys if not k.startswith("_")]
        meta_keys = [k for k in discovered_keys if k.startswith("_")]
        fieldnames = primary_keys + meta_keys

        writer = csv.DictWriter(
            fp,
            fieldnames=fieldnames,
            quoting=csv.QUOTE_MINIMAL,
            lineterminator="\n",
            extrasaction="ignore",
        )

        if write_header:
            writer.writeheader()

        for record in records:
            flattened_row: Dict[str, Any] = {}
            for k in fieldnames:
                val = record.get(k)
                if isinstance(val, (dict, list)):
                    # Flatten nested objects and arrays into JSON strings
                    flattened_row[k] = json.dumps(val, ensure_ascii=False)
                elif val is None:
                    flattened_row[k] = ""
                else:
                    flattened_row[k] = val
            writer.writerow(flattened_row)
