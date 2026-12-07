import type { ActivityItem, Message, StreamEvent } from "./types";

/** Apply one streamed event to the in-progress assistant message (pure). */
export function applyEvent(message: Message, event: StreamEvent): Message {
  switch (event.event) {
    case "turn_started":
      return { ...message, id: event.data.message_id };
    case "skill_started":
      return withActivity(message, {
        id: event.data.call_id,
        kind: "skill",
        name: event.data.name,
        status: "running",
        summary: null,
        duration_ms: null,
      });
    case "tool_started":
      return withActivity(message, {
        id: event.data.call_id,
        kind: "tool",
        name: event.data.tool,
        status: "running",
        summary: event.data.summary,
        duration_ms: null,
      });
    case "skill_completed":
    case "tool_completed": {
      const data = event.data;
      return {
        ...message,
        activity: message.activity.map((item) =>
          item.id === data.call_id
            ? {
                ...item,
                status: data.status,
                summary: data.summary ?? item.summary,
                duration_ms: "duration_ms" in data ? data.duration_ms : item.duration_ms,
              }
            : item,
        ),
      };
    }
    case "artifact":
      return { ...message, artifacts: [...message.artifacts, event.data] };
    case "text_delta":
      return { ...message, content: message.content + event.data.text };
    case "error":
      return { ...message, error: event.data.message };
    case "turn_completed":
      return event.data.message;
  }
}

function withActivity(message: Message, item: ActivityItem): Message {
  return { ...message, activity: [...message.activity, item] };
}

export function newMessage(role: Message["role"], content: string): Message {
  return {
    id: `local-${role}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    role,
    content,
    created_at: new Date().toISOString(),
    activity: [],
    artifacts: [],
    error: null,
  };
}
