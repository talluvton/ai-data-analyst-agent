import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ActivityTimeline } from "@/components/ActivityTimeline";
import { Composer } from "@/components/Composer";
import { Landing } from "@/components/Landing";
import { MessageBubble, groupResults } from "@/components/MessageBubble";
import { RelationshipDiagram } from "@/components/RelationshipDiagram";
import { Relationships } from "@/components/Relationships";
import { ResultTable } from "@/components/ResultTable";
import { validateSelection } from "@/components/UploadDropzone";

import { assistant, query, relationship, tables } from "./fixtures";

afterEach(cleanup);

const file = (name: string, size = 10) => new File(["x".repeat(size)], name, { type: "text/csv" });

describe("upload", () => {
  it("validates count, extension, emptiness and duplicates client-side", () => {
    expect(validateSelection([file("a.csv")])).toEqual([]);
    expect(validateSelection([file("a.txt")])[0]).toMatch(/only \.csv/);
    expect(validateSelection([file("a.csv"), file("A.csv")])).toContain("File names must be unique.");
    expect(validateSelection(Array.from({ length: 6 }, (_, i) => file(`f${i}.csv`)))).toContain("Upload at most 5 files.");
    expect(validateSelection([file("e.csv", 0)])[0]).toMatch(/empty/);
  });

  it("landing uploads valid files, shows the data disclosure and offers no built-in sample", () => {
    const onUpload = vi.fn();
    render(<Landing busy={false} error={null} notice={null} onUpload={onUpload} onDismissError={() => undefined} />);
    expect(screen.queryByText(/sample data/i)).toBeNull();
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [file("sales.csv")] } });
    expect(onUpload).toHaveBeenCalledWith([expect.objectContaining({ name: "sales.csv" })]);
    expect(screen.getByText(/sent to Anthropic's API/)).toBeTruthy();
  });

  it("shows per-file server errors", () => {
    render(
      <Landing busy={false} error="Some files could not be loaded." errorDetails={["bad.csv: 'bad.csv' is empty."]} notice={null} onUpload={() => undefined} onDismissError={() => undefined} />,
    );
    expect(screen.getByRole("alert").textContent).toContain("bad.csv");
  });
});

describe("chat message", () => {
  it("renders the executed SQL, warnings, result table and markdown with auto direction", () => {
    render(<MessageBubble message={assistant} />);
    expect(screen.getByText(query.sql)).toBeTruthy();
    expect(screen.getByText(/unconfirmed \(suggested\) relationship/)).toBeTruthy();
    const hebrewCell = screen.getByText("צפון");
    expect(hebrewCell.getAttribute("dir")).toBe("auto");
    expect(screen.getByText("North").tagName).toBe("STRONG");
    expect(screen.getByText(/North/).closest("[dir]")?.getAttribute("dir")).toBe("auto");
  });

  it("user messages render RTL-aware", () => {
    render(<MessageBubble message={{ ...assistant, id: "u", role: "user", content: "כמה הזמנות יש?", artifacts: [], activity: [] }} />);
    expect(screen.getByText("כמה הזמנות יש?").getAttribute("dir")).toBe("auto");
  });

  it("copies the SQL", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<MessageBubble message={assistant} />);
    fireEvent.click(screen.getByRole("button", { name: "Copy SQL" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(query.sql));
    expect(await screen.findByText("Copied")).toBeTruthy();
  });

  it("shows errors and the cancelled state", () => {
    const { rerender } = render(<MessageBubble message={{ ...assistant, content: "", error: "Rate limit reached." }} />);
    expect(screen.getByRole("alert").textContent).toContain("Rate limit");
    rerender(<MessageBubble message={{ ...assistant, content: "", error: "cancelled" }} />);
    expect(screen.getByText("This answer was stopped.")).toBeTruthy();
  });

  it("result table sorts by column", async () => {
    render(<ResultTable query={query} />);
    await userEvent.click(screen.getByRole("button", { name: /total/ }));
    const cells = screen.getAllByRole("cell").map((c) => c.textContent);
    expect(cells[1]).toBe("300");
  });
});

