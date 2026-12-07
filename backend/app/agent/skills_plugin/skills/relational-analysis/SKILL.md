---
name: relational-analysis
description: Methodology for questions that combine two or more tables - checking relationships, validating suggested joins, choosing join types, reasoning about cardinality, preventing double-counting from join fan-out, and reporting orphan records. Use whenever a question needs data from more than one table.
---

# Relational analysis methodology

## 1. Start from the relationships
- Call `inspect_relationships` before writing any join.
- Use confirmed relationships first. Rejected relationships are not available and must never be
  reproduced through other columns, expressions or intermediate queries.
- A suggested relationship is a hypothesis. Before relying on it, validate it with a query:
  overlap (share of child keys found in the parent) and uniqueness of the parent key. Tell the user
  which suggested relationship you used and what the validation showed.
- If no relationship connects the tables, say so instead of inventing a join key.

## 2. Cardinality
- Cardinality is verified by strict uniqueness: "1:N" means the parent key is unique.
- "N:M" means neither side is unique; a direct join multiplies rows. Aggregate at least one side
  to the join key before joining.
- Confidence is only a heuristic score and says nothing about cardinality.

## 3. Choose the join type deliberately
- INNER JOIN keeps only matching rows; use it when unmatched rows are irrelevant to the question.
- LEFT JOIN keeps all rows of the primary table; use it for "including those without ..." and to
  count entities that have no related rows.
- State the choice when it changes the answer.

## 4. Prevent double-counting (fan-out)
- Joining a parent to a child table repeats every parent row once per child row. Any parent-level
  measure (for example an amount stored once per parent record) is then inflated when summed.
- Check fan-out: compare `COUNT(*)` of the base table with `COUNT(*)` after the join.
- Pre-aggregate the "many" side in a CTE to the join key, then join the aggregate to the parent:

  ```sql
  WITH child_totals AS (
    SELECT parent_key, SUM(measure) AS total FROM child GROUP BY parent_key
  )
  SELECT p.segment, SUM(c.total) AS total
  FROM parent p JOIN child_totals c ON c.parent_key = p.key
  GROUP BY p.segment
  ```
- Sum parent-level measures from the parent table (or after aggregating), never after joining to
  child rows.
- Use `COUNT(DISTINCT key)` when counting entities across a join.

## 5. Orphan records and missing keys
- Count child rows whose key has no parent match (LEFT JOIN ... WHERE parent key IS NULL) and child
  rows with NULL keys.
- Report how many rows were affected and how they were treated (excluded by an inner join or kept
  in an "unknown" group).

## 6. Multi-step questions
- Build the answer in CTEs, one step per CTE, each at a clear grain.
- Re-check row counts after each join when results look larger than expected.
- When the join path passes through several tables, describe it in one sentence for the user.
