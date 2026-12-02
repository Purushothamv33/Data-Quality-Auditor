#!/usr/bin/env python3
"""CSV Data Quality Auditor.

Audits a CSV file for missing values, duplicate records, invalid email
addresses and invalid YYYY-MM-DD dates, writes a JSON quality report and
exports a copy of the data with duplicate rows removed.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# Cell values (compared case-insensitively, after trimming) treated as missing.
MISSING_TOKENS = {"", "na", "n/a", "null"}

EMAIL_PATTERN = re.compile(
    r"[A-Za-z0-9_%+-]+(?:\.[A-Za-z0-9_%+-]+)*"          # local part
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"  # domain labels
    r"[A-Za-z]{2,}"                                      # top-level domain
)
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class AuditError(Exception):
    """A problem that can be explained to the user without a traceback."""


@dataclass
class Dataset:
    """Parsed CSV content. ``line_numbers[i]`` is the file line of ``rows[i]``."""

    header: List[str]
    rows: List[List[str]]
    line_numbers: List[int]


def read_csv(path: Path, delimiter: str = ",") -> Dataset:
    """Read and structurally validate a UTF-8 CSV file.

    Completely blank lines are ignored. Raises ``AuditError`` for unreadable
    or malformed input.
    """
    if not path.exists():
        raise AuditError(f"File not found: {path}")
    if not path.is_file():
        raise AuditError(f"Not a file: {path}")

    header: List[str] = []
    rows: List[List[str]] = []
    line_numbers: List[int] = []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, delimiter=delimiter, strict=True)
            previous_end = 0
            for record in reader:
                start_line = previous_end + 1  # records may span several lines
                previous_end = reader.line_num
                if not record:
                    continue
                if any("\x00" in cell for cell in record):
                    raise AuditError(f"Malformed CSV: NUL byte on line {start_line}")
                if not header:
                    header = [name.strip() for name in record]
                    _validate_header(header)
                    continue
                if len(record) != len(header):
                    raise AuditError(
                        f"Malformed CSV: line {start_line} has {len(record)} "
                        f"fields, expected {len(header)}"
                    )
                rows.append(record)
                line_numbers.append(start_line)
    except UnicodeDecodeError as exc:
        raise AuditError(f"File is not valid UTF-8 text: {path}") from exc
    except csv.Error as exc:
        raise AuditError(f"Malformed CSV near line {reader.line_num}: {exc}") from exc
    except OSError as exc:
        raise AuditError(f"Could not read {path}: {exc.strerror}") from exc

    if not header:
        raise AuditError(f"CSV file is empty: {path}")
    return Dataset(header, rows, line_numbers)


def _validate_header(header: Sequence[str]) -> None:
    """Reject blank or repeated column names."""
    if any(not name for name in header):
        raise AuditError("Malformed CSV: header contains a blank column name")
    lowered = [name.lower() for name in header]
    if len(set(lowered)) != len(lowered):
        raise AuditError("Malformed CSV: header contains duplicate column names")


def is_missing(value: str) -> bool:
    """Return True if a cell should be counted as missing."""
    return value.strip().lower() in MISSING_TOKENS


def is_valid_email(value: str) -> bool:
    """Check the syntax of an email address (not whether the mailbox exists)."""
    value = value.strip()
    return len(value) <= 254 and EMAIL_PATTERN.fullmatch(value) is not None


def is_valid_date(value: str) -> bool:
    """Check for a real calendar date written exactly as YYYY-MM-DD."""
    value = value.strip()
    if DATE_PATTERN.fullmatch(value) is None:
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def count_missing(data: Dataset) -> Dict[str, int]:
    """Count missing cells in every column."""
    return {
        name: sum(is_missing(row[index]) for row in data.rows)
        for index, name in enumerate(data.header)
    }


def find_duplicates(data: Dataset) -> List[Tuple[int, int]]:
    """Return ``(row_index, first_seen_index)`` for each repeated record.

    Records match when every cell is equal after trimming outer whitespace.
    Comparison is case-sensitive.
    """
    first_seen: Dict[Tuple[str, ...], int] = {}
    duplicates = []
    for index, row in enumerate(data.rows):
        key = tuple(cell.strip() for cell in row)
        if key in first_seen:
            duplicates.append((index, first_seen[key]))
        else:
            first_seen[key] = index
    return duplicates


def select_columns(
    header: Sequence[str], requested: Optional[Sequence[str]], keywords: Sequence[str]
) -> List[str]:
    """Resolve which columns to validate.

    Explicitly requested names are matched case-insensitively. Otherwise a
    column is selected when one of its name parts is in ``keywords``
    (``signup_date`` matches ``date``; ``updated_by`` does not).
    """
    if requested:
        lookup = {name.lower(): name for name in header}
        unknown = [name for name in requested if name.strip().lower() not in lookup]
        if unknown:
            raise AuditError(
                f"Unknown column(s): {', '.join(unknown)}. "
                f"Available: {', '.join(header)}"
            )
        return list(dict.fromkeys(lookup[name.strip().lower()] for name in requested))
    return [
        name for name in header
        if set(re.split(r"[^a-z0-9]+", name.lower())) & set(keywords)
    ]


def find_invalid(data: Dataset, columns: Sequence[str], validator) -> List[dict]:
    """List non-missing values in ``columns`` that fail ``validator``."""
    problems = []
    for row, line in zip(data.rows, data.line_numbers):
        for name in columns:
            value = row[data.header.index(name)]
            if not is_missing(value) and not validator(value):
                problems.append({"line": line, "column": name, "value": value})
    return problems


def audit(
    data: Dataset,
    source: str,
    email_columns: Optional[Sequence[str]] = None,
    date_columns: Optional[Sequence[str]] = None,
) -> dict:
    """Run every check and return a JSON-serialisable quality report."""
    emails = select_columns(data.header, email_columns, ("email", "mail"))
    dates = select_columns(data.header, date_columns, ("date", "dob"))
    missing = count_missing(data)
    duplicates = find_duplicates(data)
    bad_emails = find_invalid(data, emails, is_valid_email)
    bad_dates = find_invalid(data, dates, is_valid_date)

    row_count, column_count = len(data.rows), len(data.header)
    cells = row_count * column_count
    total_missing = sum(missing.values())

    return {
        "source_file": source,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": {
            "rows": row_count,
            "columns": column_count,
            "missing_values": total_missing,
            "completeness_percent": (
                round(100 * (cells - total_missing) / cells, 2) if cells else None
            ),
            "duplicate_rows": len(duplicates),
            "rows_after_deduplication": row_count - len(duplicates),
            "invalid_emails": len(bad_emails),
            "invalid_dates": len(bad_dates),
        },
        "columns": data.header,
        "checked_columns": {"email": emails, "date": dates},
        "missing_by_column": {
            name: {
                "count": count,
                "percent": round(100 * count / row_count, 2) if row_count else 0.0,
            }
            for name, count in missing.items()
        },
        "duplicates": [
            {"line": data.line_numbers[i], "duplicate_of_line": data.line_numbers[j]}
            for i, j in duplicates
        ],
        "invalid_emails": bad_emails,
        "invalid_dates": bad_dates,
    }


def remove_duplicates(data: Dataset) -> List[List[str]]:
    """Return rows with repeats removed, keeping first occurrences in order."""
    repeated = {index for index, _ in find_duplicates(data)}
    return [row for index, row in enumerate(data.rows) if index not in repeated]


def check_outputs(source: Path, outputs: Sequence[Path], force: bool) -> None:
    """Refuse outputs that would destroy the input, collide, or overwrite."""
    if len({path.resolve() for path in outputs}) != len(outputs):
        raise AuditError("Report and cleaned CSV must be different files")
    for path in outputs:
        if path.resolve() == source.resolve() or (
            path.exists() and path.samefile(source)
        ):
            raise AuditError(f"Output must not be the input file: {path}")
        if path.is_dir():
            raise AuditError(f"Output path is a directory: {path}")
        if path.exists() and not force:
            raise AuditError(f"Output already exists: {path} (use --force to replace)")


def write_report(report: dict, path: Path) -> None:
    """Save the report as indented UTF-8 JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def write_csv(
    header: Sequence[str], rows: Sequence[Sequence[str]], path: Path, delimiter: str = ","
) -> None:
    """Save rows to a UTF-8 CSV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=delimiter)
        writer.writerow(header)
        writer.writerows(rows)


def format_summary(report: dict, max_examples: int = 10) -> str:
    """Build the human-readable terminal summary."""
    summary = report["summary"]
    completeness = summary["completeness_percent"]
    lines = [
        "=" * 56,
        "CSV DATA QUALITY SUMMARY",
        "=" * 56,
        f"File              : {report['source_file']}",
        f"Rows              : {summary['rows']}",
        f"Columns           : {summary['columns']}",
        f"Completeness      : {'n/a' if completeness is None else f'{completeness}%'}",
        f"Missing values    : {summary['missing_values']}",
        f"Duplicate rows    : {summary['duplicate_rows']}",
        f"Invalid emails    : {summary['invalid_emails']}",
        f"Invalid dates     : {summary['invalid_dates']}",
        "",
        "Missing values by column:",
    ]
    width = max(len(name) for name in report["columns"])
    for name, info in report["missing_by_column"].items():
        lines.append(f"  {name:<{width}}  {info['count']:>3}  ({info['percent']}%)")

    sections = (
        ("Duplicate rows", report["duplicates"],
         lambda d: f"line {d['line']} repeats line {d['duplicate_of_line']}"),
        ("Invalid emails", report["invalid_emails"],
         lambda p: f"line {p['line']}, {p['column']}: {p['value']!r}"),
        ("Invalid dates", report["invalid_dates"],
         lambda p: f"line {p['line']}, {p['column']}: {p['value']!r}"),
    )
    for title, items, describe in sections:
        if items:
            lines += ["", f"{title}:"]
            lines += [f"  - {describe(item)}" for item in items[:max_examples]]
            if len(items) > max_examples:
                lines.append(f"  ... {len(items) - max_examples} more in the JSON report")

    for kind, columns in report["checked_columns"].items():
        if not columns:
            lines += ["", f"Note: no {kind} column detected; use --{kind}-columns."]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    """Define the command-line interface."""
    parser = argparse.ArgumentParser(description="Audit the data quality of a CSV file.")
    parser.add_argument("input", type=Path, help="CSV file to audit")
    parser.add_argument("--report", type=Path,
                        help="JSON report path (default: output/<name>_report.json)")
    parser.add_argument("--cleaned", type=Path,
                        help="cleaned CSV path (default: output/<name>_cleaned.csv)")
    parser.add_argument("--email-columns", nargs="+", metavar="COL",
                        help="columns to validate as email addresses")
    parser.add_argument("--date-columns", nargs="+", metavar="COL",
                        help="columns to validate as YYYY-MM-DD dates")
    parser.add_argument("--delimiter", default=",", help="field delimiter (default: ,)")
    parser.add_argument("--force", action="store_true",
                        help="replace existing output files")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the command-line program. Returns 0 on success, 1 on failure."""
    args = build_parser().parse_args(argv)
    report_path = args.report or Path("output") / f"{args.input.stem}_report.json"
    cleaned_path = args.cleaned or Path("output") / f"{args.input.stem}_cleaned.csv"
    try:
        if len(args.delimiter) != 1 or args.delimiter in '\r\n"':
            raise AuditError("Delimiter must be a single character (not a quote or newline)")
        data = read_csv(args.input, args.delimiter)
        report = audit(data, str(args.input), args.email_columns, args.date_columns)
        check_outputs(args.input, (report_path, cleaned_path), args.force)
        write_report(report, report_path)
        write_csv(data.header, remove_duplicates(data), cleaned_path, args.delimiter)
    except AuditError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Error: could not write output: {exc}", file=sys.stderr)
        return 1

    print(format_summary(report))
    print(f"\nJSON report : {report_path}")
    print(f"Cleaned CSV : {cleaned_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
