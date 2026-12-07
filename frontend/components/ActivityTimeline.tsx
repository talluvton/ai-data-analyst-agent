"use client";

import { TOOL_LABELS, formatDuration } from "@/lib/format";
import type { ActivityItem } from "@/lib/types";

import { Icon, Spinner, cx } from "./ui";

function StatusIcon({ item }: { item: ActivityItem }) {
  if (item.status === "running") return <Spinner className="size-3.5 text-brand-600" label="Running" />;
  const ok = item.status === "ok" || item.status === "loaded";
  return ok ? (
    <Icon name="check" label={item.status} className="size-3.5 text-emerald-600" />
  ) : (
    <Icon name="alert" label={item.status} className="size-3.5 text-rose-600" />
  );
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

function label(item: ActivityItem): string {
  if (item.kind === "skill") {
    const verb = item.status === "running" ? "Loading skill" : item.status === "failed" ? "Skill failed" : "Used skill";
    return `${verb}: ${item.name}`;
  }
  return TOOL_LABELS[item.name] ?? item.name;
}

/** Real agent activity (skill loads and MCP tool executions) as streamed from the backend. */
export function ActivityTimeline({ items, live }: { items: ActivityItem[]; live: boolean }) {
  if (items.length === 0) return null;
  const tools = items.filter((i) => i.kind === "tool");
  const skills = items.filter((i) => i.kind === "skill");
  const failed = items.filter((i) => i.status === "error" || i.status === "failed").length;
  const running = items.some((i) => i.status === "running");
  const total = tools.reduce((sum, i) => sum + (i.duration_ms ?? 0), 0);
  return (
    // Open while the answer streams; collapses to a summary once it is complete.
    <details open={live || undefined} className="rounded-xl border border-slate-200 bg-slate-50/60 text-xs">
      <summary className="flex cursor-pointer select-none items-center gap-2 rounded-xl px-3.5 py-2 text-slate-600 hover:text-slate-900">
        <Icon name="chevron" className="chevron size-3.5 text-slate-400 transition-transform" />
        <span className="font-medium text-slate-700">
          Agent activity · {plural(tools.length, "tool call")}
          {skills.length > 0 && ` · ${plural(skills.length, "skill")}`}
        </span>
        {failed > 0 && <span className="text-rose-700">· {failed} failed</span>}
        <span className="ms-auto flex items-center gap-2 text-slate-400">
          {running ? <Spinner className="size-3 text-brand-600" label="Working" /> : total > 0 && formatDuration(total)}
        </span>
      </summary>
      <ol aria-live={live ? "polite" : "off"} className="space-y-1.5 border-t border-slate-200 px-3.5 py-2.5">
        {items.map((item) => {
          const skill = item.kind === "skill";
          return (
            <li key={item.id} className="flex items-start gap-2.5">
              <span
                className={cx(
                  "mt-px flex size-5 shrink-0 items-center justify-center rounded-md ring-1 ring-inset",
                  skill ? "bg-brand-50 text-brand-600 ring-brand-100" : "bg-sky-50 text-sky-700 ring-sky-100",
                )}
              >
                <Icon name={skill ? "sparkle" : "tool"} className="size-3.5" />
              </span>
              <span className="min-w-0 flex-1 leading-5">
                <span className="me-1.5 font-medium text-slate-800">{label(item)}</span>
                <span
                  className={cx(
                    "me-1.5 rounded px-1 py-px text-[10px] font-medium uppercase tracking-wide",
                    skill ? "bg-brand-50 text-brand-700" : "bg-sky-50 text-sky-800",
                  )}
                >
                  {skill ? "Skill" : "MCP tool"}
                </span>
                {item.summary && (
                  <span dir="auto" className={item.status === "error" ? "text-rose-700" : "text-slate-500"}>
                    {item.summary}
                  </span>
                )}
              </span>
              <span className="flex shrink-0 items-center gap-2 leading-5">
                {item.duration_ms != null && <span className="tabular-nums text-slate-400">{formatDuration(item.duration_ms)}</span>}
                <span className="flex h-5 items-center">
                  <StatusIcon item={item} />
                </span>
              </span>
            </li>
          );
        })}
        {live && running && <li className="sr-only">Working…</li>}
      </ol>
    </details>
  );
}
