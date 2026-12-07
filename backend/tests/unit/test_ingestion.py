from __future__ import annotations

import pytest

from app.data.ingestion import (
    Limits,
    UploadedFile,
    decode,
    detect_delimiter,
    make_table_names,
    parse_files,
)
from app.errors import FileTooLargeError, InvalidCsvError, TooManyFilesError
from tests.conftest import csv_file


def test_decode_utf8_bom_and_windows_1255() -> None:
    assert decode(b"a,b\n")[1] == "utf-8"
    assert decode("﻿a,b\n".encode())[1] == "utf-8-sig"
    text, enc = decode("שם,עיר\nדנה,חיפה\n".encode("windows-1255"))
    assert enc == "windows-1255"
    assert "דנה" in text


def test_undecodable_file_rejected() -> None:
    with pytest.raises(InvalidCsvError):
        decode(b"a,b\n\x00\x01\x02\x81\x8a\n")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a,b,c\n1,2,3\n", ","),
        ("a;b;c\n1;2,5;3\n", ";"),
        ("a\tb\n1\t2\n", "\t"),
        ("a|b\n1|2\n", "|"),
        ('a,b\n"x, y",2\n', ","),
        ("name\nalpha\nbeta, gamma\n", None),
        ("value\n1\n2\n", None),
    ],
)
def test_detect_delimiter(text: str, expected: str | None) -> None:
    assert detect_delimiter(text) == expected


def test_single_column_csv_loads(load_db) -> None:
    db, parsed = load_db([csv_file("single.csv", "name\nalpha\nbeta, gamma\n")])
    assert parsed[0].delimiter is None
    rows = db.execute_query("SELECT * FROM single", 10, 5).rows
    assert rows == [{"name": "alpha"}, {"name": "beta, gamma"}]


def test_hebrew_semicolon_windows_1255_roundtrip(load_db) -> None:
    text = "מזהה;שם;עיר\n1;דנה כהן;תל אביב\n2;רון;חיפה\n"
    db, parsed = load_db([UploadedFile("לקוחות.csv", text.encode("windows-1255"))])
    table = parsed[0].table_name
    assert table == "table_1"
    assert parsed[0].display_name == "לקוחות.csv"
    rows = db.execute_query(f'SELECT "שם", "עיר" FROM {table} ORDER BY "מזהה"', 10, 5).rows
    assert rows == [{"שם": "דנה כהן", "עיר": "תל אביב"}, {"שם": "רון", "עיר": "חיפה"}]


def test_values_are_never_modified(load_db) -> None:
    text = 'code,note,flag,raw\n007, padded ,NA,"a,b"\n010,,null,x\n'
    db, _ = load_db([csv_file("t.csv", text)])
    rows = db.execute_query("SELECT * FROM t", 10, 5).rows
    assert rows[0] == {"code": "007", "note": " padded ", "flag": "NA", "raw": "a,b"}
    assert rows[1] == {"code": "010", "note": None, "flag": "null", "raw": "x"}
    assert db.table_columns()["t"]["code"] == "VARCHAR"


def test_lossless_type_inference(load_db) -> None:
    text = (
        "i,d,b,dt,ts,ambiguous,comma,big\n"
        '1,1.50,true,2024-01-02,2024-01-02 10:00:00,03/04/2024,"1,5",99999999999999999999\n'
        "-2,2,FALSE,2024-12-31,2024-01-03T11:30,04/05/2024,2,1\n"
    )
    db, _ = load_db([csv_file("types.csv", text)])
    cols = db.table_columns()["types"]
    assert cols["i"] == "BIGINT"
    assert cols["d"].startswith("DECIMAL")
    assert cols["b"] == "BOOLEAN"
    assert cols["dt"] == "DATE"
    assert cols["ts"].startswith("TIMESTAMP")
    assert cols["ambiguous"] == "VARCHAR"
    assert cols["comma"] == "VARCHAR"
    assert cols["big"] == "VARCHAR"  # does not fit BIGINT: kept exact as text
    row = db.execute_query("SELECT d, comma FROM types ORDER BY i DESC", 1, 5).rows[0]
    assert row == {"d": 1.5, "comma": "1,5"}


def test_duplicate_and_blank_headers_are_renamed_and_reported() -> None:
    parsed = parse_files([csv_file("h.csv", "a,a,,b\n1,2,3,4\n")], Limits())
    assert list(parsed[0].frame.columns) == ["a", "a_2", "column_3", "b"]
    kinds = {f.kind for f in parsed[0].findings}
    assert kinds == {"renamed_column"}


def test_table_names_are_sanitized_and_unique() -> None:
    names = make_table_names(
        ["Sales 2024.csv", "sales_2024.csv", "123.csv", "select.csv", "לקוחות.csv"]
    )
    assert names == ["sales_2024", "sales_2024_2", "table_3", "t_select", "table_5"]


@pytest.mark.parametrize(
    ("files", "error"),
    [
        ([], TooManyFilesError),
        ([csv_file(f"f{i}.csv", "a\n1\n") for i in range(6)], TooManyFilesError),
        ([csv_file("x.txt", "a\n1\n")], InvalidCsvError),
        ([csv_file("a.csv", "a\n1\n"), csv_file("A.CSV", "a\n1\n")], InvalidCsvError),
        ([csv_file("empty.csv", "")], InvalidCsvError),
        ([csv_file("ragged.csv", "a,b\n1,2\n1,2,3,4\n")], InvalidCsvError),
    ],
)
def test_upload_validation(files: list[UploadedFile], error: type[Exception]) -> None:
    with pytest.raises(error):
        parse_files(files, Limits())


def test_size_and_shape_limits() -> None:
    with pytest.raises(FileTooLargeError):
        parse_files([csv_file("big.csv", "a\n" + "1\n" * 100)], Limits(max_file_bytes=50))
    with pytest.raises(InvalidCsvError):
        parse_files(
            [csv_file("wide.csv", ",".join(f"c{i}" for i in range(5)) + "\n")],
            Limits(max_columns=3),
        )
    with pytest.raises(InvalidCsvError):
        parse_files([csv_file("long.csv", "a\n1\n2\n3\n")], Limits(max_rows=2))


def test_failed_file_fails_whole_upload_with_details() -> None:
    with pytest.raises(InvalidCsvError) as info:
        parse_files([csv_file("ok.csv", "a\n1\n"), csv_file("bad.csv", "")], Limits())
    assert info.value.details == [{"file": "bad.csv", "message": "'bad.csv' is empty."}]
