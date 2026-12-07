"use client";

import { useState } from "react";

import { formatCell, formatNumber } from "@/lib/format";
import type { QualityFinding, TableProfile } from "@/lib/types";

import { Icon, cx } from "./ui";

const ENCODING_LABEL = { "utf-8": "UTF-8", "utf-8-sig": "UTF-8 (BOM)", "windows-1255": "Windows-1255" } as const;

export function TableOverview({ tables, findings }: { tables: TableProfile[]; findings: QualityFinding[] }) {
  return (
    <div className="space-y-5">
      <QualityFindings findings={findings} />
      <section aria-label="Tables" className="space-y-2">
        {tables.map((table) => (
          <TableCard key={table.table_name} table={table} />
        ))}
      </section>
    </div>
  );
}

function FindingText({ finding: f }: { finding: QualityFinding }) {
  return (
    <span className="min-w-0 text-slate-700">
      <bdi className="font-mono text-[12.5px] font-medium text-slate-900">{f.table}</bdi>
      {f.column ? (
        <span className="font-mono text-[12.5px] text-slate-500">
          .<bdi>{f.column}</bdi>
        </span>
      ) : null}
      : {f.message}
    </span>
  );
}

function QualityFindings({ findings }: { findings: QualityFinding[] }) {
  if (findings.length === 0) {
    return (
      <p className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
        <Icon name="check" className="text-emerald-600" /> No data quality issues were detected.
      </p>
    );
  }
  const warnings = findings.filter((f) => f.severity === "warning");
  const infos = findings.filter((f) => f.severity === "info");
  return (
    <section aria-labelledby="quality-heading" className="rounded-lg border border-slate-200 bg-white">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
        <h3 id="quality-heading" className="text-sm font-semibold text-slate-900">
          Data quality
        </h3>
        <span className="text-xs text-slate-500">Reported, never changed</span>
      </header>
      <ul className="divide-y divide-slate-100 text-sm">
        {warnings.map((f, i) => (
          <li key={`w-${f.table}-${f.column}-${f.kind}-${i}`} className="flex gap-3 bg-amber-50/40 px-4 py-2.5">
            <Icon name="alert" label="Warning" className="mt-0.5 size-4 shrink-0 text-amber-600" />
            <FindingText finding={f} />
          </li>
        ))}
        {infos.map((f, i) => (
          <li key={`i-${f.table}-${f.column}-${f.kind}-${i}`} className="flex gap-3 px-4 py-2.5">
            <Icon name="info" label="Note" className="mt-0.5 size-4 shrink-0 text-slate-400" />
            <FindingText finding={f} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function TableCard({ table }: { table: TableProfile }) {
  const [open, setOpen] = useState(false);
  const [showSamples, setShowSamples] = useState(false);
  const delimiter =
    table.delimiter === null ? "single column" : `${table.delimiter === "\t" ? "tab" : `“${table.delimiter}”`} delimited`;
  return (
    <section className="rounded-lg border border-slate-200 bg-white">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center gap-3 rounded-lg px-4 py-3 text-start hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-brand-500"
      >
        <Icon name="chevron" className={cx("size-4 shrink-0 text-slate-400 transition-transform", open && "rotate-90")} />
        <span className="min-w-0 flex-1">
          <span className="block truncate font-mono text-sm font-semibold text-slate-900">{table.table_name}</span>
          <span className="block truncate text-xs text-slate-500">
            <bdi dir="ltr">{table.display_name}</bdi>
          </span>
        </span>
        <span className="shrink-0 text-xs tabular-nums text-slate-500">
          {formatNumber(table.row_count)} rows · {table.column_count} cols
        </span>
      </button>
      {open && (
        <div className="border-t border-slate-100 px-4 pb-4 pt-3">
          <p className="mb-2 text-xs text-slate-500">
            {ENCODING_LABEL[table.encoding]} · {delimiter}
            {table.duplicate_row_count > 0 && ` · ${formatNumber(table.duplicate_row_count)} duplicate rows`}
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-start text-xs">
              <thead className="text-[11px] uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="py-1.5 pe-3 text-start font-medium">Column</th>
                  <th className="py-1.5 pe-3 text-start font-medium">Type</th>
                  <th className="py-1.5 pe-3 text-end font-medium">Missing</th>
                  <th className="py-1.5 pe-3 text-end font-medium">Distinct</th>
                  <th className="py-1.5 text-start font-medium">Range / mean</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {table.columns.map((c) => (
                  <tr key={c.name}>
                    <td className="py-2 pe-3 font-mono text-slate-800">
                      <bdi>{c.name}</bdi>
                      {c.notes.length > 0 && (
                        <span title={c.notes.join("; ")} className="ms-1 text-amber-600">
                          *
                        </span>
                      )}
                    </td>
                    <td className="whitespace-nowrap py-2 pe-3 text-slate-600">
                      {c.semantic_type} <span className="font-mono text-[11px] text-slate-400">{c.db_type}</span>
                    </td>
                    <td className={cx("py-2 pe-3 text-end tabular-nums", c.missing_count > 0 ? "text-amber-700" : "text-slate-400")}>
                      {c.missing_count > 0 ? `${formatNumber(c.missing_count)} (${c.missing_pct}%)` : "–"}
                    </td>
                    <td className="py-2 pe-3 text-end tabular-nums text-slate-600">{formatNumber(c.distinct_count)}</td>
                    <td dir="auto" className="py-2 text-slate-600">
                      {c.min !== null ? `${formatCell(c.min)} – ${formatCell(c.max)}` : "–"}
                      {c.mean !== null ? ` · mean ${formatNumber(c.mean)}` : ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <button
            type="button"
            className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-brand-700 hover:text-brand-800"
            onClick={() => setShowSamples((v) => !v)}
            aria-expanded={showSamples}
          >
            <Icon name="chevron" className={cx("size-3.5 transition-transform", showSamples && "rotate-90")} />
            {showSamples ? "Hide sample rows" : "Show sample rows"}
          </button>
          {showSamples && <SampleRows table={table} />}
        </div>
      )}
    </section>
  );
}

function SampleRows({ table }: { table: TableProfile }) {
  const columns = table.columns.map((c) => c.name);
  return (
    <div className="mt-2 overflow-x-auto rounded-lg border border-slate-200">
      <table className="w-full text-start text-xs">
        <thead className="bg-slate-50 text-slate-500">
          <tr>
            {columns.map((c) => (
              <th key={c} dir="auto" className="whitespace-nowrap px-2.5 py-1.5 text-start font-medium">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {table.sample_rows.map((row, i) => (
            <tr key={i}>
              {columns.map((c) => (
                <td key={c} dir="auto" className="whitespace-nowrap px-2.5 py-1.5 text-slate-700">
                  {row[c] === null ? <span className="italic text-slate-400">null</span> : formatCell(row[c])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
