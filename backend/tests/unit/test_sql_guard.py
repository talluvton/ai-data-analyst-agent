from __future__ import annotations

import pytest

from app.data.sql_guard import validate_sql
from app.errors import SqlGuardError
from app.models.relationships import Relationship, RelationshipEvidence

SCHEMA = {
    "orders": {"id": "BIGINT", "customer_id": "BIGINT", "amount": "DOUBLE", "Region": "VARCHAR"},
    "customers": {"id": "BIGINT", "Region": "VARCHAR", "שם": "VARCHAR"},
    "items": {"order_id": "BIGINT", "qty": "BIGINT"},
    "tags": {"order_id": "BIGINT", "tag": "VARCHAR"},
}
EVIDENCE = RelationshipEvidence(
    name_score=1,
    type_compatible=True,
    overlap_pct=100,
    parent_uniqueness_pct=100,
    child_uniqueness_pct=50,
    parent_duplicate_keys=0,
    child_duplicate_keys=1,
    orphan_count=0,
    null_count=0,
)


def rel(
    rid: str, ft: str, fc: str, tt: str, tc: str, status: str, card: str = "1:N"
) -> Relationship:
    return Relationship(
        id=rid,
        from_table=ft,
        from_column=fc,
        to_table=tt,
        to_column=tc,
        cardinality=card,  # type: ignore[arg-type]
        confidence=0.9,
        status=status,
        origin="detected",
        evidence=EVIDENCE,  # type: ignore[arg-type]
    )


RELS = [
    rel("r1", "orders", "customer_id", "customers", "id", "rejected"),
    rel("r2", "items", "order_id", "orders", "id", "suggested"),
    rel("r3", "tags", "order_id", "items", "order_id", "confirmed", card="N:M"),
]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) FROM orders",
        "FROM orders SELECT amount",
        "SELECT o.amount FROM orders o WHERE o.amount > 10 ORDER BY 1 LIMIT 5",
        "WITH t AS (SELECT customer_id, SUM(amount) s FROM orders GROUP BY 1) SELECT * FROM t",
        'SELECT "Region", RANK() OVER (ORDER BY SUM(amount) DESC) FROM orders GROUP BY 1',
        "SELECT id FROM orders UNION ALL SELECT id FROM customers",
        "SELECT (SELECT COUNT(*) FROM orders) AS a, (SELECT COUNT(*) FROM customers) AS b",
        'SELECT "שם" FROM customers',
        "SELECT 1",
        "SELECT * FROM orders;",
    ],
)
def test_accepts_read_only_queries(sql: str) -> None:
    assert validate_sql(sql, SCHEMA, RELS).sql


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "SELECT 1; SELECT 2",
        "SELECT 1; DROP TABLE orders",
        "INSERT INTO orders VALUES (1, 2, 3, 'x')",
        "UPDATE orders SET amount = 0",
        "DELETE FROM orders",
        "CREATE TABLE x AS SELECT 1",
        "DROP TABLE orders",
        "WITH x AS (SELECT 1) DELETE FROM orders",
        "PRAGMA version",
        "SET threads = 1",
        "ATTACH 'x.db'",
        "COPY orders TO 'out.csv'",
        "EXPORT DATABASE 'dir'",
        "INSTALL httpfs",
        "LOAD httpfs",
        "CALL pragma_version()",
        "DESCRIBE orders",
        "SELECT * FROM read_csv('x.csv')",
        "SELECT * FROM read_csv_auto('x.csv')",
        "SELECT * FROM 'C:/data/x.csv'",
        "SELECT * FROM '/etc/passwd'",
        "SELECT * FROM glob('*')",
        "SELECT * FROM read_text('/etc/passwd')",
        "SELECT * FROM duckdb_settings()",
        "SELECT * FROM duckdb_tables()",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM main.orders",
        "SELECT getenv('HOME')",
        "SELECT current_setting('memory_limit')",
        "SELECT * FROM secrets",
        "SELECT * FROM orders o JOIN unknown u ON o.id = u.id",
        "SELECT * FROM range(10)",
        "SeLeCt * FrOm ReAd_CsV('x.csv')",
        "SELECT 1 /* ; */ ; ATTACH 'x.db'",
        "SELECT * FROM parquet_scan('x.parquet')",
        "SELECT * FROM sqlite_scan('x.db', 't')",
        "SELECT * FROM query('SELECT 1')",
        "SELECT x FROM 'https://example.com/data.csv' AS x",
    ],
)
def test_rejects_unsafe_or_invalid_queries(sql: str) -> None:
    with pytest.raises(SqlGuardError):
        validate_sql(sql, SCHEMA, RELS)


