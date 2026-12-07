"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError } from "./api";
import { applyEvent, newMessage } from "./chatState";
import { streamChat } from "./sse";
import type { Message } from "./types";

export interface ChatController {
  messages: Message[];
  streaming: boolean;
  send: (question: string) => Promise<void>;
  stop: () => void;
  replace: (messages: Message[]) => void;
}

export function useChat(workspaceId: string, initial: Message[]): ChatController {
  const [messages, setMessages] = useState<Message[]>(initial);
  const [streaming, setStreaming] = useState(false);
  const controller = useRef<AbortController | null>(null);

  useEffect(() => () => controller.current?.abort(), []);

  const stop = useCallback(() => controller.current?.abort(), []);

  const send = useCallback(
    async (question: string) => {
      const text = question.trim();
      if (!text || controller.current) return;
      const user = newMessage("user", text);
      let draft = newMessage("assistant", "");
      setMessages((prev) => [...prev, user, draft]);
      setStreaming(true);
      const abort = new AbortController();
      controller.current = abort;

      // The draft's id changes once the server assigns one (turn_started).
      const update = (next: Message) => {
        const previousId = draft.id;
        draft = next;
        setMessages((prev) => prev.map((m) => (m.id === previousId ? next : m)));
      };

      try {
        await streamChat(workspaceId, text, (event) => update(applyEvent(draft, event)), abort.signal);
        if (abort.signal.aborted) update({ ...draft, error: draft.error ?? "cancelled" });
      } catch (error) {
        const message = error instanceof ApiError ? error.message : "The answer could not be loaded.";
        update({ ...draft, error: message });
      } finally {
        controller.current = null;
        setStreaming(false);
      }
    },
    [workspaceId],
  );

  const replace = useCallback((next: Message[]) => setMessages(next), []);

  return { messages, streaming, send, stop, replace };
}
