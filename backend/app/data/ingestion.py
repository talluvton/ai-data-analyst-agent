"""CSV ingestion: strict decoding, delimiter sniffing, text-first reading and lossless typing.

Integrity rules (requirements FR-2): values are never trimmed, cleaned, deduplicated or imputed.
Only empty cells become NULL. A column gets a non-text type only if every non-empty value converts
without loss; otherwise it stays VARCHAR and a finding explains why.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import PurePath

import pandas as pd

from app.errors import FileTooLargeError, InvalidCsvError, TooManyFilesError
from app.models.workspace import Encoding, QualityFinding

log = logging.getLogger(__name__)

CANDIDATE_DELIMITERS = [",", ";", "\t", "|"]
SNIFF_BYTES = 64 * 1024
# Used as the "separator" for single-column files; must not occur in the text.
_NO_DELIMITER_SENTINELS = ["\x1f", "\x1e", "\x1d"]
_SQL_RESERVED = {
    "select",
    "from",
    "where",
    "group",
    "order",
    "by",
    "table",
    "join",
    "limit",
    "union",
    "with",
    "as",
    "on",
    "and",
    "or",
    "not",
    "null",
    "in",
    "is",
    "case",
    "when",
    "then",
    "else",
    "end",
}


@dataclass
class UploadedFile:
    name: str
    data: bytes


@dataclass
class Limits:
    max_files: int = 5
    max_file_bytes: int = 50 * 1024 * 1024
    max_total_bytes: int = 200 * 1024 * 1024
    max_columns: int = 200
    max_rows: int = 2_000_000


@dataclass
class ParsedCsv:
    display_name: str
    table_name: str
    encoding: Encoding
    delimiter: str | None
    frame: pd.DataFrame
    findings: list[QualityFinding] = field(default_factory=list)


# --------------------------------------------------------------------------- validation


def validate_files(files: list[UploadedFile], limits: Limits) -> None:
    if not files:
        raise TooManyFilesError("Upload at least one CSV file.")
    if len(files) > limits.max_files:
        raise TooManyFilesError(f"Upload at most {limits.max_files} CSV files per workspace.")
    names = [f.name for f in files]
    errors: list[dict[str, str | None]] = []
    for f in files:
        if PurePath(f.name).suffix.lower() != ".csv":
            errors.append({"file": f.name, "message": "Only .csv files are supported."})
        if len(f.data) > limits.max_file_bytes:
            raise FileTooLargeError(
                f"'{f.name}' is larger than {limits.max_file_bytes // (1024 * 1024)} MB."
            )
    if len({n.lower() for n in names}) != len(names):
        errors.append({"file": None, "message": "File names must be unique."})
    if sum(len(f.data) for f in files) > limits.max_total_bytes:
        raise FileTooLargeError(
            f"The files together exceed {limits.max_total_bytes // (1024 * 1024)} MB."
        )
    if errors:
        raise InvalidCsvError("Some files could not be accepted.", details=errors)


# --------------------------------------------------------------------------- decoding


def decode(data: bytes) -> tuple[str, Encoding]:
    """Strict decoding: UTF-8 with BOM, UTF-8, then Windows-1255. Never lossy."""
    if data.startswith(b"\xef\xbb\xbf"):
        try:
            return data.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError as exc:
            raise InvalidCsvError("The file has a UTF-8 BOM but is not valid UTF-8.") from exc
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        text = data.decode("windows-1255")
    except UnicodeDecodeError as exc:
        raise InvalidCsvError(
            "Unsupported text encoding. Save the file as UTF-8 or Windows-1255 (Hebrew)."
        ) from exc
    if any(unicodedata.category(ch) == "Cc" and ch not in "\r\n\t" for ch in text):
        raise InvalidCsvError("The file contains binary or control characters.")
    return text, "windows-1255"


# --------------------------------------------------------------------------- delimiter


def _field_counts(sample: str, delimiter: str) -> list[int]:
    reader = csv.reader(io.StringIO(sample), delimiter=delimiter, quotechar='"')
    counts = []
    try:
        for i, row in enumerate(reader):
            if row:
                counts.append(len(row))
            if i >= 50:
                break
    except csv.Error:
        return []
    return counts


def detect_delimiter(text: str) -> str | None:
    """Return the delimiter, or None for a single-column file."""
    sample = text[:SNIFF_BYTES]
    # Drop a possibly truncated last line from the sample.
    if len(text) > SNIFF_BYTES and "\n" in sample:
        sample = sample[: sample.rfind("\n")]
    try:
        sniffed = csv.Sniffer().sniff(sample, delimiters="".join(CANDIDATE_DELIMITERS))
        counts = _field_counts(sample, sniffed.delimiter)
        if counts and counts[0] >= 2 and all(c == counts[0] for c in counts):
            return sniffed.delimiter
    except csv.Error:
        pass
    candidates: list[tuple[float, int, str]] = []
    for delim in CANDIDATE_DELIMITERS:
        counts = _field_counts(sample, delim)
        if not counts or counts[0] < 2:
            continue
        consistency = sum(1 for c in counts if c == counts[0]) / len(counts)
        if consistency >= 0.9:
            candidates.append((consistency, counts[0], delim))
    if candidates:
        return max(candidates)[2]
    # Single-column only if the header itself has no delimiter; otherwise the file is ragged and
    # parsing with the header's delimiter reports the inconsistent rows.
    header_counts = [(_field_counts(sample, d)[:1] or [1])[0] for d in CANDIDATE_DELIMITERS]
    best = max(range(len(CANDIDATE_DELIMITERS)), key=lambda i: header_counts[i])
    return CANDIDATE_DELIMITERS[best] if header_counts[best] >= 2 else None


# --------------------------------------------------------------------------- naming


def make_table_names(display_names: list[str]) -> list[str]:
    names: list[str] = []
    for i, display in enumerate(display_names, start=1):
        stem = PurePath(display).stem.lower()
        slug = re.sub(r"[^a-z0-9]+", "_", stem).strip("_")[:48]
        if not slug or slug[0].isdigit() or slug in _SQL_RESERVED:
            slug = f"table_{i}" if not slug or not re.search(r"[a-z]", slug) else f"t_{slug}"
        base, n = slug, 2
        while slug in names:
            slug = f"{base}_{n}"
            n += 1
        names.append(slug)
    return names


def _normalize_headers(raw: list[str], table: str) -> tuple[list[str], list[QualityFinding]]:
    headers: list[str] = []
    findings: list[QualityFinding] = []
    seen: set[str] = set()
    for i, original in enumerate(raw, start=1):
        name = original if original != "" else f"column_{i}"
        base, n = name, 2
        while name.lower() in seen:
            name = f"{base}_{n}"
            n += 1
        if name != original:
            findings.append(
                QualityFinding(
                    severity="info",
                    table=table,
                    column=name,
                    kind="renamed_column",
                    message=(
                        f"Column {i} had a blank header and was named '{name}'."
                        if original == ""
                        else f"Duplicate column header '{original}' was renamed to '{name}'."
                    ),
                )
            )
        seen.add(name.lower())
        headers.append(name)
    return headers, findings


# --------------------------------------------------------------------------- parsing


def parse_csv(file: UploadedFile, table_name: str, limits: Limits) -> ParsedCsv:
    if not file.data.strip():
        raise InvalidCsvError(f"'{file.name}' is empty.")
    text, encoding = decode(file.data)
    if text.startswith("﻿"):
        text = text[1:]
    delimiter = detect_delimiter(text)
    sep = delimiter
    if sep is None:
        sep = next((s for s in _NO_DELIMITER_SENTINELS if s not in text), None)
        if sep is None:
            raise InvalidCsvError(f"'{file.name}' could not be parsed as CSV.")
    try:
        raw = pd.read_csv(
            io.StringIO(text),
            sep=sep,
            header=None,
            dtype=str,
            keep_default_na=False,
            na_values=[""],
            quotechar='"',
            skip_blank_lines=True,
            engine="c" if len(sep) == 1 else "python",
        )
    except (pd.errors.ParserError, ValueError) as exc:
        log.info("CSV parse failed for a file: %s", type(exc).__name__)
        raise InvalidCsvError(
            f"'{file.name}' could not be parsed: rows have inconsistent numbers of fields."
        ) from exc
    except pd.errors.EmptyDataError as exc:
        raise InvalidCsvError(f"'{file.name}' is empty.") from exc
    if raw.empty:
        raise InvalidCsvError(f"'{file.name}' has no header row.")
    header_values = ["" if pd.isna(v) else str(v) for v in raw.iloc[0].tolist()]
    headers, findings = _normalize_headers(header_values, table_name)
    frame = raw.iloc[1:].reset_index(drop=True)
    frame.columns = headers
    frame = frame.astype(object).where(frame.notna(), None)
    if len(headers) > limits.max_columns:
        raise InvalidCsvError(f"'{file.name}' has more than {limits.max_columns} columns.")
    if len(frame) > limits.max_rows:
        raise InvalidCsvError(f"'{file.name}' has more than {limits.max_rows:,} rows.")
    return ParsedCsv(
        display_name=file.name,
        table_name=table_name,
        encoding=encoding,
        delimiter=delimiter,
        frame=frame,
        findings=findings,
    )


def parse_files(files: list[UploadedFile], limits: Limits) -> list[ParsedCsv]:
    """Validate and parse all files; all-or-nothing with per-file error details."""
    validate_files(files, limits)
    table_names = make_table_names([f.name for f in files])
    parsed, errors = [], []
    for f, table in zip(files, table_names, strict=True):
        try:
            parsed.append(parse_csv(f, table, limits))
        except InvalidCsvError as exc:
            errors.append({"file": f.name, "message": exc.message})
    if errors:
        raise InvalidCsvError("Some files could not be loaded.", details=errors)
    log.info("Parsed %d CSV files", len(parsed))
    return parsed
