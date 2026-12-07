"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { ChartArtifact, Message, QueryArtifact } from "@/lib/types";

import { ActivityTimeline } from "./ActivityTimeline";
import { ResultCard, type ResultGroup } from "./ResultCard";
import { Icon, Spinner } from "./ui";

const normalizeSql = (sql: string) => sql.trim().replace(/\s+/g, " ");

/**
 * One card per distinct SQL statement. When the same statement ran for analysis and for a chart,
 * the chart and the table share a card; every execution stays listed in the activity timeline.
 */
export function groupResults(artifacts: Message["artifacts"]): ResultGroup[] {
  const groups = new Map<string, ResultGroup>();
  const charts = artifacts.filter((a): a is ChartArtifact => a.type === "chart");
  for (const a of artifacts) {
    if (a.type !== "query") continue;
    const key = normalizeSql(a.sql);
    const group = groups.get(key) ?? { key, queries: [] as QueryArtifact[], chart: undefined };
    group.queries.push(a);
    group.chart ??= charts.find((c) => c.query_id === a.id);
    groups.set(key, group);
  }
  return [...groups.values()];
}

export function MessageBubble({ message, live = false }: { message: Message; live?: boolean }) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <p
          dir="auto"
          className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-ee-md bg-brand-600 px-4 py-2.5 text-[15px] leading-relaxed text-white shadow-sm"
        >
          {message.content}
        </p>
      </div>
    );
  }
  const groups = groupResults(message.artifacts);
  const waiting = live && !message.content && !message.error;

  return (
    <article aria-busy={live}>
      <div className="min-w-0 space-y-4">
        {message.content && (
          <div dir="auto" className="prose-answer text-[15px] leading-7 text-slate-800">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
          </div>
        )}
        {waiting && (
          <p className="inline-flex items-center gap-2 text-sm text-slate-500">
            <Spinner className="size-3.5 text-brand-600" label="Thinking" /> Analyzing your data…
          </p>
        )}
        {message.error && message.error !== "cancelled" && (
          <p role="alert" className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
            <Icon name="alert" className="mt-0.5 shrink-0 text-rose-600" />
            {message.error}
          </p>
        )}
        {message.error === "cancelled" && <p className="text-xs text-slate-500">This answer was stopped.</p>}
        {groups.map((g) => (
          <ResultCard key={g.key} group={g} />
        ))}
        <ActivityTimeline items={message.activity} live={live} />
      </div>
    </article>
  );
}
