// TypeScript mirrors of the backend Pydantic models (backend/app/models). Keep in sync.

export type SemanticType = "numeric" | "categorical" | "datetime" | "text" | "boolean" | "identifier";

export interface ColumnProfile {
  name: string;
  db_type: string;
  semantic_type: SemanticType;
  missing_count: number;
  missing_pct: number;
  distinct_count: number;
  min: string | number | null;
  max: string | number | null;
  mean: number | null;
  notes: string[];
}

export type FindingKind =
  | "missing_values"
  | "duplicate_rows"
  | "orphan_keys"
  | "mixed_format"
  | "leading_zeros"
  | "decimal_comma"
  | "renamed_column"
  | "constant_column";

export interface QualityFinding {
  severity: "info" | "warning";
  table: string;
  column: string | null;
  kind: FindingKind;
  message: string;
  count: number | null;
}

export type CellValue = string | number | boolean | null;
export type Row = Record<string, CellValue>;

export interface TableProfile {
  table_name: string;
  display_name: string;
  encoding: "utf-8" | "utf-8-sig" | "windows-1255";
  delimiter: string | null;
  row_count: number;
  column_count: number;
  duplicate_row_count: number;
  columns: ColumnProfile[];
  sample_rows: Row[];
}

export type Cardinality = "1:1" | "1:N" | "N:M";
export type RelationshipStatus = "suggested" | "confirmed" | "rejected";

export interface RelationshipEvidence {
  name_score: number;
  type_compatible: boolean;
  overlap_pct: number;
  parent_uniqueness_pct: number;
  child_uniqueness_pct: number;
  parent_duplicate_keys: number;
  child_duplicate_keys: number;
  orphan_count: number;
  null_count: number;
}

export interface Relationship {
  id: string;
  from_table: string;
  from_column: string;
  to_table: string;
  to_column: string;
  cardinality: Cardinality;
  confidence: number;
  status: RelationshipStatus;
  origin: "detected" | "manual";
  evidence: RelationshipEvidence;
}

export interface RelationshipCreate {
  from_table: string;
  from_column: string;
  to_table: string;
  to_column: string;
}

export interface RelationshipUpdate {
  status?: RelationshipStatus;
  from_column?: string;
  to_column?: string;
}

export interface WorkspaceOverview {
  workspace_id: string;
  created_at: string;
  tables: TableProfile[];
  findings: QualityFinding[];
  relationships: Relationship[];
}

export type ChartType = "bar" | "line" | "area" | "pie" | "scatter";

export interface ChartSeries {
  key: string;
  label: string;
}

export interface ChartSpec {
  chart_type: ChartType;
  title: string;
  x_key: string;
  series: ChartSeries[];
  data: Row[];
  x_label: string | null;
  y_label: string | null;
  truncated: boolean;
}

export interface QueryArtifact {
  type: "query";
  id: string;
  tool: "query_dataset" | "create_chart";
  sql: string;
  purpose: string | null;
  columns: string[];
  rows: Row[];
  row_count: number;
  truncated: boolean;
  duration_ms: number;
  warnings: string[];
}

export interface ChartArtifact {
  type: "chart";
  id: string;
  query_id: string;
  spec: ChartSpec;
}

export type Artifact = QueryArtifact | ChartArtifact;

export type ActivityStatus = "running" | "ok" | "error" | "loaded" | "failed";

export interface ActivityItem {
  id: string;
  kind: "tool" | "skill";
  name: string;
  status: ActivityStatus;
  summary: string | null;
  duration_ms: number | null;
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  activity: ActivityItem[];
  artifacts: Artifact[];
  error: string | null;
}

export interface WorkspaceState {
  overview: WorkspaceOverview;
  messages: Message[];
}

export interface Suggestion {
  question: string;
  tables: string[];
  source: "ai" | "heuristic";
}

export interface SuggestionsResponse {
  suggestions: Suggestion[];
}

export type StreamEvent =
  | { event: "turn_started"; data: { message_id: string; user_message_id: string } }
  | { event: "skill_started"; data: { call_id: string; name: string } }
  | {
      event: "skill_completed";
      data: { call_id: string; name: string; status: "loaded" | "failed"; summary: string | null };
    }
  | { event: "tool_started"; data: { call_id: string; tool: string; summary: string | null } }
  | {
      event: "tool_completed";
      data: {
        call_id: string;
        tool: string;
        status: "ok" | "error";
        duration_ms: number;
        summary: string | null;
      };
    }
  | { event: "artifact"; data: Artifact }
  | { event: "text_delta"; data: { text: string } }
  | { event: "turn_completed"; data: { message: Message } }
  | { event: "error"; data: { code: string; message: string } };

export interface ErrorDetail {
  file?: string | null;
  message: string;
}
