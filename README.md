# AI Data Analyst Agent

An interactive AI agent for analyzing CSV datasets using natural language.

Users can upload a CSV file, ask questions about the data, continue with follow-up questions, and request visualizations. The agent uses **Claude Agent SDK** and dynamically decides which tools to use based on the user's request.

## How It Works

```text
User uploads CSV
        ↓
User asks a question
        ↓
Claude Agent
        ↓
Decides what information or analysis is needed
        ↓
Chooses and calls the appropriate MCP tool
        ↓
Receives the tool result
        ↓
Continues analyzing if needed
        ↓
Returns the final answer
        ↓
Creates a visualization when useful
```

The conversation is stateful, so follow-up questions can refer to previous answers without repeating the full context.

## Why It Is an Agent

The analysis flow is not hardcoded.

Claude decides at runtime:

- whether the dataset needs to be inspected
- which SQL analysis should be performed
- whether additional tool calls are required
- whether a visualization would improve the answer
- when enough information has been collected to respond

This creates an iterative **reason → act → observe → continue** workflow rather than a fixed request-response pipeline.

## Tools

The agent has three custom MCP tools:

### `inspect_dataset`

Inspects the uploaded CSV and returns metadata such as columns, data types, missing values, row count, and sample records.

### `query_dataset`

Executes read-only SQL queries against the dataset using **DuckDB**.

The agent generates the SQL dynamically according to the user's question.

### `create_chart`

Creates a visualization from the analyzed data using **Matplotlib**.

Supported chart types:

- Bar
- Line
- Pie
- Scatter

## Architecture

```text
Gradio UI
    ↓
Claude Agent SDK
    ↓
Claude
    ↓
MCP Tools
 ┌───────────────┬───────────────┬──────────────┐
 │               │               │              │
inspect_dataset  query_dataset   create_chart
 │               │               │
 └───────────────┴───────────────┘
                 ↓
       Pandas + DuckDB + Matplotlib
                 ↓
                CSV
```

## Tech Stack

- Python
- Claude Agent SDK
- Claude
- MCP
- Gradio
- Pandas
- DuckDB
- Matplotlib
- uv

## Run Locally

Install dependencies:

```bash
uv sync
```

Create a `.env` file:

```env
ANTHROPIC_API_KEY=your_api_key_here
```

Run the application:

```bash
uv run python src/main.py
```

## Project Structure

```text
src/
├── main.py
├── agent.py
└── tools.py
```
