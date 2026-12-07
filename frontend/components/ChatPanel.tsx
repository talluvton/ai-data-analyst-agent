"use client";

import { useEffect, useRef } from "react";

import type { ChatController } from "@/lib/useChat";
import type { SuggestionsResponse } from "@/lib/types";

import { Composer } from "./Composer";
import { MessageBubble } from "./MessageBubble";
import { DISCLOSURE, Skeleton } from "./ui";

export function ChatPanel({
  chat,
  suggestions,
  suggestionsError,
}: {
  chat: ChatController;
  suggestions: SuggestionsResponse | null;
  suggestionsError: string | null;
}) {
  const end = useRef<HTMLDivElement>(null);
  const last = chat.messages[chat.messages.length - 1];
  useEffect(() => {
    end.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [chat.messages.length, last?.content, last?.activity.length, last?.artifacts.length]);

  return (
    <section aria-label="Conversation" className="flex min-h-0 flex-1 flex-col">
      <div className="relative min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl space-y-8 px-4 py-6 sm:px-6">
          {chat.messages.length === 0 ? (
            <SuggestedQuestions suggestions={suggestions} error={suggestionsError} onPick={chat.send} />
          ) : (
            chat.messages.map((m, i) => (
              <MessageBubble key={m.id} message={m} live={chat.streaming && i === chat.messages.length - 1} />
            ))
          )}
          <div ref={end} />
        </div>
      </div>
      <div className="border-t border-slate-100 bg-white">
        <div className="mx-auto w-full max-w-3xl px-4 pb-3 pt-3 sm:px-6">
          <Composer streaming={chat.streaming} onSend={chat.send} onStop={chat.stop} />
          <p className="mt-2 px-1 text-[11px] leading-snug text-slate-400">{DISCLOSURE}</p>
        </div>
      </div>
    </section>
  );
}

function SuggestedQuestions({
  suggestions,
  error,
  onPick,
}: {
  suggestions: SuggestionsResponse | null;
  error: string | null;
  onPick: (question: string) => void;
}) {
  return (
    <div className="pt-4 sm:pt-10">
      <h2 className="text-xl font-semibold tracking-tight text-slate-900">What would you like to know?</h2>
      <p className="mt-1 text-sm text-slate-500">
        Ask anything about the loaded tables, or start with a suggested question.
      </p>
      <div className="mt-6 grid gap-2.5 sm:grid-cols-2">
        {error && <p className="text-sm text-slate-500">Suggestions are unavailable right now.</p>}
        {!suggestions && !error && [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14 w-full rounded-lg" />)}
        {suggestions?.suggestions.map((s) => (
          <button
            key={s.question}
            type="button"
            dir="auto"
            onClick={() => onPick(s.question)}
            className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-start text-sm text-slate-700 transition-colors hover:border-brand-300 hover:bg-brand-50/40 focus-visible:outline-2 focus-visible:outline-brand-500"
          >
            {s.question}
          </button>
        ))}
      </div>
    </div>
  );
}