describe("activity timeline", () => {
  it("distinguishes skills from tools and reports failures", () => {
    render(
      <ActivityTimeline
        live
        items={[
          ...assistant.activity,
          { id: "s2", kind: "skill", name: "data-visualization", status: "failed", summary: null, duration_ms: null },
          { id: "t2", kind: "tool", name: "create_chart", status: "running", summary: "Chart", duration_ms: null },
        ]}
      />,
    );
    expect(screen.getByText("Used skill: relational-analysis")).toBeTruthy();
    expect(screen.getByText("Skill failed: data-visualization")).toBeTruthy();
    expect(screen.getByText("Run SQL query")).toBeTruthy();
    expect(screen.getByText(/2 tool calls · 2 skills/)).toBeTruthy();
    expect(screen.getAllByText("Skill")).toHaveLength(2);
    expect(screen.getAllByText("MCP tool")).toHaveLength(2);
    expect(screen.getAllByRole("status").length).toBeGreaterThan(0);
  });
});

describe("composer", () => {
  it("sends on Enter, keeps Shift+Enter, and shows Stop while streaming", async () => {
    const onSend = vi.fn();
    const onStop = vi.fn();
    const { rerender } = render(<Composer streaming={false} onSend={onSend} onStop={onStop} />);
    const box = screen.getByLabelText(/ask a question/i);
    await userEvent.type(box, "מה הממוצע?{Enter}");
    expect(onSend).toHaveBeenCalledWith("מה הממוצע?");
    expect(box.getAttribute("dir")).toBe("auto");
    rerender(<Composer streaming onSend={onSend} onStop={onStop} />);
    await userEvent.click(screen.getByRole("button", { name: /stop/i }));
    expect(onStop).toHaveBeenCalled();
  });
});

describe("relationship review", () => {
  it("confirms, rejects and shows evidence", async () => {
    const update = vi.fn().mockResolvedValue(undefined);
    render(<Relationships tables={tables} relationships={[relationship]} actions={{ update, add: vi.fn() }} locked={false} />);
    expect(screen.getByText(/92% confidence/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(update).toHaveBeenCalledWith("r1", { status: "confirmed" });
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(update).toHaveBeenCalledWith("r1", { status: "rejected" });
  });

  it("edits columns and shows server errors", async () => {
    const update = vi.fn().mockRejectedValue(new Error("incompatible types"));
    render(<Relationships tables={tables} relationships={[relationship]} actions={{ update, add: vi.fn() }} locked={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Edit columns" }));
    await userEvent.selectOptions(screen.getByLabelText("customers column"), "customer_id");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(update).toHaveBeenCalledWith("r1", { from_column: "customer_id", to_column: "customer_id" });
    expect((await screen.findByRole("alert")).textContent).toContain("incompatible types");
  });

  it("is locked while the agent answers", () => {
    render(<Relationships tables={tables} relationships={[relationship]} actions={{ update: vi.fn(), add: vi.fn() }} locked />);
    expect((screen.getByRole("button", { name: "Confirm" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("rendering details", () => {
  it("shows identical SQL once when it ran for analysis and for a chart, keeping both executions", () => {
    const chartQuery = { ...query, id: "q2", tool: "create_chart" as const, sql: `${query.sql}\n` };
    const message = {
      ...assistant,
      artifacts: [
        query,
        chartQuery,
        {
          type: "chart" as const,
          id: "c1",
          query_id: "q2",
          spec: { chart_type: "bar" as const, title: "Totals", x_key: "region", series: [{ key: "total", label: "total" }], data: query.rows, x_label: null, y_label: null, truncated: false },
        },
      ],
    };
    expect(groupResults(message.artifacts)).toHaveLength(1);
    render(<MessageBubble message={message} />);
    expect(screen.getAllByText(query.sql.trim(), { exact: false })).toHaveLength(1);
    expect(screen.getByText(/ran 2×/)).toBeTruthy();
    expect(screen.getAllByRole("img", { name: "bar chart: Totals" })).toHaveLength(1);
  });

  it("diagram lists join columns inside table nodes with key roles and cardinality", () => {
    const { container } = render(<RelationshipDiagram tables={tables} relationships={[relationship]} />);
    const text = Array.from(container.querySelectorAll("text")).map((t) => t.textContent);
    expect(text).toEqual(expect.arrayContaining(["customer_id", "id", "unique", "ref", "N", "1"]));
  });
});
