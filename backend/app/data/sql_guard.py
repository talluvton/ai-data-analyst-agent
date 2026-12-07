"""SQL guard: AST allow-list validation plus relationship enforcement.

Layer 1 of 2 (layer 2 is DuckDB hardening in `database.py`). Validates that agent SQL is a single
read-only query over workspace tables, then resolves every join-like predicate to base-table
columns through aliases, CTEs, derived tables, subqueries and set operations:

* a predicate that links the two columns of a **rejected** relationship rejects the query;
* if both tables of a rejected relationship are referenced and any cross-table predicate cannot be
  resolved with certainty, the query is rejected conservatively;
* joins on suggested / unknown / N:M relationships produce warnings for the agent.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope, walk_in_scope

from app.errors import SqlGuardError
from app.logging_config import sql_fingerprint
from app.models.relationships import Relationship

log = logging.getLogger(__name__)

_DENIED_FUNCTION_PREFIXES = (
    "read_",
    "glob",
    "getenv",
    "current_setting",
    "duckdb_",
    "pragma_",
    "sniff_csv",
    "load_extension",
    "install",
    "query",
    "parquet_",
    "sqlite_",
    "postgres_",
    "mysql_",
    "iceberg",
    "delta_",
    "json_execute",
    "system",
    "which_secret",
    "getvariable",
    "set_variable",
    "pg_",
    "has_",
    "current_database",
    "current_schema",
    "version",
    "enable_",
    "disable_",
    "checkpoint",
    "force_checkpoint",
    "import_",
    "export_",
    "from_csv",
    "from_json",
    "write_",
    "http",
    "s3",
    "azure",
    "gcs",
    "file",
    "list_files",
    "test_",
)
_DENIED_FUNCTION_SUFFIXES = ("_scan", "_metadata", "_schema")
_DENIED_NODES: tuple[type, ...] = (
    exp.DML,
    exp.DDL,
    exp.Command,
    exp.Pragma,
    exp.Set,
    exp.Copy,
    exp.Attach,
    exp.Detach,
    exp.Describe,
    exp.Use,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Into,
    exp.LoadData,
)
_ALLOWED_ROOTS = (exp.Select, exp.SetOperation)
_MAX_DEPTH = 25

BaseCols = frozenset[tuple[str, str]]


@dataclass
class GuardResult:
    sql: str
    fingerprint: str
    tables: list[str]
    warnings: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- entry point


def validate_sql(
    sql: str,
    schema: dict[str, dict[str, str]],
    relationships: list[Relationship],
    *,
    max_chars: int = 20_000,
) -> GuardResult:
    text = sql.strip()
    fingerprint = sql_fingerprint(text)
    if not text:
        raise SqlGuardError("The SQL query is empty.")
    if len(text) > max_chars:
        raise SqlGuardError(f"The SQL query is longer than {max_chars:,} characters.")
    try:
        statements = [s for s in sqlglot.parse(text, read="duckdb") if s is not None]
    except SqlglotError as exc:
        _log_rejection(fingerprint, "parse_error")
        raise SqlGuardError(f"The SQL could not be parsed: {_first_line(exc)}") from exc
    if len(statements) != 1:
        _log_rejection(fingerprint, "multiple_statements")
        raise SqlGuardError("Exactly one SQL statement is allowed per query.")
    tree: Any = statements[0]
    while isinstance(tree, exp.Subquery):
        tree = tree.this
    if not isinstance(tree, _ALLOWED_ROOTS):
        _log_rejection(fingerprint, "not_a_query")
        raise SqlGuardError("Only read-only SELECT queries (optionally with WITH) are allowed.")

    for node in tree.walk():
        if isinstance(node, _DENIED_NODES):
            _log_rejection(fingerprint, "denied_statement")
            raise SqlGuardError("Only read-only SELECT queries are allowed.")

    tables = _check_tables(tree, schema, fingerprint)
    _check_functions(tree, fingerprint)
    result = GuardResult(sql=text.rstrip().rstrip(";"), fingerprint=fingerprint, tables=tables)
    _analyze_relationships(tree, schema, relationships, result)
    log.info(
        "SQL accepted fp=%s len=%d tables=%s warnings=%d",
        fingerprint,
        len(text),
        ",".join(tables),
        len(result.warnings),
    )
    return result


def _log_rejection(fingerprint: str, reason: str) -> None:
    log.info("SQL rejected fp=%s reason=%s", fingerprint, reason)


def _first_line(exc: Exception) -> str:
    return str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__


# --------------------------------------------------------------------------- allow-lists


def _cte_names(tree: exp.Expression) -> set[str]:
    return {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}


def _check_tables(
    tree: exp.Expression, schema: dict[str, dict[str, str]], fingerprint: str
) -> list[str]:
    known = {t.lower(): t for t in schema}
    ctes = _cte_names(tree)
    used: list[str] = []
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            _log_rejection(fingerprint, "table_function")
            raise SqlGuardError(
                "Table functions and file paths are not allowed; query the workspace tables."
            )
        if table.args.get("db") or table.args.get("catalog"):
            _log_rejection(fingerprint, "qualified_table")
            raise SqlGuardError(
                "Schema- or catalog-qualified tables are not allowed; use plain table names."
            )
        name = table.name.lower()
        if name in ctes:
            continue
        if name not in known:
            _log_rejection(fingerprint, "unknown_table")
            raise SqlGuardError(
                f"Unknown table '{table.name}'. Available tables: {', '.join(sorted(known))}."
            )
        if known[name] not in used:
            used.append(known[name])
    return used


def _function_name(func: exp.Func) -> str:
    if isinstance(func, exp.Anonymous):
        return str(func.name).lower()
    return func.sql_name().lower()


def _check_functions(tree: exp.Expression, fingerprint: str) -> None:
    for func in tree.find_all(exp.Func):
        name = _function_name(func)
        if name.startswith(_DENIED_FUNCTION_PREFIXES) or name.endswith(_DENIED_FUNCTION_SUFFIXES):
            _log_rejection(fingerprint, "denied_function")
            raise SqlGuardError(f"The function '{name}' is not allowed.")


# --------------------------------------------------------------------------- lineage


def _unwrap(node: exp.Expression) -> exp.Expression:
    while isinstance(node, exp.Alias | exp.Paren | exp.Cast | exp.TryCast):
        node = node.this
    return node


class _Lineage:
    """Resolves columns of a qualified query to the base-table columns they come from."""

    def __init__(self, root: exp.Expression) -> None:
        self.scopes = list(traverse_scope(root))
        self.by_expr = {id(s.expression): s for s in self.scopes}

    def column(self, scope: Scope, alias: str, name: str, depth: int = 0) -> BaseCols | None:
        current: Scope | None = scope
        while current is not None and alias not in current.sources:
            current = current.parent
        if current is None:
            return None
        source = current.sources[alias]
        if isinstance(source, exp.Table):
            return frozenset({(source.name.lower(), name.lower())})
        if isinstance(source, Scope):
            return self.projection(source, name, depth + 1)
        return None

    def projection(self, scope: Scope, name: str, depth: int) -> BaseCols | None:
        if depth > _MAX_DEPTH:
            return None
        node = scope.expression
        if isinstance(node, exp.SetOperation):
            names = [n.lower() for n in _leftmost_select(node).named_selects]
            if name.lower() not in names:
                return None
            return self.projection_at(scope, names.index(name.lower()), depth + 1)
        if isinstance(node, exp.Select):
            for proj in node.expressions:
                if proj.alias_or_name.lower() == name.lower():
                    return self.expression(scope, proj, depth + 1)
        return None

    def projection_at(self, scope: Scope | None, index: int, depth: int) -> BaseCols | None:
        if scope is None or depth > _MAX_DEPTH:
            return None
        node = scope.expression
        if isinstance(node, exp.SetOperation):
            out: set[tuple[str, str]] = set()
            for branch in (node.left, node.right):
                while isinstance(branch, exp.Subquery):
                    branch = branch.this
                resolved = self.projection_at(self.by_expr.get(id(branch)), index, depth + 1)
                if resolved is None:
                    return None
                out |= resolved
            return frozenset(out)
        if isinstance(node, exp.Select) and index < len(node.expressions):
            return self.expression(scope, node.expressions[index], depth + 1)
        return None

    def expression(self, scope: Scope, node: exp.Expression, depth: int) -> BaseCols | None:
        """Lineage of a projection expression; None if it is not a pure column reference."""
        node = _unwrap(node)
        if isinstance(node, exp.Column):
            return self.column(scope, node.table, node.name, depth)
        if isinstance(node, exp.Coalesce):  # produced by USING / NATURAL joins
            out: set[tuple[str, str]] = set()
            for part in [node.this, *node.expressions]:
                resolved = self.expression(scope, part, depth + 1)
                if resolved is None:
                    return None
                out |= resolved
            return frozenset(out)
        return None

    def subquery_output(self, query: exp.Expression) -> BaseCols | None:
        while isinstance(query, exp.Subquery):
            query = query.this
        return self.projection_at(self.by_expr.get(id(query)), 0, 0)


def _leftmost_select(node: Any) -> exp.Select:
    while isinstance(node, exp.SetOperation | exp.Subquery):
        node = node.left if isinstance(node, exp.SetOperation) else node.this
    assert isinstance(node, exp.Select)
    return node


@dataclass
class _Side:
    cols: BaseCols | None  # None = unresolvable
    plain: bool  # a single column reference (possibly cast)
    constant: bool


def _side(lineage: _Lineage, scope: Scope, node: exp.Expression) -> _Side:
    node = _unwrap(node)
    if isinstance(node, exp.Any | exp.All):
        node = node.this
    if isinstance(node, exp.Subquery | exp.Select | exp.SetOperation):
        return _Side(lineage.subquery_output(node), plain=True, constant=False)
    if isinstance(node, exp.Column):
        return _Side(lineage.column(scope, node.table, node.name), plain=True, constant=False)
    columns = [c for c in node.find_all(exp.Column)]
    if not columns:
        return _Side(frozenset(), plain=False, constant=True)
    out: set[tuple[str, str]] = set()
    for c in columns:
        resolved = lineage.column(scope, c.table, c.name)
        if resolved is None:
            return _Side(None, plain=False, constant=False)
        out |= resolved
    return _Side(frozenset(out), plain=False, constant=False)


def _predicates(scope: Scope) -> list[tuple[exp.Expression, exp.Expression]]:
    pairs: list[tuple[Any, Any]] = []
    for node in walk_in_scope(scope.expression):
        if isinstance(node, exp.EQ | exp.NullSafeEQ):
            pairs.append((node.left, node.right))
        elif isinstance(node, exp.In):
            query = node.args.get("query")
            if query is not None:
                pairs.append((node.this, query))
            for item in node.expressions:
                pairs.append((node.this, item))
    return pairs


# --------------------------------------------------------------------------- relationship analysis


def _rel_key(t1: str, c1: str, t2: str, c2: str) -> frozenset[tuple[str, str]]:
    return frozenset({(t1.lower(), c1.lower()), (t2.lower(), c2.lower())})


def _analyze_relationships(
    tree: exp.Expression,
    schema: dict[str, dict[str, str]],
    relationships: list[Relationship],
    result: GuardResult,
) -> None:
    referenced = {t.lower() for t in result.tables}
    rejected = [r for r in relationships if r.status == "rejected"]
    at_risk = [
        r
        for r in rejected
        if r.from_table.lower() in referenced and r.to_table.lower() in referenced
    ]
    by_key = {
        _rel_key(r.from_table, r.from_column, r.to_table, r.to_column): r for r in relationships
    }

    def conservative(reason: str) -> None:
        if at_risk:
            names = ", ".join(_describe(r) for r in at_risk)
            _log_rejection(result.fingerprint, f"unverifiable_{reason}")
            raise SqlGuardError(
                "This query combines tables linked by a rejected relationship "
                f"({names}), and the guard cannot verify that the rejected link is not used "
                f"({reason}). Rewrite it with explicit column-to-column join conditions on other "
                "columns, or query the tables separately."
            )

    try:
        qualified = qualify(
            tree.copy(),
            schema=dict(_lower_schema(schema)),
            dialect="duckdb",
            validate_qualify_columns=True,
            quote_identifiers=False,
        )
        lineage = _Lineage(qualified)
    except (SqlglotError, KeyError, ValueError, AttributeError, AssertionError, RecursionError):
        conservative("the query structure could not be analyzed")
        return

    for join in qualified.find_all(exp.Join):
        if str(join.args.get("method") or "").upper() == "NATURAL":
            conservative("NATURAL JOIN")

    seen: set[tuple[str, str, str, str]] = set()
    for scope in lineage.scopes:
        for left, right in _predicates(scope):
            ls, rs = _side(lineage, scope, left), _side(lineage, scope, right)
            if ls.constant or rs.constant:
                continue
            if ls.cols is None or rs.cols is None:
                conservative("a join condition could not be traced to base columns")
                continue
            for r in rejected:
                a, b = (
                    (r.from_table.lower(), r.from_column.lower()),
                    (r.to_table.lower(), r.to_column.lower()),
                )
                if (a in ls.cols and b in rs.cols) or (b in ls.cols and a in rs.cols):
                    _log_rejection(result.fingerprint, "rejected_relationship")
                    raise SqlGuardError(
                        f"The relationship {_describe(r)} was rejected by the user and cannot be "
                        "used in joins or filters."
                    )
            ltables = {t for t, _ in ls.cols}
            rtables = {t for t, _ in rs.cols}
            if not (ls.plain and rs.plain):
                if ltables != rtables and (ltables | rtables) & {
                    t for r in at_risk for t in (r.from_table.lower(), r.to_table.lower())
                }:
                    conservative("a join condition uses computed expressions")
                continue
            if len(ls.cols) != 1 or len(rs.cols) != 1:
                if ltables != rtables:
                    conservative("a join column comes from several sources")
                continue
            (lt, lc), (rt, rc) = next(iter(ls.cols)), next(iter(rs.cols))
            if lt == rt:
                continue
            if (lt, lc, rt, rc) in seen:
                continue
            seen.add((lt, lc, rt, rc))
            rel = by_key.get(_rel_key(lt, lc, rt, rc))
            label = f"{lt}.{lc} = {rt}.{rc}"
            if rel is None:
                result.warnings.append(
                    f"Join {label} is not based on a known relationship; verify that the columns "
                    "match before relying on the result."
                )
            elif rel.status == "suggested":
                result.warnings.append(
                    f"Join {label} uses an unconfirmed (suggested) relationship; validate overlap "
                    "and cardinality and tell the user before relying on it."
                )
            if rel is not None and rel.cardinality == "N:M":
                result.warnings.append(
                    f"Join {label} is many-to-many (verified): aggregates can be double-counted. "
                    "Pre-aggregate one side before joining."
                )


def _lower_schema(schema: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    return {t.lower(): {c.lower(): ty for c, ty in cols.items()} for t, cols in schema.items()}


def _describe(r: Relationship) -> str:
    return f"{r.from_table}.{r.from_column} <-> {r.to_table}.{r.to_column}"
