#!/usr/bin/env python3
"""Profile CSV structure and basic data quality using the Python standard library."""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable, TextIO

NULLS = {"", "na", "n/a", "null", "none", "nan"}
BOOLS = {"true", "false", "yes", "no", "y", "n"}
DELIMITERS = ",;\t|"
INTEGER = re.compile(r"^[+-]?\d+$")


class CSVProfileError(ValueError):
    """Raised when a CSV file cannot be profiled safely."""


class ReplayLines:
    """Replay a sample read from a non-seekable stream before its remainder."""
    def __init__(self, prefix: str, stream: TextIO):
        split = max(prefix.rfind("\n"), prefix.rfind("\r"))
        self.prefix = io.StringIO(prefix[:split + 1] if split >= 0 else "")
        self.tail = prefix[split + 1:] if split >= 0 else prefix
        self.stream = stream

    def __iter__(self):
        return self

    def __next__(self):
        line = self.prefix.readline()
        if line:
            return line
        if self.tail:
            line, self.tail = self.tail + self.stream.readline(), ""
            if line:
                return line
        line = self.stream.readline()
        if not line:
            raise StopIteration
        return line


def detect_delimiter(stream: TextIO):
    sample = stream.read(8192)
    try:
        stream.seek(0)
        replay = stream
    except (AttributeError, OSError):
        replay = ReplayLines(sample, stream)
    try:
        return replay, csv.Sniffer().sniff(sample, delimiters=DELIMITERS).delimiter
    except csv.Error:
        best = None
        for delimiter in DELIMITERS:
            try:
                rows = [row for row in csv.reader(io.StringIO(sample), delimiter=delimiter) if row]
            except csv.Error:
                continue
            widths = [len(row) for row in rows if len(row) > 1]
            if widths:
                counts = collections.Counter(widths)
                score = (max(counts.values()) / len(widths), sum(widths), len(widths))
                if best is None or score > best[0]:
                    best = (score, delimiter)
        return replay, best[1] if best else ","


def classify(value: str) -> str:
    text = value.strip()
    lowered = text.casefold()
    if lowered in BOOLS:
        return "boolean"
    if INTEGER.fullmatch(text):
        return "integer"
    try:
        if Decimal(text).is_finite():
            return "decimal"
    except InvalidOperation:
        pass
    if "T" in text or (" " in text and ":" in text):
        try:
            datetime.fromisoformat(text.replace("Z", "+00:00"))
            return "datetime"
        except ValueError:
            pass
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            datetime.strptime(text, fmt)
            return "date"
        except ValueError:
            continue
    return "text"


def decimal_text(value: Decimal) -> str:
    if value == value.to_integral_value():
        return format(value.quantize(Decimal("1")), "f")
    return format(value.normalize(), "f")


@dataclass
class ColumnStats:
    nulls: set[str]
    sample_size: int
    non_empty: int = 0
    missing: int = 0
    distinct: set[str] = field(default_factory=set)
    samples: list[str] = field(default_factory=list)
    types: set[str] = field(default_factory=set)
    numeric_count: int = 0
    total: Decimal = Decimal("0")
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    dates: list[date] = field(default_factory=list)

    def add(self, value: str):
        clean = value.strip()
        if clean.casefold() in self.nulls:
            self.missing += 1
            return
        self.non_empty += 1
        self.distinct.add(value)
        if len(self.samples) < self.sample_size and value not in self.samples:
            self.samples.append(value)
        kind = classify(value)
        self.types.add(kind)
        if kind in {"integer", "decimal"}:
            number = Decimal(clean)
            self.numeric_count += 1
            self.total += number
            self.minimum = number if self.minimum is None else min(self.minimum, number)
            self.maximum = number if self.maximum is None else max(self.maximum, number)
        elif kind == "date":
            for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y"):
                try:
                    self.dates.append(datetime.strptime(clean, fmt).date())
                    break
                except ValueError:
                    continue

    def result(self, name: str, rows: int):
        if not self.types:
            kind = "empty"
        elif self.types <= {"integer"}:
            kind = "integer"
        elif self.types <= {"integer", "decimal"}:
            kind = "decimal" if "decimal" in self.types else "integer"
        elif len(self.types) == 1:
            kind = next(iter(self.types))
        else:
            kind = "text"
        result = {
            "name": name, "data_type": kind, "non_empty": self.non_empty,
            "missing": self.missing,
            "missing_percent": round(self.missing / rows * 100, 2) if rows else 0.0,
            "distinct": len(self.distinct), "samples": self.samples,
        }
        if kind in {"integer", "decimal"} and self.numeric_count == self.non_empty and self.numeric_count:
            result.update(min=decimal_text(self.minimum), max=decimal_text(self.maximum),
                          mean=decimal_text(self.total / self.numeric_count))
        elif kind == "date" and self.dates:
            result.update(min=min(self.dates).isoformat(), max=max(self.dates).isoformat())
        return result


