# AI Data Analyst Agent

Load one to five related CSV files, review how the tables connect, and ask questions in English or
Hebrew. A single Claude agent answers by inspecting the data and running read-only SQL. Every answer
comes with the SQL that actually ran, the result table and, when useful, an interactive chart.

- **Backend:** Python 3.12, FastAPI, Claude Agent SDK, DuckDB, Pandas, sqlglot, Pydantic (managed with `uv`)
- **Frontend:** Next.js (App Router), TypeScript, Tailwind CSS, Recharts
- **Runs locally.** Data is kept in memory only, with no database, auth or extra infrastructure.

## Features

- **Upload 1–5 CSVs** (UTF-8, UTF-8 with BOM or Windows-1255; comma, semicolon, tab or pipe delimited;
  single-column files supported).
- **Lossless ingestion.** Values are never trimmed, cleaned, deduplicated or imputed. Columns only get
  a numeric, date or boolean type when every value converts exactly, so identifiers like `00123`
  stay text. Data quality issues are reported, not fixed.
- **Automatic overview:** types, semantic roles, missing values, duplicates, statistics, sample rows
  and data quality findings.
- **Relationship detection and review.** Single-column relationships come with a heuristic confidence
  score, a strictly verified cardinality (1:1, 1:N or N:M) and evidence (overlap, duplicates, orphans,
  null keys). You can confirm, reject, edit or add them. **Rejected relationships cannot be used by the
  agent**; the SQL guard enforces this, including through aliases, CTEs, subqueries, USING and NATURAL.
- **Agent analysis** with four tools (`inspect_dataset`, `inspect_relationships`, `query_dataset`,
  `create_chart`) and three on-demand Agent Skills (`data-analysis`, `relational-analysis`,
  `data-visualization`). The agent decides which to use.
- **Live activity stream** over Server-Sent Events: skills loaded, tools run, durations, errors and
  answer text as it arrives. Nothing is simulated.
- **Grounded results:** executed SQL with a copy button, join warnings, sortable result tables and
  Recharts charts (bar, line, area, pie, scatter).
- **Suggested questions:** one tool-less AI call with a deterministic fallback, refreshed without AI
  when you change relationships.
- **Follow-up questions**, conversation reset (keeps data and relationships) and workspace replacement.
- **English UI.** Questions can be English or Hebrew, and answers come back in the language of the
  question with right-to-left rendering.

## Architecture

The backend runs one **Claude Agent SDK** agent per workspace. The agent has no file, shell or web
access. Its only capabilities are four in-process **MCP tools** over a per-workspace **DuckDB**
database, plus three **Agent Skills** (Markdown methodology files packaged as a local SDK plugin)
that it loads on demand. Every number, table and chart shown to the user comes from a real tool
execution, and tool activity streams to the browser over Server-Sent Events.

```text
Next.js UI ──REST/SSE──▶ FastAPI (api/) ──▶ agent/ ──▶ Claude Agent SDK (bundled CLI)
                               │               │            │  tools: Skill + 4 MCP tools
                               │               ▼            ▼
                               └──────────▶ data/  ◀── MCP tools (in-process)
                                     ingestion · DuckDB (hardened) · profiling ·
                                     relationships · SQL guard · charts
```

**Where things happen (all paths under `backend/`):**

| Question | Answer |
|---|---|
| Where does a question enter the agent? | `api/chat.py` creates an `AgentTurn` and streams its events as SSE |
| Where is the agent run? | `agent/engine.py`: `AgentTurn.start()` → `_run()` → `_ask_claude()` opens a `ClaudeSDKClient`, submits the question and maps SDK messages to events |
| Where is the SDK configured? | `agent/configuration.py`: `build_agent_options` (the only place options are built), plus the tool gate and the init self-check |
| Where are the tools registered? | `agent/tools.py`: `create_data_server` builds the in-process MCP server (`inspect_dataset`, `inspect_relationships`, `query_dataset`, `create_chart`), passed to the SDK as `mcp_servers={"data": ...}` |
| Where are the skills registered? | `agent/skills_plugin/` is a local SDK plugin with three `SKILL.md` files; `build_agent_options` loads it and allows only these skills |
| Where are sessions resumed? | The SDK keeps the conversation. `engine.py` stores the result's `session_id` on the workspace and passes it back as `resume` on the next question |
| Where does data analysis run? | Inside the MCP tool handlers: SQL is validated by `data/sql_guard.py` and executed on the workspace's hardened DuckDB (`data/database.py`) |
| Where is workspace state? | `workspace.py`: per-workspace DuckDB connection, profiles, relationships, transcript, session id, idle expiry and cleanup |
| Where is the system prompt? | `agent/prompts.py` (rules only; methodology lives in the skills) |

