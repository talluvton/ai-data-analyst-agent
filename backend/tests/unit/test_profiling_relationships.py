from __future__ import annotations

import json

import pytest

from app.data.profiling import profile_findings, profile_table
from app.data.relationships import (
    build_relationship,
    detect_relationships,
    orphan_findings,
    validate_relationship,
)
from app.errors import InvalidRelationshipError
from tests.conftest import GROUND_TRUTH, csv_file, ecommerce_files


def _profiles(db, parsed):
    schema = db.table_columns()
    profiles = [profile_table(db, p, schema[p.table_name], p.findings) for p in parsed]
    return profiles, schema


def test_profile_counts_types_missing_and_duplicates(load_db) -> None:
    text = "id,city,amount,code\n1,A,10,007\n2,,20,008\n2,,20,008\n3,B,,009\n"
    db, parsed = load_db([csv_file("t.csv", text)])
    profiles, _ = _profiles(db, parsed)
    p = profiles[0]
    assert (p.row_count, p.column_count, p.duplicate_row_count) == (4, 4, 1)
    cols = {c.name: c for c in p.columns}
    assert cols["city"].missing_count == 2 and cols["city"].missing_pct == 50.0
    assert cols["amount"].mean == pytest.approx(50 / 3)
    assert cols["id"].semantic_type == "identifier"
    assert cols["amount"].semantic_type == "numeric"
    assert len(p.sample_rows) == 4
    kinds = {f.kind for f in profile_findings(profiles)}
    assert {"duplicate_rows", "missing_values"} <= kinds


def test_fixture_relationships_detected_with_verified_cardinality(load_db) -> None:
    db, parsed = load_db(ecommerce_files())
    profiles, schema = _profiles(db, parsed)
    rels = detect_relationships(db, profiles, schema)
    found = {(r.from_table, r.from_column, r.to_table, r.to_column): r for r in rels}
    expected = {
        ("orders", "customer_id", "customers", "customer_id"),
        ("order_items", "order_id", "orders", "order_id"),
        ("order_items", "product_id", "products", "product_id"),
    }
    assert expected <= set(found)
    for key in expected:
        assert found[key].cardinality == "1:N"
        assert found[key].status == "suggested"
    items_products = found[("order_items", "product_id", "products", "product_id")]
    assert items_products.evidence.orphan_count == 15
    assert orphan_findings(rels)


def test_near_unique_key_is_not_treated_as_unique(load_db) -> None:
    # Parent has 1000 distinct keys + 1 duplicate: 99.9 % unique, but NOT unique.
    parent = "pid\n" + "\n".join(str(i) for i in range(1000)) + "\n7\n"
    child = "pid,v\n" + "\n".join(f"{i % 1000},{i}" for i in range(2000)) + "\n"
    db, _ = load_db([csv_file("parent.csv", parent), csv_file("child.csv", child)])
    schema = db.table_columns()
    rel = build_relationship(
        db, schema, "child", "pid", "parent", "pid", origin="manual", status="confirmed"
    )
    assert rel.evidence.parent_uniqueness_pct > 99.8
    assert rel.evidence.parent_duplicate_keys == 1
    assert rel.cardinality == "N:M"


@pytest.mark.parametrize(("values", "cardinality"), [("k\n1\n2\n", "1:1"), ("k\n1\n1\n", "N:M")])
def test_cardinality_is_verified_separately_from_confidence(
    load_db, values: str, cardinality: str
) -> None:
    db, _ = load_db([csv_file("a.csv", values), csv_file("b.csv", values)])
    rel = build_relationship(
        db, db.table_columns(), "a", "k", "b", "k", origin="manual", status="suggested"
    )
    assert rel.confidence > 0.5 and rel.evidence.overlap_pct == 100.0  # a plausible link
    assert rel.cardinality == cardinality  # but cardinality comes from strict uniqueness


def test_no_false_positive_between_unrelated_id_columns(load_db) -> None:
    db, parsed = load_db(
        [
            csv_file(
                "users.csv", "id,name\n" + "\n".join(f"{i},u{i}" for i in range(1, 50)) + "\n"
            ),
            csv_file(
                "stores.csv", "id,city\n" + "\n".join(f"{i},c{i}" for i in range(1, 50)) + "\n"
            ),
        ]
    )
    profiles, schema = _profiles(db, parsed)
    assert detect_relationships(db, profiles, schema) == []


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("orders", "nope", "customers", "customer_id"), "Unknown column"),
        (("nope", "x", "customers", "customer_id"), "Unknown table"),
        (("orders", "order_id", "orders", "customer_id"), "two different tables"),
        (("orders", "order_date", "customers", "customer_id"), "incompatible types"),
    ],
)
def test_validate_relationship(load_db, args, message) -> None:
    db, _ = load_db(ecommerce_files())
    with pytest.raises(InvalidRelationshipError, match=message):
        validate_relationship(db.table_columns(), *args)


def test_ground_truth_reproduces_through_app_ingestion(load_db) -> None:
    db, _ = load_db(ecommerce_files())
    for q in json.loads(GROUND_TRUTH.read_text(encoding="utf-8")):
        rows = db.execute_query(q["sql"], 100, 30).rows
        if isinstance(q["expected"], list):
            got = [{"key": r["key"], "value": round(float(r["value"]), 4)} for r in rows]
            assert got == q["expected"], q["id"]
        else:
            assert round(float(rows[0]["value"]), 4) == q["expected"], q["id"]


def test_fixture_data_contains_intended_quality_issues(load_db) -> None:
    db, parsed = load_db(ecommerce_files())
    profiles, schema = _profiles(db, parsed)
    assert schema["customers"]["customer_code"] == "VARCHAR"  # leading zeros preserved
    assert schema["orders"]["discount"] == "VARCHAR"  # mixed decimal formats kept as text
    assert {"leading_zeros", "decimal_comma"} <= {f.kind for p in parsed for f in p.findings}
    assert next(p for p in profiles if p.table_name == "order_items").duplicate_row_count == 8
