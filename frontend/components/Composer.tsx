"use client";

import { useState } from "react";

import { Button, Icon } from "./ui";

export function Composer({
  streaming,
  onSend,
  onStop,
}: {
  streaming: boolean;
  onSend: (question: string) => void;
  onStop: () => void;
}) {
  const [text, setText] = useState("");
  const submit = () => {
    const question = text.trim();
    if (!question || streaming) return;
    onSend(question);
    setText("");
  };
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
      className="flex items-end gap-2 rounded-2xl border border-slate-200 bg-white p-2 shadow-raised transition-colors focus-within:border-brand-400 focus-within:ring-4 focus-within:ring-brand-100"
    >
      <label htmlFor="question" className="sr-only">
        Ask a question about your data
      </label>
      <textarea
        id="question"
        dir="auto"
        rows={1}
        maxLength={4000}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
        placeholder="Ask a question in English or Hebrew…"
        className="field-sizing-content max-h-40 min-h-10 flex-1 resize-none bg-transparent px-2.5 py-2 text-[15px] outline-none placeholder:text-slate-400"
      />
      {streaming ? (
        <Button onClick={onStop} aria-label="Stop answering" className="h-10">
          <Icon name="stop" className="size-3.5" />
          Stop
        </Button>
      ) : (
        <Button type="submit" variant="primary" disabled={!text.trim()} className="h-10 px-4">
          Send
          <Icon name="send" className="size-4" />
        </Button>
      )}
    </form>
  );
}
