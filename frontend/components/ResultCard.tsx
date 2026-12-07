"use client";

import type { ReactNode } from "react";

import { formatDuration, formatNumber, TOOL_LABELS } from "@/lib/format";
import type { ChartArtifact, QueryArtifact } from "@/lib/types";

import { ChartView } from "./ChartView";
import { ResultTable } from "./ResultTable";
import { CopySqlButton, SqlBlock } from "./SqlBlock";
import { Icon } from "./ui";

export interface ResultGroup {
  key: string;
  /** Every execution of this SQL statement, in order. */
  queries: QueryArtifact[];
  chart: ChartArtifact | undefined;
}

function Disclosure({ label, icon, children }: { label: string; icon: "code" | "table"; children: ReactNode }) {
  return (
    <details className="group border-t border-slate-100">
      <summary className="flex cursor-pointer select-none items-center gap-1.5 px-4 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900">
        <Icon name="chevron" className="chevron size-3.5 text-slate-400 transition-transform" />
        <Icon name={icon} className="size-3.5 text-slate-400" />
        {label}
      </summary>
      <div className="px-4 pb-4">{children}</div>
    </details>
  );
}

/** A result shown inside an answer: the chart or table first, with its SQL one click away. */
export function ResultCard({ group }: { group: ResultGroup }) {
  const { queries, chart } = group;
  // Prefer the analysis query for the table: it carries the larger UI row cap.
  const table = queries.find((q) => q.tool === "query_dataset") ?? queries[queries.length - 1];
  const last = queries[queries.length - 1];
  const warnings = [...new Set(queries.flatMap((q) => q.warnings))];
  const title = chart?.spec.title ?? table.purpose ?? "Query result";
  const tools = [...new Set(queries.map((q) => TOOL_LABELS[q.tool] ?? q.tool))];

  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-card">
      <header className="flex items-start justify-between gap-3 px-4 pb-2 pt-3">
        <div className="min-w-0">
          <h3 dir="auto" className="truncate text-sm font-semibold text-slate-900">
            {title}
          </h3>
          <p className="mt-0.5 text-xs text-slate-500">
            {formatNumber(table.row_count)} {table.row_count === 1 ? "row" : "rows"}
            {table.truncated ? " (truncated)" : ""} · {formatDuration(last.duration_ms)}
            {queries.length > 1 && ` · ran ${queries.length}× (${tools.join(", ")})`}
          </p>
        </div>
        <CopySqlButton sql={last.sql} />
      </header>
      {warnings.length > 0 && (
        <ul className="mx-4 mb-2 space-y-1 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          {warnings.map((w) => (
            <li key={w} dir="auto" className="flex gap-1.5">
              <Icon name="alert" className="mt-px size-3.5 shrink-0 text-amber-600" />
              <span>{w}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="px-4 pb-4 pt-1">
        {chart ? <ChartView spec={chart.spec} /> : <ResultTable query={table} />}
      </div>
      {chart && (
        <Disclosure label="Data table" icon="table">
          <ResultTable query={table} />
        </Disclosure>
      )}
      <Disclosure label="SQL executed" icon="code">
        <SqlBlock sql={last.sql} />
      </Disclosure>
    </section>
  );
}
