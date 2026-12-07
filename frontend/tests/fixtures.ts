import type { Message, QueryArtifact, Relationship, TableProfile } from "@/lib/types";

export const query: QueryArtifact = {
  type: "query",
  id: "q1",
  tool: "query_dataset",
  sql: "SELECT region, SUM(amount) AS total FROM sales GROUP BY 1",
  purpose: "Totals by region",
  columns: ["region", "total"],
  rows: [
    { region: "צפון", total: 1200.5 },
    { region: "South", total: 300 },
  ],
  row_count: 2,
  truncated: false,
  duration_ms: 12,
  warnings: ["Join a.x = b.y uses an unconfirmed (suggested) relationship."],
};

export const assistant: Message = {
  id: "m2",
  role: "assistant",
  content: "**North** leads with 1,200.5.",
  created_at: "2026-01-01T00:00:00Z",
  activity: [
    { id: "s1", kind: "skill", name: "relational-analysis", status: "loaded", summary: null, duration_ms: null },
    { id: "t1", kind: "tool", name: "query_dataset", status: "ok", summary: "2 rows", duration_ms: 40 },
  ],
  artifacts: [query],
  error: null,
};

export const tables: TableProfile[] = ["orders", "customers"].map((name) => ({
  table_name: name,
  display_name: `${name}.csv`,
  encoding: "utf-8",
  delimiter: ",",
  row_count: 10,
  column_count: 2,
  duplicate_row_count: 0,
  columns: [
    { name: "id", db_type: "BIGINT", semantic_type: "identifier", missing_count: 0, missing_pct: 0, distinct_count: 10, min: 1, max: 10, mean: null, notes: [] },
    { name: "customer_id", db_type: "BIGINT", semantic_type: "identifier", missing_count: 0, missing_pct: 0, distinct_count: 5, min: 1, max: 5, mean: null, notes: [] },
  ],
  sample_rows: [],
}));

export const relationship: Relationship = {
  id: "r1",
  from_table: "orders",
  from_column: "customer_id",
  to_table: "customers",
  to_column: "id",
  cardinality: "1:N",
  confidence: 0.92,
  status: "suggested",
  origin: "detected",
  evidence: {
    name_score: 0.9,
    type_compatible: true,
    overlap_pct: 100,
    parent_uniqueness_pct: 100,
    child_uniqueness_pct: 50,
    parent_duplicate_keys: 0,
    child_duplicate_keys: 5,
    orphan_count: 0,
    null_count: 0,
  },
};
