"use client";

import { useMemo, useState } from "react";

import type {
  Relationship,
  RelationshipCreate,
  RelationshipStatus,
  RelationshipUpdate,
  TableProfile,
} from "@/lib/types";

import { formatNumber } from "@/lib/format";

import { EDGE_STYLE, RelationshipDiagram } from "./RelationshipDiagram";
import { Badge, Button, EmptyState, ErrorBanner, Icon, Spinner, cx } from "./ui";

const STATUS_TONE = { confirmed: "brand", suggested: "slate", rejected: "rose" } as const;
const STATUS_TEXT = {
  confirmed: "confirmed",
  suggested: "suggested · validate before use",
  rejected: "rejected · never used",
} as const;

function LegendLine({ status }: { status: RelationshipStatus }) {
  const style = EDGE_STYLE[status];
  return (
    <svg aria-hidden width="22" height="6" className="shrink-0">
      <line x1="1" y1="3" x2="21" y2="3" stroke={style.stroke} strokeWidth={style.width} strokeDasharray={style.dash} strokeLinecap="round" opacity={style.opacity} />
    </svg>
  );
}

export interface RelationshipActions {
  update: (relId: string, body: RelationshipUpdate) => Promise<void>;
  add: (body: RelationshipCreate) => Promise<void>;
}

export function Relationships({
  tables,
  relationships,
  actions,
  locked,
}: {
  tables: TableProfile[];
  relationships: Relationship[];
  actions: RelationshipActions;
  locked: boolean;
}) {
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  const run = async (key: string, fn: () => Promise<void>) => {
    setPending(key);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The change could not be saved.");
    } finally {
      setPending(null);
    }
  };

  return (
    <div className="space-y-4">
      {tables.length > 1 && (
        <figure className="rounded-lg border border-slate-200 bg-white">
          <div className="px-2 py-3">
            <RelationshipDiagram tables={tables} relationships={relationships} />
          </div>
          <figcaption className="space-y-2 border-t border-slate-100 px-4 py-3 text-xs text-slate-600">
            <p className="flex flex-wrap gap-x-4 gap-y-1.5">
              {(["confirmed", "suggested", "rejected"] as const).map((s) => (
                <span key={s} className="inline-flex items-center gap-1.5">
                  <LegendLine status={s} /> {STATUS_TEXT[s]}
                </span>
              ))}
            </p>
            <p className="text-slate-500">
              1 / N mark each side of a join; <i>unique</i> keys were verified in the data and <i>ref</i> columns point to
              them. CSV files declare no constraints, so every key is inferred.
            </p>
          </figcaption>
        </figure>
      )}
      {locked && (
        <p className="text-xs text-slate-500">Relationships can be changed when the agent finishes answering.</p>
      )}
      {error && <ErrorBanner title="Change not saved" message={error} onDismiss={() => setError(null)} />}

      {relationships.length === 0 ? (
        <EmptyState title={tables.length > 1 ? "No relationships detected" : "Only one table loaded"}>
          {tables.length > 1 ? "Add one manually if two columns refer to the same entity." : "Relationships connect two or more tables."}
        </EmptyState>
      ) : (
        <ul className="space-y-3">
          {relationships.map((r) => (
            <RelationshipItem
              key={r.id}
              relationship={r}
              tables={tables}
              busy={pending === r.id}
              disabled={locked || pending !== null}
              onUpdate={(body) => run(r.id, () => actions.update(r.id, body))}
            />
          ))}
        </ul>
      )}

      {tables.length > 1 &&
        (adding ? (
          <RelationshipForm
            tables={tables}
            disabled={locked || pending !== null}
            busy={pending === "new"}
            onCancel={() => setAdding(false)}
            onSubmit={(body) =>
              run("new", async () => {
                await actions.add(body);
                setAdding(false);
              })
            }
          />
        ) : (
          <Button onClick={() => setAdding(true)} disabled={locked}>
            <Icon name="plus" /> Add relationship
          </Button>
        ))}
    </div>
  );
}

