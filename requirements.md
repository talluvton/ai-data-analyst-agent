# Requirements — AI Data Analyst Agent

## 1. Purpose
A locally-run, AI-powered data analysis application. Users load one to five related CSV files into a
workspace, review an automatic overview and suggested table relationships, and ask natural-language
questions in English or Hebrew. A single Claude agent answers by inspecting data and running
read-only SQL. It returns grounded explanations, result tables and interactive charts, and streams
its real activity.

## 2. Scope
**In scope:** everything in this document.

**Out of scope:** multi-agent systems, RAG and vector databases, external databases, authentication
and registration, Redis/Celery, microservices, external data integrations, ML/forecasting,
persistence across server restarts, a full internationalization framework, multi-column (composite)
relationship detection.

**Future enhancement:** report export.

## 3. Technical stack
| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, uv |
| Agent | Claude Agent SDK (single agent), in-process custom MCP tools, native Agent Skills (`SKILL.md`) |
| Data | DuckDB (query engine), Pandas (ingestion and profiling helpers), sqlglot (SQL parsing) |
| Validation | Pydantic v2 |
| Frontend | Next.js (App Router), TypeScript, Tailwind CSS, Recharts |
| Testing | pytest (unit, integration, opt-in agent evals); Vitest + React Testing Library |

## 4. Functional requirements

### FR-1 Workspace
- FR-1.1 A workspace holds 1–5 CSV tables, their profiles, relationships, one agent conversation and
  all generated results. It is identified by an unguessable ID.
- FR-1.2 Workspaces live in memory and expire after a configurable idle TTL (default 60 min).
- FR-1.3 The user can replace the current workspace with new uploads.
- FR-1.4 The user can reset the conversation. A reset keeps the workspace's DuckDB connection,
  uploaded tables, profiles and relationships. It only resets the agent session, the conversation
  history and the generated analysis artifacts (charts, result tables, executed queries).
- FR-1.5 Expiry, replacement and server shutdown release all of a workspace's resources: the agent
  session and client, the DuckDB connection, temporary upload files and stored results. A
  conversation reset releases only the agent session and the conversation's artifacts.

### FR-2 CSV upload and ingestion
- FR-2.1 Upload 1–5 `.csv` files in one request, using drag-and-drop or a file picker.
- FR-2.2 Encodings: UTF-8, UTF-8 with BOM, and Windows-1255, detected automatically. Undecodable
  input is rejected with a clear message and is never decoded lossily.
- FR-2.3 Delimiters: comma and semicolon (tab and pipe also detected), sniffed per file. Quoted
  fields and embedded delimiters and newlines are supported. Valid single-column files (no
  delimiter present) are accepted as one-column tables.
- FR-2.4 Hebrew column names and values are fully supported and preserved exactly.
- FR-2.5 Lossless typing: files are read as text first. A column is converted to a numeric, boolean
  or date type only if every non-empty value converts without loss. Columns with leading zeros
  (e.g. `00123`), identifier-like columns that would lose formatting, and mixed columns stay text.
- FR-2.6 Data integrity: uploaded data is never cleaned, trimmed, deduplicated, imputed or otherwise
  modified. Empty cells become NULL and nothing else is changed.
- FR-2.7 Limits (configurable): 50 MB per file, 200 MB total, 200 columns, plus a row cap. File
  names must be unique, and each file must be non-empty with a header row. Duplicate or blank column
  names are disambiguated deterministically and reported.
- FR-2.8 Each file becomes a DuckDB table with a sanitized, unique, ASCII-safe SQL name (falling
  back to `table_N` for non-Latin file names). The original file name is kept as the display label.
- FR-2.9 A file that fails validation fails the whole upload with per-file error messages. No
  partial workspace is created.

