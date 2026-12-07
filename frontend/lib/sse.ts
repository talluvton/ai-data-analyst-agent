import { API_URL, ApiError, toApiError } from "./api";
import type { StreamEvent } from "./types";

/** Parse complete SSE frames from a buffer; returns the events and the unconsumed remainder. */
export function parseFrames(buffer: string): { events: StreamEvent[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, "\n");
  const frames = normalized.split("\n\n");
  const rest = frames.pop() ?? "";
  const events: StreamEvent[] = [];
  for (const frame of frames) {
    let name = "";
    const data: string[] = [];
    for (const line of frame.split("\n")) {
      if (line.startsWith(":")) continue; // heartbeat comment
      if (line.startsWith("event:")) name = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (!name || data.length === 0) continue;
    try {
      events.push({ event: name, data: JSON.parse(data.join("\n")) } as StreamEvent);
    } catch {
      // Ignore a malformed frame rather than breaking the whole stream.
    }
  }
  return { events, rest };
}

/** POST a question and deliver streamed events. Resolves when the stream ends. */
export async function streamChat(
  workspaceId: string,
  message: string,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}/api/workspaces/${encodeURIComponent(workspaceId)}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ message }),
      signal,
    });
  } catch {
    if (signal?.aborted) return;
    throw new ApiError("Cannot reach the server. Make sure the backend is running.", 0, "network_error");
  }
  if (!response.ok) throw await toApiError(response);
  if (!response.body) throw new ApiError("The server returned an empty stream.", 0, "stream_error");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const { events, rest } = parseFrames(buffer);
      buffer = rest;
      events.forEach(onEvent);
    }
    const { events } = parseFrames(buffer + "\n\n");
    events.forEach(onEvent);
  } catch (error) {
    if (signal?.aborted) return;
    throw error;
  }
}