def profile_csv(stream: TextIO, *, file_name="<stream>", delimiter="auto",
                null_values: Iterable[str] = NULLS, sample_size=5,
                check_duplicates=True):
    if sample_size < 0:
        raise CSVProfileError("sample_size must be zero or greater")
    nulls = {item.strip().casefold() for item in null_values}
    if delimiter == "auto":
        stream, delimiter = detect_delimiter(stream)
    elif len(delimiter) != 1:
        raise CSVProfileError("delimiter must be a single character or 'auto'")

    reader = csv.reader(stream, delimiter=delimiter)
    try:
        headers = next(reader)
    except StopIteration as exc:
        raise CSVProfileError("CSV file is empty; a header row is required") from exc
    if headers:
        headers[0] = headers[0].lstrip("\ufeff")
    if not headers or any(not header.strip() for header in headers):
        raise CSVProfileError("CSV headers must not be empty")
    normalized = [header.strip().casefold() for header in headers]
    duplicates = [name for name, count in collections.Counter(normalized).items() if count > 1]
    if duplicates:
        raise CSVProfileError("CSV contains duplicate column names: " + ", ".join(sorted(duplicates)))

    columns = [ColumnStats(nulls, sample_size) for _ in headers]
    rows = short_rows = extra_rows = extra_fields = duplicate_rows = 0
    seen: set[bytes] = set()
    try:
        for row in reader:
            if not row:
                continue
            rows += 1
            if check_duplicates:
                digest = hashlib.sha256(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()).digest()
                if digest in seen:
                    duplicate_rows += 1
                else:
                    seen.add(digest)
            if len(row) < len(headers):
                short_rows += 1
                row += [""] * (len(headers) - len(row))
            elif len(row) > len(headers):
                extra_rows += 1
                extra_fields += len(row) - len(headers)
            for index, stats in enumerate(columns):
                stats.add(row[index] if index < len(headers) else "")
    except csv.Error as exc:
        raise CSVProfileError(f"CSV parse error near line {reader.line_num}: {exc}") from exc

    return {
        "file": file_name, "delimiter": "\\t" if delimiter == "\t" else delimiter,
        "rows": rows, "columns_count": len(headers),
        "malformed_rows": short_rows + extra_rows,
        "rows_with_missing_fields": short_rows, "rows_with_extra_fields": extra_rows,
        "extra_fields": extra_fields,
        "duplicate_rows": duplicate_rows if check_duplicates else None,
        "columns": [stats.result(name, rows) for name, stats in zip(headers, columns)],
    }


def render_table(profile):
    duplicate_rows = profile["duplicate_rows"]
    duplicate_label = "not checked" if duplicate_rows is None else str(duplicate_rows)
    lines = [f"CSV profile: {profile['file']}",
             f"Rows: {profile['rows']} | Columns: {profile['columns_count']} | Malformed rows: {profile['malformed_rows']} | Duplicate rows: {duplicate_label}",
             "", f"{'COLUMN':<24} {'TYPE':<10} {'MISSING':>9} {'DISTINCT':>9}  SAMPLES", "-" * 90]
    for col in profile["columns"]:
        name = col["name"][:21] + "..." if len(col["name"]) > 24 else col["name"]
        samples = ", ".join(value.replace("\n", "\\n") for value in col["samples"])
        samples = samples[:35] + "..." if len(samples) > 38 else samples
        missing = f"{col['missing']} ({col['missing_percent']}%)"
        lines.append(f"{name:<24} {col['data_type']:<10} {missing:>9} {col['distinct']:>9}  {samples}")
        if "min" in col:
            lines.append(f"  range: {col['min']} to {col['max']} | mean: {col['mean']}")
    if profile["malformed_rows"]:
        lines += ["", f"Rows with missing fields: {profile['rows_with_missing_fields']}",
                  f"Rows with extra fields: {profile['rows_with_extra_fields']} ({profile['extra_fields']} extra field(s))"]
    return "\n".join(lines) + "\n"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Profile CSV structure and basic data quality.")
    parser.add_argument("input", nargs="?", default="-", help="CSV file, or '-' for stdin (default).")
    parser.add_argument("--delimiter", default="auto", help="One-character delimiter or 'auto'.")
    parser.add_argument("--encoding", default="utf-8-sig", help="Input encoding (default: utf-8-sig).")
    parser.add_argument("--format", choices=("table", "json"), default="table")
    parser.add_argument("--output", help="Write the report to a file instead of stdout.")
    parser.add_argument("--null-value", action="append", default=[], help="Additional missing-value marker; repeatable.")
    parser.add_argument("--skip-duplicate-check", action="store_true", help="Disable duplicate detection to reduce memory use.")
    parser.add_argument("--sample-size", type=int, default=5, help="Distinct samples per column (default: 5).")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    nulls = NULLS | {value.casefold() for value in args.null_value}
    if args.input == "-":
        stream, close_stream, file_name = sys.stdin, False, "<stdin>"
    else:
        try:
            stream = open(args.input, "r", encoding=args.encoding, newline="")
        except (OSError, LookupError) as exc:
            print(f"Error: cannot open input file: {exc}", file=sys.stderr)
            return 2
        close_stream, file_name = True, Path(args.input).name
    try:
        profile = profile_csv(stream, file_name=file_name, delimiter=args.delimiter,
                             null_values=nulls, sample_size=args.sample_size,
                             check_duplicates=not args.skip_duplicate_check)
    except (CSVProfileError, csv.Error, UnicodeError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    finally:
        if close_stream:
            stream.close()
    report = json.dumps(profile, ensure_ascii=False, indent=2) + "\n" if args.format == "json" else render_table(profile)
    if args.output:
        if args.input != "-" and Path(args.input).resolve() == Path(args.output).resolve():
            print("Error: output path must not overwrite the input file.", file=sys.stderr)
            return 2
        try:
            Path(args.output).write_text(report, encoding="utf-8")
        except OSError as exc:
            print(f"Error: cannot write report: {exc}", file=sys.stderr)
            return 2
        print(f"Report written to {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
