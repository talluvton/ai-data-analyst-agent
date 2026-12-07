import { afterEach, describe, expect, it, vi } from "vitest";

import { applyEvent, newMessage } from "@/lib/chatState";
import { parseFrames, streamChat } from "@/lib/sse";
import type { StreamEvent } from "@/lib/types";

import { query } from "./fixtures";

describe("parseFrames", () => {
  it("parses complete frames, skips heartbeats and keeps partial data", () => {
    const { events, rest } = parseFrames(
      'event: turn_started\ndata: {"message_id":"m1","user_message_id":"u1"}\n\n: ping\n\nevent: text_delta\ndata: {"text":"שלום"}\n\nevent: text_de',
    );
    expect(events.map((e) => e.event)).toEqual(["turn_started", "text_delta"]);
    expect(events[1]).toEqual({ event: "text_delta", data: { text: "שלום" } });
    expect(rest).toBe("event: text_de");
  });

  it("ignores malformed frames", () => {
    expect(parseFrames("event: x\ndata: {not json\n\n").events).toEqual([]);
  });
});

describe("streamChat", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("delivers events split across network chunks", async () => {
    const chunks = ['event: text_delta\ndata: {"te', 'xt":"Hi"}\n\nevent: text_delta\ndata: {"text":" there"}\n\n'];
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        chunks.forEach((c) => controller.enqueue(new TextEncoder().encode(c)));
        controller.close();
      },
    });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body, { status: 200 })));
    const seen: StreamEvent[] = [];
    await streamChat("ws", "hello", (e) => seen.push(e));
    expect(seen.map((e) => (e.event === "text_delta" ? e.data.text : ""))).toEqual(["Hi", " there"]);
  });

  it("raises the API error envelope for 409", async () => {
    const response = new Response(JSON.stringify({ error: { code: "turn_in_progress", message: "Busy" } }), { status: 409 });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
    await expect(streamChat("ws", "x", () => undefined)).rejects.toMatchObject({ status: 409, code: "turn_in_progress", message: "Busy" });
  });
});

describe("applyEvent", () => {
  it("builds the assistant message from real events", () => {
    let m = newMessage("assistant", "");
    const events: StreamEvent[] = [
      { event: "turn_started", data: { message_id: "m9", user_message_id: "u9" } },
      { event: "skill_started", data: { call_id: "s", name: "data-analysis" } },
      { event: "skill_completed", data: { call_id: "s", name: "data-analysis", status: "loaded", summary: "Methodology loaded" } },
      { event: "tool_started", data: { call_id: "t", tool: "query_dataset", summary: "totals" } },
      { event: "artifact", data: query },
      { event: "tool_completed", data: { call_id: "t", tool: "query_dataset", status: "ok", duration_ms: 5, summary: "2 rows" } },
      { event: "text_delta", data: { text: "Done" } },
    ];
    for (const e of events) m = applyEvent(m, e);
    expect(m.id).toBe("m9");
    expect(m.activity.map((a) => [a.kind, a.status])).toEqual([["skill", "loaded"], ["tool", "ok"]]);
    expect(m.activity[1].duration_ms).toBe(5);
    expect(m.artifacts).toHaveLength(1);
    expect(m.content).toBe("Done");
    const failed = applyEvent(m, { event: "error", data: { code: "agent_error", message: "Boom" } });
    expect(failed.error).toBe("Boom");
  });
});
