import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ChartView } from "@/components/ChartView";
import type { ChartSpec } from "@/lib/types";

const spec: ChartSpec = {
  chart_type: "bar",
  title: "Shipping by region",
  x_key: "region",
  series: [{ key: "total", label: "total" }],
  data: [{ region: "North", total: 10 }],
  x_label: null,
  y_label: null,
  truncated: true,
};

describe("ChartView", () => {
  it.each(["bar", "line", "area", "pie", "scatter"] as const)("renders a %s chart with an accessible title", (type) => {
    render(<ChartView spec={{ ...spec, chart_type: type }} />);
    expect(screen.getAllByRole("img", { name: `${type} chart: Shipping by region` }).length).toBe(1);
    expect(screen.getAllByText(/Only the first 1 rows are plotted/).length).toBeGreaterThan(0);
  });
});
