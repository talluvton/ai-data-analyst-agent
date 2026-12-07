"use client";

import { useState } from "react";

import { Icon } from "./ui";

export function CopySqlButton({ sql }: { sql: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(sql);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <button
      type="button"
      onClick={copy}
      className="inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-brand-500"
      aria-label="Copy SQL"
    >
      <Icon name={copied ? "check" : "copy"} className="size-3.5" />
      {copied ? "Copied" : "Copy SQL"}
    </button>
  );
}

/** The exact SQL that ran. */
export function SqlBlock({ sql }: { sql: string }) {
  return (
    <pre className="max-h-72 overflow-auto rounded-lg bg-slate-900 px-3.5 py-3 text-xs leading-relaxed text-slate-100">
      <code dir="ltr">{sql}</code>
    </pre>
  );
}