**Security model (summary)**

- The agent's tools are exactly `Skill` plus the four `mcp__data__*` tools.
  - File, shell, web and subagent tools are disabled.
  - A `PreToolUse` allow-list gate denies anything else.
  - A fail-closed init self-check aborts the turn if the CLI reports any other tool, skill, plugin or MCP server.
- Each workspace gets its own temporary `cwd` and Claude config directory.
  - `setting_sources=[]` and `strict_mcp_config`.
  - Bundled skills and built-in plugins are disabled.
  - User messages starting with `/` are sent as text.
- SQL has two layers of protection:
  - sqlglot AST validation: a single SELECT/WITH over workspace tables only, with no table functions, file paths or denylisted functions.
  - A hardened DuckDB: no external access or extensions, locked configuration, memory and thread limits, timeout via `interrupt()`, row caps.
- CSV content, column names and tool results are treated as untrusted data.
- Logs carry metadata only: never secrets, cell values, result rows or raw SQL (a SQL fingerprint is logged instead).

## Setup

Prerequisites: Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node.js 20+ with npm.

**1. Configure your Anthropic API key.** Copy the example file and replace the placeholder with
your key from the [Anthropic Console](https://console.anthropic.com/). `.env` is git-ignored; never
commit it.

```bash
cp .env.example .env            # Windows (PowerShell): Copy-Item .env.example .env
# then edit .env:  ANTHROPIC_API_KEY=sk-ant-...
```

**2. Start the backend** on http://localhost:8010:

```bash
cd backend
uv sync
uv run uvicorn main:app --port 8010 --reload
```

**3. Start the frontend** on http://localhost:3001, in a second terminal:

```bash
cd frontend
npm install
npm run dev                     # production: npm run build && npm start
```

Open http://localhost:3001. The backend reads `.env` from the repository root and, by default,
accepts requests from `http://localhost:3001`; the frontend calls `http://localhost:8010`. To use
other ports, set `CORS_ORIGIN` in `.env` and `NEXT_PUBLIC_API_URL` in `frontend/.env.local`.
Without `ANTHROPIC_API_KEY` the app still loads data, profiles tables, detects relationships and
shows heuristic suggestions, but it cannot answer questions.

### Run with Docker

The quickest way to run the app on another computer needs only Git and
[Docker](https://docs.docker.com/get-docker/) (Docker Desktop or Docker Engine with Compose v2):

```bash
git clone https://github.com/talluvton/ai-data-analyst-agent.git
cd ai-data-analyst-agent
cp .env.example .env            # then set ANTHROPIC_API_KEY in .env
docker compose up --build -d    # backend: http://localhost:8010 · frontend: http://localhost:3001
docker compose down             # stop and remove the containers
```

Or use the scripts in `scripts/`. They check that Docker is installed and running, that `.env`
exists and that ports 3001 and 8010 are free, then build, start, wait until both services are
healthy and print the URL. The stop scripts stop only this project's containers.

| OS | Start | Stop |
|---|---|---|
| Windows (PowerShell) | `powershell -ExecutionPolicy Bypass -File scripts\start.ps1` | `powershell -ExecutionPolicy Bypass -File scripts\stop.ps1` |
| macOS / Linux | `bash scripts/start.sh` | `bash scripts/stop.sh` |

Open http://localhost:3001 once `docker compose ps` shows both services as `healthy`. Compose
passes `.env` to the backend container at runtime only; the key is never copied into an image. The
backend image contains the Claude Agent SDK with its bundled Claude Code CLI, the Agent Skills and
DuckDB. Data stays in memory, so `docker compose down` (or a restart) discards all workspaces.

> **Platform status:** the Docker setup and scripts were tested on Windows (Docker Desktop). macOS
> (including Apple Silicon) and Linux have not been verified on native machines yet. All images and
> locked dependencies are available for `linux/amd64` and `linux/arm64`, so they are expected to work.

### Configuration

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | – | Required for the agent and AI suggestions |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8010` | Backend URL used by the frontend (`frontend/.env.local`) |
| `MODEL` | `claude-sonnet-5-5` | Model used by the agent |
| `AI_SUGGESTIONS` | `true` | Use one AI call for suggested questions (heuristics otherwise) |
| `CORS_ORIGIN` | `http://localhost:3001` | Allowed frontend origin |
| `MAX_FILE_MB` / `MAX_TOTAL_MB` | `50` / `200` | Upload size limits |
| `MAX_COLUMNS` / `MAX_ROWS` | `200` / `2000000` | Table shape limits |
| `QUERY_TIMEOUT_S` | `15` | Per-query timeout |
| `DUCKDB_MEMORY_LIMIT` / `DUCKDB_THREADS` | `512MB` / `2` | DuckDB resource limits |
| `WORKSPACE_TTL_MIN` / `MAX_WORKSPACES` | `60` / `20` | Idle expiry and concurrent workspace cap |
| `AGENT_MAX_TURNS` | `20` | Upper bound on agent steps per question |
| `LOG_LEVEL` | `INFO` | Log level |

## Privacy

To answer questions, the backend sends the following to Anthropic's API:
- your questions;
- table and column names;
- data profiles, including up to five sample rows per table;
- the results of queries the agent runs.

Uploaded files stay on your machine, in memory, until the workspace is deleted or expires. The UI
shows this notice next to the upload area and the question box.

## Testing

```bash
cd backend
uv run pytest                      # unit + integration, fully offline (no paid calls)
uv run ruff check . && uv run ruff format --check . && uv run mypy

cd frontend
npm test && npm run lint && npm run typecheck && npm run build
```

The backend suite includes:
- the SQL guard (about 80 positive and negative cases, including rejected-relationship bypass attempts);
- ingestion: encodings, Hebrew, leading zeros and no modification of values;
- DuckDB hardening, timeouts and cancellation;
- profiling, relationships and charts;
- ground-truth reproduction;
- logging hygiene;
- the REST API and resource cleanup;
- **agent turns through the real bundled Claude Code CLI against a local mock Messages API**
  (`tests/support/mock_anthropic.py`, marker `cli`). These verify streaming, skill and tool events,
  sandboxing, session resume and reset, slash-command neutralization and the fail-closed init check,
  without network access or cost.

**Live agent evaluations** (`tests/evals`) call the real model and cost money. They are disabled by
default and run only with both the marker and an explicit opt-in:

```bash
RUN_LIVE_EVALS=1 uv run pytest -m eval
```

They upload the e-commerce test fixtures, check answers against `tests/fixtures/ground_truth.json`
and cover:
- double-counting;
- rejected relationships;
- charts and follow-ups;
- Hebrew answers;
- prompt injection inside CSV content.

**Test fixtures.** `backend/tests/fixtures/ecommerce/` (500 customers, 60 products, 4,000 orders,
8,971 order items) is used only by automated tests and evals; the app never loads it. It is synthetic,
generated deterministically by `uv run python -m tests.fixtures.generate` (seed 42), and contains
intentional quality issues: missing regions, a leading-zero customer code, 8 duplicate rows, 15 orphan
product keys, mixed decimal formats, and an order-level shipping cost that double-counts if summed
after joining order items.

## Example: `demo-data/`

`demo-data/` contains two small CSV files: `customers.csv` (10 customers) and `orders.csv`
(28 orders). [`docs/manual-testing.md`](docs/manual-testing.md) lists five example questions with
independently calculated expected answers.

1. Open http://localhost:3001 and upload both files.
2. Review the table overview, then open **Relationships** and confirm the detected
   `orders.customer_id → customers.customer_id` (1:N) relationship.
3. Ask "What is the total revenue by region? Show it as a bar chart." The agent joins the two
   tables, answers with the totals (East 801.00, North 791.96, West 447.00, South 382.00) and shows
   a bar chart. The same question in Hebrew, "מה סך ההכנסות לפי אזור? הצג כתרשים עמודות", gets a
   Hebrew answer with the same numbers.
4. Expand **SQL executed** and **Agent activity** to see the query that ran and the skills and tools
   the agent used.

## Project layout

```text
backend/
  main.py        FastAPI app (config.py, errors.py, logging_config.py alongside)
  workspace.py   in-memory workspace state, expiry and cleanup
  agent/         engine.py (agent turns), configuration.py (SDK options and sandbox), prompts.py,
                 tools.py (MCP tools), suggestions.py, skills_plugin/ (Agent Skills)
  api/           REST + SSE routes (thin)
  data/          CSV ingestion, hardened DuckDB, profiling, relationships, SQL guard, charts
  models/        Pydantic API and tool models
  tests/         unit, integration (incl. real CLI + mock API), opt-in live evals, fixtures
frontend/        Next.js app: app/, components/, lib/ (API client, SSE, chat state), tests/
demo-data/       two small CSV files for manual testing
docs/            manual testing guide with expected answers
scripts/         Docker start/stop scripts (PowerShell and Bash)
```

See `requirements.md` for the full specification and `CLAUDE.md` for contributor rules.
