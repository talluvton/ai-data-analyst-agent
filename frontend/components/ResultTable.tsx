"use client";

import { useMemo, useState } from "react";

import { compareCells, formatCell } from "@/lib/format";
import type { QueryArtifact } from "@/lib/types";

import { cx } from "./ui";

export function ResultTable({ query }: { query: QueryArtifact }) {
  const [sort, setSort] = useState<{ column: string; desc: boolean } | null>(null);
  const rows = useMemo(() => {
    if (!sort) return query.rows;
    const sorted = [...query.rows].sort((a, b) => compareCells(a[sort.column] ?? null, b[sort.column] ?? null));
    return sort.desc ? sorted.reverse() : sorted;
  }, [query.rows, sort]);

  if (query.rows.length === 0) {
    return <p className="rounded-lg bg-slate-50 px-3 py-4 text-center text-xs text-slate-500">The query returned no rows.</p>;
  }
  const numeric = new Set(query.columns.filter((c) => query.rows.some((r) => typeof r[c] === "number")));
  return (
    <div>
      <div className="max-h-80 overflow-auto rounded-lg border border-slate-200">
        <table className="w-full text-start text-xs">
          <thead className="sticky top-0 z-10 bg-slate-50 text-[11px] text-slate-500 shadow-[inset_0_-1px_0_var(--color-slate-200)]">
            <tr>
              {query.columns.map((c) => {
                const active = sort?.column === c;
                return (
                  <th
                    key={c}
                    scope="col"
                    aria-sort={active ? (sort.desc ? "descending" : "ascending") : "none"}
                    className={cx("whitespace-nowrap px-3 py-2 font-semibold", numeric.has(c) ? "text-end" : "text-start")}
                  >
                    <button
                      type="button"
                      dir="auto"
                      className="inline-flex items-center gap-1 hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-brand-500"
                      onClick={() => setSort(active && !sort.desc ? { column: c, desc: true } : { column: c, desc: false })}
                    >
                      {c} {active ? (sort.desc ? "↓" : "↑") : ""}
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {rows.map((row, i) => (
              <tr key={i} className="hover:bg-slate-50/70">
                {query.columns.map((c) => {
                  const value = row[c] ?? null;
                  return (
                    <td
                      key={c}
                      dir="auto"
                      className={cx("whitespace-nowrap px-3 py-1.5 text-slate-700", typeof value === "number" && "text-end tabular-nums")}
                    >
                      {value === null ? <span className="italic text-slate-400">null</span> : formatCell(value)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {query.truncated && (
        <p className="mt-1.5 text-xs text-slate-500">Showing the first {query.row_count} rows; the full result is larger.</p>
      )}
    </div>
  );
}