function RelationshipItem({
  relationship: r,
  tables,
  busy,
  disabled,
  onUpdate,
}: {
  relationship: Relationship;
  tables: TableProfile[];
  busy: boolean;
  disabled: boolean;
  onUpdate: (body: RelationshipUpdate) => void;
}) {
  const [editing, setEditing] = useState(false);
  const setStatus = (status: RelationshipStatus) => onUpdate({ status });
  const e = r.evidence;
  const evidence = [
    `${Math.round(r.confidence * 100)}% confidence`,
    `${e.overlap_pct}% overlap`,
    `${formatNumber(e.orphan_count)} orphans`,
    `${formatNumber(e.null_count)} null keys`,
    ...(r.origin === "manual" ? ["added manually"] : []),
  ].join(" · ");
  return (
    <li
      className={cx("rounded-lg border border-slate-200 p-4", r.status === "rejected" ? "bg-slate-50" : "bg-white")}
      data-testid={`relationship-${r.id}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className={cx("font-mono text-[13px] text-slate-800", r.status === "rejected" && "text-slate-500 line-through decoration-rose-300")}>
          <span className="text-slate-500">{r.from_table}.</span>
          <bdi className="font-semibold">{r.from_column}</bdi> <span className="font-sans text-slate-400">→</span>{" "}
          <span className="text-slate-500">{r.to_table}.</span>
          <bdi className="font-semibold">{r.to_column}</bdi>
        </p>
        <div className="flex items-center gap-1.5">
          <Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge>
          <Badge tone={r.cardinality === "N:M" ? "amber" : "slate"}>{r.cardinality}</Badge>
        </div>
      </div>
      <p className="mt-2 text-xs text-slate-500">{evidence}</p>
      {r.cardinality === "N:M" && (
        <p className="mt-1 text-xs text-amber-700">Neither side is unique: aggregate before joining.</p>
      )}
      {editing ? (
        <ColumnEditor
          relationship={r}
          tables={tables}
          disabled={disabled}
          onCancel={() => setEditing(false)}
          onSave={(body) => {
            onUpdate(body);
            setEditing(false);
          }}
        />
      ) : (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {r.status !== "confirmed" && (
            <Button variant="primary" disabled={disabled} onClick={() => setStatus("confirmed")}>Confirm</Button>
          )}
          {r.status !== "rejected" && (
            <Button variant="danger" disabled={disabled} onClick={() => setStatus("rejected")}>Reject</Button>
          )}
          {r.status === "rejected" && (
            <Button disabled={disabled} onClick={() => setStatus("suggested")}>Restore</Button>
          )}
          <Button variant="ghost" disabled={disabled} onClick={() => setEditing(true)}>Edit columns</Button>
          {busy && <Spinner className="size-3.5 text-brand-600" label="Saving" />}
        </div>
      )}
    </li>
  );
}

function columnsOf(tables: TableProfile[], table: string): string[] {
  return tables.find((t) => t.table_name === table)?.columns.map((c) => c.name) ?? [];
}

function ColumnEditor({
  relationship: r,
  tables,
  disabled,
  onSave,
  onCancel,
}: {
  relationship: Relationship;
  tables: TableProfile[];
  disabled: boolean;
  onSave: (body: RelationshipUpdate) => void;
  onCancel: () => void;
}) {
  const [fromColumn, setFromColumn] = useState(r.from_column);
  const [toColumn, setToColumn] = useState(r.to_column);
  return (
    <div className="mt-3 flex flex-wrap items-end gap-2">
      <ColumnSelect label={`${r.from_table} column`} value={fromColumn} options={columnsOf(tables, r.from_table)} onChange={setFromColumn} />
      <ColumnSelect label={`${r.to_table} column`} value={toColumn} options={columnsOf(tables, r.to_table)} onChange={setToColumn} />
      <Button
        variant="primary"
        disabled={disabled || (fromColumn === r.from_column && toColumn === r.to_column)}
        onClick={() => onSave({ from_column: fromColumn, to_column: toColumn })}
      >
        Save
      </Button>
      <Button variant="ghost" onClick={onCancel}>Cancel</Button>
    </div>
  );
}

function ColumnSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="flex flex-col text-xs text-slate-500">
      {label}
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="mt-1 rounded-lg border border-slate-300 bg-white px-2 py-1.5 font-mono text-sm text-slate-800 focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-100"
      >
        <option value="" disabled>
          Choose…
        </option>
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    </label>
  );
}

function RelationshipForm({
  tables,
  disabled,
  busy,
  onSubmit,
  onCancel,
}: {
  tables: TableProfile[];
  disabled: boolean;
  busy: boolean;
  onSubmit: (body: RelationshipCreate) => void;
  onCancel: () => void;
}) {
  const names = tables.map((t) => t.table_name);
  const [fromTable, setFromTable] = useState(names[0] ?? "");
  const [toTable, setToTable] = useState(names[1] ?? "");
  const [fromColumn, setFromColumn] = useState("");
  const [toColumn, setToColumn] = useState("");
  const valid = useMemo(
    () => fromTable && toTable && fromColumn && toColumn && fromTable !== toTable,
    [fromTable, toTable, fromColumn, toColumn],
  );
  return (
    <form
      className="rounded-lg border border-slate-200 bg-white p-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) onSubmit({ from_table: fromTable, from_column: fromColumn, to_table: toTable, to_column: toColumn });
      }}
    >
      <p className="text-sm font-medium text-slate-800">New relationship (many side → one side)</p>
      <div className="mt-2 flex flex-wrap items-end gap-2">
        <ColumnSelect label="From table" value={fromTable} options={names} onChange={(v) => { setFromTable(v); setFromColumn(""); }} />
        <ColumnSelect label="From column" value={fromColumn} options={columnsOf(tables, fromTable)} onChange={setFromColumn} />
        <ColumnSelect label="To table" value={toTable} options={names} onChange={(v) => { setToTable(v); setToColumn(""); }} />
        <ColumnSelect label="To column" value={toColumn} options={columnsOf(tables, toTable)} onChange={setToColumn} />
      </div>
      <div className="mt-3 flex items-center gap-2">
        <Button type="submit" variant="primary" disabled={disabled || !valid}>Add</Button>
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
        {busy && <Spinner className="size-3.5 text-brand-600" label="Saving" />}
      </div>
    </form>
  );
}