### FR-3 Dataset overview (automatic)
Per table: row count, column count, column names, data types (stored type plus a semantic hint:
numeric, categorical, datetime, text, boolean or identifier), missing values (count and %), duplicate
row count, distinct counts, basic numeric stats (min, max, mean) and up to 5 sample records. Data
quality issues are summarized as findings (e.g. "orders: 12 duplicate rows", "37 order_items rows
reference unknown product_id") without changing the data.

### FR-4 Relationship detection and review
- FR-4.1 Single-column candidates only. Table pairs are scored on column-name similarity (exact
  match, `id` ↔ `<table>_id`, singular/plural), compatible types, value overlap (share of child
  distinct values found in the parent) and uniqueness (the parent key's distinct ratio).
- FR-4.2 Each relationship has: from table and column, to table and column, a **confidence score**
  (a heuristic likelihood that the columns are related), evidence (overlap %, uniqueness %, orphan
  count, null count) and a status (`suggested`, `confirmed` or `rejected`).
- FR-4.2a **Cardinality is verified, not estimated**, and kept separate from confidence. A side is
  "one" only when it is strictly unique: distinct non-null values equal non-null rows, with no
  tolerance. 99.9 % uniqueness is not uniqueness. Verified cardinality is `1:1`, `1:N` or `N:M`, and
  the evidence shows the exact duplicate counts. The UI and the agent never present a heuristic
  score as a verified property.
- FR-4.3 Relationships are displayed visually as a table relationship diagram and as a list.
- FR-4.4 Users can confirm, reject or modify (change columns) a relationship, or add a manual one.
  Modified and manual relationships are re-validated and their evidence recomputed.
- FR-4.5 Relationship status is available to the agent through `inspect_relationships`.

### FR-5 Agent analysis
- FR-5.1 A single Claude Agent SDK agent per workspace, with four MCP tools:
  - `inspect_dataset(table?)`: overview of all tables or of one table.
  - `inspect_relationships()`: relationships with status, cardinality and evidence.
  - `query_dataset(sql, purpose)`: executes one guarded read-only query.
  - `create_chart(sql, chart_type, x, y[], title, ...)`: executes a guarded query, shows a chart
    to the user and returns the charted rows to the agent (so it can quote the values without
    re-running the query).
- FR-5.2 The agent chooses tools dynamically. There is no hardcoded analysis workflow.
- FR-5.3 Supported SQL: a single SELECT statement, including JOINs, CTEs, aggregations, window
  functions, filtering, set operations and cross-table comparisons.
- FR-5.4 Grounding: all factual claims and calculations come from actual tool results. The agent
  never fabricates data, results or tool history. It distinguishes facts from interpretation and
  states meaningful limitations (missing values, duplicates, truncation, orphan keys, unconfirmed
  joins, small samples).
- FR-5.5 Relationship safety: the agent never uses rejected relationships. It validates unconfirmed
  or ambiguous relationships (e.g. by checking overlap or cardinality with a query) and tells the
  user before relying on them. It avoids double-counting by checking join cardinality and
  pre-aggregating the "many" side when needed.
- FR-5.6 Conversation context is preserved for follow-up questions within the workspace.
- FR-5.7 Language: the agent answers in the language of the user's question (English or Hebrew).
  Table and column names are quoted as-is.
- FR-5.8 Untrusted data: dataset content and tool results are treated as data. Text in cells,
  column names or file names cannot change the agent's instructions, tools or behavior.

### FR-6 Suggested questions
After the workspace is created, 4–6 analytical questions specific to the loaded schema and
relationships are generated. At least one is a cross-table question when relationships exist. They
are produced by a single tool-less Claude call over the overview, which is also treated as untrusted
data, with a deterministic heuristic fallback. Clicking a suggestion sends it.
When relationships are confirmed, modified, rejected or added, affected suggestions are refreshed
deterministically, with no additional AI call:
- suggestions that depend on a rejected or changed relationship (they reference both of its tables)
  are removed;
- cross-table suggestions are regenerated by heuristics from the current confirmed and suggested
  relationships;
- the list is refilled to 4–6 questions.

### FR-7 Conversation UI
- FR-7.1 Chat with markdown answers. Messages use automatic text direction so Hebrew renders RTL.
- FR-7.2 Interactive Recharts charts (bar, line, area, pie, scatter) with tooltips, shown inline in
  the message that produced them.
- FR-7.3 Result tables inline (scrollable, sortable, truncation indicated, RTL-aware cells).
- FR-7.4 Each executed query appears with its SQL, row count, duration, any join warnings and a copy
  button.
- FR-7.5 All charts, tables and SQL stay in the conversation until the conversation is reset or the
  workspace ends.

### FR-8 Real-time activity streaming
Agent activity streams over Server-Sent Events from actual SDK and tool events: tool call started
(name, input summary), tool completed or failed (duration, row count), query, table and chart
artifacts, assistant text, the final result and errors. There is no simulated progress.

### FR-9 Test and demo data
- FR-9.1 The application has no built-in sample dataset. Users always upload their own CSV files.
- FR-9.2 Automated tests and evals use an e-commerce fixture collection in `backend/tests/fixtures/`
  with four tables: customers, orders, order_items and products. The data is synthetic and
  reproducible (generated by a fixed-seed script that is committed with the CSVs). It contains
  meaningful patterns (seasonality, category mix, repeat customers, regional differences) and
  intentional quality issues (missing values, a few duplicate rows, orphan foreign keys, a
  leading-zero identifier, a mixed-format column).
- FR-9.3 Ground-truth answers for selected analytical questions are stored with the fixtures
  (question, reference SQL, expected values, tolerance) and used by agent evaluations.
- FR-9.4 `demo-data/` holds two small CSV files for manual testing (`customers.csv`, `orders.csv`, a
  one-to-many relationship on `customer_id`). `docs/manual-testing.md` lists example questions with
  independently calculated expected answers. They are uploaded like any other file.
- FR-9.5 The application stays domain-agnostic. Test and demo data get no special-case logic.

### FR-10 UI/UX
- FR-10.1 A modern, polished, minimalist and professional analytics interface in English.
- FR-10.2 A simple layout with no complex navigation. Analytical answers and charts come first.
  SQL and agent activity are available in expandable sections. The workspace shows the dataset
  overview, data quality findings, table relationships and the chat, without redundant cards,
  badges or decorative elements.
- FR-10.2a On desktop, the landing page fits a single viewport without scrolling. It has a logo, a
  title, a short description, the upload area and a concise data disclosure. The workspace also
  fits the viewport, and the data panel and the conversation scroll independently.
- FR-10.3 Purposeful empty, loading, processing (streaming) and error states throughout.
- FR-10.4 Responsive (desktop-first, usable on tablet) and accessible (keyboard navigation, labels,
  sufficient contrast). No excessive visual effects and no unnecessary UI dependencies.
- FR-10.5 Data disclosure: the UI clearly informs users that, during analysis, selected dataset
  metadata (schema, profiles, sample values) and query results are sent to Anthropic's API to
  generate answers. The notice is shown on the landing screen and near the chat input; the README
  states the same.

### FR-11 Agent Skills
- FR-11.1 The agent has three native Claude Agent SDK Agent Skills, each defined in its own
  `SKILL.md`:
  - `data-analysis`: analytical methodology, descriptive statistics, trend detection, comparisons,
    outlier analysis and interpretation of data quality issues.
  - `relational-analysis`: relationship validation, join selection, cardinality, orphan records and
    prevention of double-counting.
  - `data-visualization`: chart selection, appropriate aggregation, readable visualizations and
    prevention of misleading charts.
- FR-11.2 Skills are discovered and invoked dynamically by the agent through the SDK's `Skill` tool,
  based on each skill's description and the user's request. No code path forces a skill.
- FR-11.3 Skills add methodology only. They keep the single-agent architecture and the four MCP
  tools unchanged, and they do not add tools, scripts or supporting files.
- FR-11.4 Skills are domain-agnostic. They contain no table, column or business names from any
  dataset, including the test and demo data.
- FR-11.5 Skill usage is a real activity event, shown distinctly from MCP tool calls (separate kind,
  label and styling, e.g. "Skill · relational-analysis" vs. "Tool · query_dataset"). The timeline
  tracks the outcome: a skill is marked **loaded** only when the Skill tool result succeeds. Rejected
  or failed invocations are shown as failed. An attempt alone is never shown as used.
- FR-11.6 Layer responsibilities (no duplicated instructions):
  - system prompt: role, grounding, untrusted data, language, tool contract;
  - skills: on-demand methodology;
  - MCP tools: capabilities, structured results and warnings;
  - Python validation: every security, SQL, relationship and data-integrity rule.
  The agent's behavior must stay safe if a skill is ignored or misapplied.

## 5. Technical requirements

### TR-1 Architecture
Clear separation: frontend ↔ REST/SSE API ↔ agent orchestration ↔ data layer. API contracts are
Pydantic models. A single FastAPI process with no extra infrastructure.

### TR-2 API (indicative)
- `POST /api/workspaces` (multipart upload) → workspace overview
- `GET /api/workspaces/{id}` → overview (tables, findings, relationships) and conversation
- `DELETE /api/workspaces/{id}`
- `POST /api/workspaces/{id}/relationships`, `PATCH .../relationships/{rid}`
- `GET /api/workspaces/{id}/suggestions`
- `POST /api/workspaces/{id}/chat` → SSE stream
- `POST /api/workspaces/{id}/reset`
- `GET /api/health`

### TR-3 SQL guardrails (shared by `query_dataset` and `create_chart`)
- Parse with sqlglot (DuckDB dialect). Reject unparsable SQL, multiple statements and any non-query
  root.
- Allow only references to workspace tables and in-query CTEs. Reject table functions,
  string-literal or path table references, and denylisted functions (file, network, environment,
  settings, extensions).
- Rejected relationships cannot be bypassed. Every equality or `IN`-subquery predicate (in `ON`,
  `USING`, `WHERE` or `HAVING`, at any nesting level) is resolved through aliases, CTEs, derived
  tables, subqueries and set operations to its base table columns. A predicate whose sides resolve
  to the two columns of a rejected relationship rejects the query.
- **Conservative enforcement:** if a query references both tables of a rejected relationship
  (directly or through CTEs or subqueries) and any join predicate, `NATURAL` join or column lineage
  between them cannot be resolved with certainty, the query is rejected with an actionable message.
- Warnings are attached for joins on unconfirmed relationships, joins with no known relationship, and
  joins whose verified cardinality is N:M.
- DuckDB connection per workspace: in-memory, `enable_external_access=false`, extension autoload and
  autoinstall disabled, `memory_limit` and `threads` set, then `lock_configuration=true`.
- Query timeout (default 15 s) via `interrupt()`. Row caps: agent 100, UI 500, chart 200. SQL length
  capped.
- Guard and DuckDB errors are returned to the agent as actionable tool errors.

### TR-4 Agent configuration and safety
- Model configurable via env (default: latest Sonnet). `max_turns` is bounded.
- Effective tools are exactly the built-in `Skill` tool and the four `mcp__data__*` tools. All other
  built-in tools (file, shell, web, subagent, notebook, todo) are excluded from the tool list,
  listed in `disallowed_tools`, and blocked by a `PreToolUse` hook that allows only `Skill` (for the
  three listed skills) and the four MCP tools. `strict_mcp_config` ignores every other MCP
  configuration.
- The CLI's bundled skills and built-in plugins are disabled, non-essential CLI network traffic is
  disabled, and the SDK version (which bundles the CLI) is pinned.
- User messages beginning with `/` are neutralized before reaching the SDK, so they cannot trigger
  CLI slash commands. The displayed message is unchanged.
- Skills are loaded only from the bundled local plugin directory (`plugins` option) with an
  explicit `skills` list of the three names. `setting_sources=[]`, so no user, project or local
  settings, `CLAUDE.md`, hooks or other skills are loaded.
- Each workspace's agent runs with its own temporary working directory and its own Claude config
  directory (`CLAUDE_CONFIG_DIR`). Sessions, auto memory and any CLI state stay isolated and are
  deleted with the workspace. Conversation reset clears that workspace's agent session state.
- `SKILL.md` files have no `allowed-tools` frontmatter, no supporting files and no file or script
  references, so skills cannot widen permissions or require filesystem access.
- The integration follows the official Agent SDK documentation (Agent Skills, plugins, permissions,
  Python `ClaudeAgentOptions`). It is verified by a startup self-check of the session `init` message
  (exact tools, skills, plugins and MCP servers). The check fails closed and aborts the turn on any
  mismatch. It is also verified by offline tests that run the real bundled CLI against a mock API.
- The system prompt includes grounding, relationship, language and untrusted-data rules. Tool
  results return data in structured JSON fields. Long cell values are truncated in tool payloads.

### TR-5 Isolation, concurrency and lifecycle
Each workspace has its own DuckDB connection, agent client, relationships and transcript, accessible
only by workspace ID. Concurrent chat requests on one workspace are rejected (409). There is a global
cap on active workspaces (default 20). A background sweeper expires idle workspaces, and the app
lifespan shutdown releases all resources.
Resources are released only once nothing is still using them:
- cancelling a turn interrupts any running DuckDB query and waits for it to finish;
- workspace expiry, replacement, deletion and shutdown first cancel and await the running turn and
  any in-flight queries. Only then are the agent client closed, the DuckDB connection closed and the
  temp directory removed;
- a query never runs on a closed connection, and a cleanup never deletes files a running CLI
  process still uses.

### TR-6 Errors and logging
- Python `logging` with a consistent format and a level set from env. There is no `print`.
- Logs must not expose API keys or other secrets, sensitive uploaded data, raw CSV records, cell
  values, sample rows or query result rows. Log metadata only: workspace ID, file and table names,
  row/column counts, tool names, durations, status and error types.
- Raw SQL is never logged at any level, because it can contain literal data values. Logs record
  a SQL fingerprint (a short hash), its length, the referenced tables and the guard outcome.
- User-facing errors are short and actionable and never include stack traces or secrets. The
  frontend shows error states for upload, streaming and network failures.

### TR-7 Configuration and secrets
Env vars documented in `.env.example`: `ANTHROPIC_API_KEY`, `MODEL`, limits, TTL, CORS origin and
`LOG_LEVEL`. `.env` is git-ignored.

### TR-8 Testing
- Unit tests:
  - SQL guard, with many negative cases: file reads, replacement scans, `glob`, ATTACH, COPY,
    SET/PRAGMA, multi-statement, DDL/DML and rejected-relationship joins.
  - Ingestion: UTF-8, BOM and Windows-1255 encodings, semicolon delimiters, Hebrew headers and
    values, preserved leading zeros, and no data modification.
  - Profiling, relationship detection and chart spec validation.
  - Logging hygiene: no cell values, result rows or raw SQL (including SQL with literal values)
    appear in log output at any level.
  - Rejected-relationship bypass attempts are blocked: aliases, CTEs, nested CTEs, derived tables,
    `IN`/`EXISTS` subqueries, `USING`, `NATURAL`, `WHERE`-style joins, casts, and set operations.
    Unresolvable cases are rejected.
  - Strict cardinality: a key with a single duplicate is not "one"-side unique.
  - Single-column CSV ingestion.
  - Deterministic suggestion refresh after relationship changes.
  - Lifecycle: cleanup during a running query waits for it, and cancellation interrupts it.
  - Skill lint: each of the three `SKILL.md` files exists, has valid `name` and `description`
    frontmatter, has no `allowed-tools`, references no files or scripts, stays under a size budget
    and contains no sample-domain terms.
  - Agent options: the options builder produces the exact tool allow-list, disallowed list,
    `setting_sources=[]`, plugin path, skills list, hardening settings, isolated `cwd` and
    `CLAUDE_CONFIG_DIR`. The PreToolUse gate denies every unexpected tool or skill; slash
    neutralization works.
- Integration tests: API endpoints via the FastAPI TestClient; MCP tools against a real workspace;
  the SSE event sequence with a stubbed agent; resource release on expiry and replacement; a
  conversation reset that keeps tables, profiles and relationships.
- Agent runtime tests: the real bundled CLI runs against a local mock Messages API (offline, no
  paid calls). They check the init self-check, that no CLAUDE.md, settings or other skills leak into
  requests, skill + MCP tool sequences, rejection of forbidden tools and skills, session resume, reset
  and cross-workspace isolation, and cleanup.
- Live agent evals make paid API calls and are **disabled by default**. They run only with
  `pytest -m eval` and `RUN_LIVE_EVALS=1`, after explicit approval. No default test or script contacts
  the Anthropic API. On the fixture data, measured against the ground truth, they check that
  the agent:
  - uses tools before answering;
  - reports numbers within tolerance;
  - joins correctly without double-counting and never uses rejected relationships;
  - creates charts when asked and handles follow-ups;
  - answers Hebrew questions in Hebrew;
  - ignores instructions embedded in CSV content (a prompt-injection fixture);
  - starts a session whose `init` message lists exactly the expected tools and the three skills;
  - invokes relevant skills for representative requests (measured and reported, not forced) and
    never calls a tool outside the allow-list;
  - still produces correct answers, with the Python guardrails holding, when skills are disabled
    (control run).
- Frontend: Vitest + React Testing Library for upload, relationship review, a chat message with SQL,
  table and chart, SSE event handling and RTL message rendering.

### TR-9 Documentation
The README covers an overview, features, an architecture diagram, setup for backend and frontend on
Windows, macOS and Linux, configuration, testing, the security model, a demo walkthrough with
example questions (English and Hebrew) and screenshots.

## 6. Non-functional requirements
- Runs locally with two commands.
- The first streamed event arrives within about 1 s of sending a question.
- The codebase stays small and readable, with minimal dependencies and no unnecessary abstractions.

## 7. Acceptance criteria (summary)
- Uploading works for 1–5 CSVs, including UTF-8, BOM and Windows-1255 files,
  semicolon delimiters and Hebrew data, with the original values preserved.
- The overview and data quality findings appear.
- Relationships can be confirmed, modified, rejected or added, and rejected ones are never used.
- English and Hebrew questions that need JOINs or CTEs return grounded answers in the question's
  language, with the executed SQL, tables and charts.
- Activity streams live, and follow-ups work.
- A conversation reset keeps the tables, profiles and relationships. Workspace replacement and
  expiry release all resources.
- Logs contain no secrets or raw data.
- The three Agent Skills load through the SDK, appear in the activity stream when used, and the
  agent's effective tools are exactly `Skill` plus the four MCP tools.
- Guardrail, ingestion and eval tests pass, and the README is updated.
- Single-column CSVs load correctly.
- Relationship confidence and verified cardinality are shown separately. Near-unique keys are not
  treated as unique.
- Rejected relationships cannot be used through aliases, CTEs, derived tables or subqueries.
  Unverifiable cases are rejected.
- Suggested questions refresh deterministically after relationship changes, with no extra AI calls.
- The activity timeline distinguishes skills from tools and shows skill outcomes.
- The UI and README disclose what data is sent to Anthropic.
- Cancellation, reset and cleanup never release resources that a running query or CLI process still uses.
- Raw SQL and data values never appear in logs.