def test_rejects_overlong_sql() -> None:
    with pytest.raises(SqlGuardError):
        validate_sql("SELECT " + "1+" * 20000 + "1", SCHEMA, RELS, max_chars=1000)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM orders o JOIN customers c ON o.customer_id = c.id",
        "SELECT * FROM customers AS x JOIN orders AS y ON x.id = y.customer_id",
        "SELECT * FROM orders o, customers c WHERE o.customer_id = c.id",
        "SELECT * FROM orders o LEFT JOIN customers c ON c.id = o.customer_id AND c.\"Region\" = 'N'",
        "WITH a AS (SELECT customer_id AS k FROM orders) SELECT * FROM a JOIN customers c ON a.k = c.id",
        "WITH a AS (SELECT customer_id AS k FROM orders), b AS (SELECT k AS kk FROM a) "
        "SELECT * FROM b JOIN customers c ON c.id = b.kk",
        "SELECT * FROM (SELECT customer_id k FROM orders) d JOIN customers c ON d.k = c.id",
        "SELECT * FROM (SELECT * FROM (SELECT customer_id AS k FROM orders) x) y "
        "JOIN customers c ON y.k = c.id",
        "SELECT * FROM orders WHERE customer_id IN (SELECT id FROM customers)",
        "SELECT * FROM orders WHERE customer_id IN (SELECT x.id FROM customers x WHERE x.\"Region\" = 'N')",
        "SELECT * FROM orders o WHERE EXISTS (SELECT 1 FROM customers c WHERE c.id = o.customer_id)",
        "SELECT * FROM orders WHERE customer_id = ANY(SELECT id FROM customers)",
        "SELECT * FROM (SELECT customer_id AS id FROM orders) o JOIN customers USING (id)",
        "SELECT * FROM (SELECT customer_id AS id FROM orders) o NATURAL JOIN customers",
        "SELECT * FROM orders o JOIN customers c ON CAST(o.customer_id AS VARCHAR) = CAST(c.id AS VARCHAR)",
        "SELECT * FROM orders o JOIN customers c ON o.customer_id + 0 = c.id",
        "SELECT * FROM orders o JOIN customers c ON o.customer_id IN (c.id)",
        "SELECT * FROM orders o SEMI JOIN customers c ON o.customer_id = c.id",
        "SELECT * FROM orders o JOIN customers c ON o.customer_id IS NOT DISTINCT FROM c.id",
        'SELECT c."Region", SUM(o.amount) FROM customers c JOIN orders o ON o.customer_id = c.id '
        "GROUP BY 1 HAVING COUNT(*) > 1",
        "SELECT * FROM (SELECT customer_id AS k FROM orders UNION SELECT 1) u JOIN customers c ON u.k = c.id",
        "SELECT * FROM (SELECT customer_id AS k FROM orders UNION ALL SELECT id FROM items) u "
        "JOIN customers c ON u.k = c.id",
    ],
)
def test_rejected_relationship_cannot_be_bypassed(sql: str) -> None:
    with pytest.raises(SqlGuardError, match="rejected"):
        validate_sql(sql, SCHEMA, RELS)


def test_tables_of_rejected_pair_may_be_joined_on_other_columns_with_warning() -> None:
    result = validate_sql(
        'SELECT * FROM orders o JOIN customers c ON o."Region" = c."Region"', SCHEMA, RELS
    )
    assert result.tables == ["orders", "customers"]
    assert any("not based on a known relationship" in w for w in result.warnings)


def test_unresolvable_predicate_between_rejected_tables_is_rejected() -> None:
    sql = (
        "SELECT * FROM orders o JOIN customers c "
        "ON concat(o.customer_id::VARCHAR, '') = c.\"Region\""
    )
    with pytest.raises(SqlGuardError):
        validate_sql(sql, SCHEMA, RELS)


def test_unresolvable_predicate_between_unrelated_tables_is_allowed() -> None:
    result = validate_sql(
        "SELECT * FROM items i JOIN tags t ON i.order_id + 0 = t.order_id", SCHEMA, RELS
    )
    assert result.tables == ["items", "tags"]


def test_warnings_for_suggested_and_many_to_many() -> None:
    suggested = validate_sql(
        "SELECT * FROM items i JOIN orders o ON i.order_id = o.id", SCHEMA, RELS
    )
    assert any("unconfirmed" in w for w in suggested.warnings)
    many = validate_sql(
        "SELECT * FROM tags t JOIN items i ON t.order_id = i.order_id", SCHEMA, RELS
    )
    assert any("many-to-many" in w for w in many.warnings)


def test_confirmed_one_to_many_join_has_no_warning() -> None:
    rels = [rel("r", "items", "order_id", "orders", "id", "confirmed")]
    result = validate_sql("SELECT * FROM items i JOIN orders o ON i.order_id = o.id", SCHEMA, rels)
    assert result.warnings == []


def test_identifier_case_is_insensitive_for_enforcement() -> None:
    with pytest.raises(SqlGuardError, match="rejected"):
        validate_sql(
            'SELECT * FROM ORDERS o JOIN Customers c ON o."CUSTOMER_ID" = c.ID', SCHEMA, RELS
        )
