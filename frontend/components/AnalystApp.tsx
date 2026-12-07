"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "@/lib/api";
import type { Message, WorkspaceOverview } from "@/lib/types";

import { Landing } from "./Landing";
import { Workspace } from "./Workspace";
import { Spinner } from "./ui";

const STORAGE_KEY = "daa.workspace";

type State =
  | { view: "restoring" }
  | { view: "landing" }
  | { view: "workspace"; overview: WorkspaceOverview; messages: Message[] };

export function AnalystApp() {
  const [state, setState] = useState<State>({ view: "restoring" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string; details: string[] } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    const id = sessionStorage.getItem(STORAGE_KEY);
    Promise.resolve(id ? api.getWorkspace(id) : null)
      .then((ws) =>
        setState(ws ? { view: "workspace", overview: ws.overview, messages: ws.messages } : { view: "landing" }),
      )
      .catch((e: unknown) => {
        sessionStorage.removeItem(STORAGE_KEY);
        if (e instanceof ApiError && e.status === 404) setNotice("Your previous workspace expired. Load data to start again.");
        setState({ view: "landing" });
      });
  }, []);

  const open = (overview: WorkspaceOverview) => {
    sessionStorage.setItem(STORAGE_KEY, overview.workspace_id);
    setNotice(null);
    setState({ view: "workspace", overview, messages: [] });
  };

  const upload = async (files: File[]) => {
    setBusy(true);
    setError(null);
    try {
      open(await api.uploadWorkspace(files));
    } catch (e) {
      if (e instanceof ApiError) {
        setError({
          message: e.message,
          details: e.details.map((d) => (d.file ? `${d.file}: ${d.message}` : d.message)),
        });
      } else {
        setError({ message: "Unexpected error while loading the data.", details: [] });
      }
    } finally {
      setBusy(false);
    }
  };

  const newWorkspace = useCallback(() => {
    const id = sessionStorage.getItem(STORAGE_KEY);
    sessionStorage.removeItem(STORAGE_KEY);
    if (id) void api.deleteWorkspace(id).catch(() => undefined);
    setState({ view: "landing" });
  }, []);

  const expired = useCallback(() => {
    sessionStorage.removeItem(STORAGE_KEY);
    setNotice("This workspace expired after a period of inactivity. Load data to start again.");
    setState({ view: "landing" });
  }, []);

  if (state.view === "restoring") {
    return (
      <div className="flex flex-1 items-center justify-center text-slate-500">
        <Spinner className="size-5" label="Restoring workspace" />
      </div>
    );
  }
  if (state.view === "landing") {
    return (
      <Landing
        busy={busy}
        error={error?.message ?? null}
        errorDetails={error?.details}
        notice={notice}
        onUpload={(files) => void upload(files)}
        onDismissError={() => setError(null)}
      />
    );
  }
  return (
    <Workspace
      key={state.overview.workspace_id}
      initial={state.overview}
      messages={state.messages}
      onNewWorkspace={newWorkspace}
      onExpired={expired}
    />
  );
}
