"use client";

import { useCallback, useEffect, useState } from "react";

import { api } from "@/lib/api";
import { formatNumber } from "@/lib/format";
import type {
  Message,
  RelationshipCreate,
  RelationshipUpdate,
  SuggestionsResponse,
  WorkspaceOverview,
} from "@/lib/types";
import { useChat } from "@/lib/useChat";

import { ChatPanel } from "./ChatPanel";
import { Relationships } from "./Relationships";
import { TableOverview } from "./TableOverview";
import { Button, ErrorBanner, Icon, Logo, cx } from "./ui";

type Tab = "overview" | "relationships";

export function Workspace({
  initial,
  messages,
  onNewWorkspace,
  onExpired,
}: {
  initial: WorkspaceOverview;
  messages: Message[];
  onNewWorkspace: () => void;
  onExpired: () => void;
}) {
  const [overview, setOverview] = useState(initial);
  const [tab, setTab] = useState<Tab>("overview");
  const [panelOpen, setPanelOpen] = useState(false);
  const [suggestions, setSuggestions] = useState<SuggestionsResponse | null>(null);
  const [suggestionsError, setSuggestionsError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const chat = useChat(overview.workspace_id, messages);
  const id = overview.workspace_id;

  const loadSuggestions = useCallback(async () => {
    try {
      setSuggestions(await api.suggestions(id));
      setSuggestionsError(null);
    } catch (e) {
      setSuggestionsError(e instanceof Error ? e.message : "Unavailable");
    }
  }, [id]);

  useEffect(() => {
    let active = true;
    api
      .suggestions(id)
      .then((s) => active && setSuggestions(s))
      .catch((e: unknown) => active && setSuggestionsError(e instanceof Error ? e.message : "Unavailable"));
    return () => {
      active = false;
    };
  }, [id]);

  const refreshOverview = useCallback(async () => {
    try {
      const state = await api.getWorkspace(id);
      setOverview(state.overview);
    } catch (e) {
      if (e instanceof Error && "status" in e && e.status === 404) onExpired();
    }
  }, [id, onExpired]);

  const relationshipActions = {
    update: async (relId: string, body: RelationshipUpdate) => {
      await api.updateRelationship(id, relId, body);
      await Promise.all([refreshOverview(), loadSuggestions()]);
    },
    add: async (body: RelationshipCreate) => {
      await api.addRelationship(id, body);
      await Promise.all([refreshOverview(), loadSuggestions()]);
    },
  };

  const reset = async () => {
    if (!window.confirm("Clear the conversation? Your tables and relationships are kept.")) return;
    try {
      await api.resetConversation(id);
      chat.replace([]);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The conversation could not be reset.");
    }
  };

  const plural = (n: number, word: string) => `${formatNumber(n)} ${word}${n === 1 ? "" : "s"}`;
  const totalRows = overview.tables.reduce((sum, t) => sum + t.row_count, 0);
  const activeRelationships = overview.relationships.filter((r) => r.status !== "rejected").length;
  const summary = [
    plural(overview.tables.length, "table"),
    plural(totalRows, "row"),
    plural(activeRelationships, "relationship"),
  ].join(" · ");

  return (
    <div className="flex h-dvh flex-col">
      <header className="flex items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2.5 sm:px-5">
        <div className="flex min-w-0 items-center gap-3">
          <Logo compact />
          <span aria-hidden className="hidden h-5 w-px bg-slate-200 md:block" />
          <span className="hidden truncate text-sm text-slate-500 md:inline">{summary}</span>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="ghost" className="lg:hidden" onClick={() => setPanelOpen((v) => !v)} aria-expanded={panelOpen}>
            <Icon name="table" />
            {panelOpen ? "Hide data" : "Show data"}
          </Button>
          <Button onClick={reset} disabled={chat.streaming || chat.messages.length === 0} aria-label="Reset conversation">
            <Icon name="reset" />
            <span className="hidden sm:inline">Reset conversation</span>
          </Button>
          <Button
            onClick={() => {
              if (window.confirm("Start a new workspace? The current data and conversation will be removed.")) onNewWorkspace();
            }}
            disabled={chat.streaming}
            aria-label="New workspace"
          >
            <Icon name="plus" />
            <span className="hidden sm:inline">New workspace</span>
          </Button>
        </div>
      </header>
      {error && (
        <div className="px-4 pt-3">
          <ErrorBanner message={error} onDismiss={() => setError(null)} />
        </div>
      )}
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
        <aside
          aria-label="Data"
          className={cx(
            "relative min-h-0 overflow-y-auto border-slate-200 bg-slate-50 px-4 pb-5 sm:px-5 lg:block lg:w-[42%] lg:max-w-[640px] lg:border-r",
            panelOpen ? "block max-h-[55vh] border-b lg:max-h-none" : "hidden",
          )}
        >
          <div
            role="tablist"
            aria-label="Data views"
            className="sticky top-0 z-10 -mx-4 mb-4 flex gap-1 border-b border-slate-200 bg-slate-50 px-4 pt-3 sm:-mx-5 sm:px-5"
          >
            {(["overview", "relationships"] as const).map((t) => (
              <button
                key={t}
                role="tab"
                type="button"
                aria-selected={tab === t}
                onClick={() => setTab(t)}
                className={cx(
                  "-mb-px border-b-2 px-3 pb-2 pt-1 text-sm font-medium transition-colors",
                  tab === t ? "border-brand-600 text-slate-900" : "border-transparent text-slate-500 hover:text-slate-800",
                )}
              >
                {t === "overview" ? "Tables & quality" : "Relationships"}
              </button>
            ))}
          </div>
          <div role="tabpanel">
            {tab === "overview" ? (
              <TableOverview tables={overview.tables} findings={overview.findings} />
            ) : (
              <Relationships
                tables={overview.tables}
                relationships={overview.relationships}
                actions={relationshipActions}
                locked={chat.streaming}
              />
            )}
          </div>
        </aside>
        <main className="flex min-h-0 flex-1 flex-col bg-white">
          <ChatPanel chat={chat} suggestions={suggestions} suggestionsError={suggestionsError} />
        </main>
      </div>
    </div>
  );
}
