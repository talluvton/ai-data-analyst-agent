"use client";

import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { formatCell, formatNumber } from "@/lib/format";
import type { CellValue, ChartSpec } from "@/lib/types";

// Validated categorical palette (dataviz reference instance), fixed order, never cycled.
const SERIES_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
const OTHER_COLOR = "#a3a3a3";
const AXIS = { stroke: "#cbd5e1", tick: { fill: "#64748b", fontSize: 11 }, tickLine: false } as const;
const GRID = <CartesianGrid stroke="#eef2f6" vertical={false} />;

const tick = (value: CellValue) => {
  const text = typeof value === "number" ? formatNumber(value) : formatCell(value);
  return text.length > 18 ? `${text.slice(0, 17)}…` : text;
};
const tooltipValue = (value: unknown) => (typeof value === "number" ? formatNumber(value) : String(value));
const TOOLTIP_STYLE = {
  contentStyle: { borderRadius: 8, borderColor: "#e2e8f0", fontSize: 12, boxShadow: "0 4px 12px rgb(15 23 42 / 0.08)" },
  itemStyle: { color: "#334155" },
  labelStyle: { color: "#0f172a", fontWeight: 600 },
};

/** A chart inside a result card: the card shows the title, so the caption is for screen readers. */
export function ChartView({ spec }: { spec: ChartSpec }) {
  const multi = spec.series.length > 1;
  return (
    <figure className="relative">
      <figcaption dir="auto" className="sr-only">
        {spec.title}
      </figcaption>
      <div className="h-72 w-full" role="img" aria-label={`${spec.chart_type} chart: ${spec.title}`}>
        <ResponsiveContainer width="100%" height="100%">
          {renderChart(spec, multi)}
        </ResponsiveContainer>
      </div>
      {spec.truncated && (
        <p className="mt-2 text-xs text-slate-500">Only the first {spec.data.length} rows are plotted.</p>
      )}
    </figure>
  );
}

function axes(spec: ChartSpec) {
  return [
    <XAxis key="x" dataKey={spec.x_key} {...AXIS} tickFormatter={tick} label={spec.x_label ? { value: spec.x_label, position: "insideBottom", offset: -4, fontSize: 11, fill: "#64748b" } : undefined} height={spec.x_label ? 40 : 30} />,
    <YAxis key="y" {...AXIS} axisLine={false} tickFormatter={(v: number) => formatNumber(v)} width={64} label={spec.y_label ? { value: spec.y_label, angle: -90, position: "insideLeft", fontSize: 11, fill: "#64748b" } : undefined} />,
  ];
}

function renderChart(spec: ChartSpec, multi: boolean) {
  const legend = multi ? <Legend wrapperStyle={{ fontSize: 12 }} /> : null;
  const tooltip = (
    <Tooltip {...TOOLTIP_STYLE} cursor={{ fill: "#f1f5f9", stroke: "#cbd5e1" }} formatter={tooltipValue} labelFormatter={(l) => formatCell(l as CellValue)} />
  );
  switch (spec.chart_type) {
    case "bar":
      return (
        <BarChart data={spec.data} margin={{ top: 8, right: 8, bottom: 4, left: 0 }} barGap={2}>
          {GRID}
          {axes(spec)}
          {tooltip}
          {legend}
          {spec.series.map((s, i) => (
            <Bar key={s.key} dataKey={s.key} name={s.label} fill={SERIES_COLORS[i]} radius={[4, 4, 0, 0]} maxBarSize={48} />
          ))}
        </BarChart>
      );
    case "line":
      return (
        <LineChart data={spec.data} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
          {GRID}
          {axes(spec)}
          {tooltip}
          {legend}
          {spec.series.map((s, i) => (
            <Line key={s.key} dataKey={s.key} name={s.label} stroke={SERIES_COLORS[i]} strokeWidth={2} dot={spec.data.length <= 24 ? { r: 3 } : false} activeDot={{ r: 5 }} />
          ))}
        </LineChart>
      );
    case "area":
      return (
        <AreaChart data={spec.data} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
          {GRID}
          {axes(spec)}
          {tooltip}
          {legend}
          {spec.series.map((s, i) => (
            <Area key={s.key} dataKey={s.key} name={s.label} stroke={SERIES_COLORS[i]} fill={SERIES_COLORS[i]} fillOpacity={0.15} strokeWidth={2} />
          ))}
        </AreaChart>
      );
    case "scatter":
      return (
        <ScatterChart margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
          {GRID}
          <XAxis type="number" dataKey={spec.x_key} name={spec.x_label ?? spec.x_key} {...AXIS} tickFormatter={(v: number) => formatNumber(v)} />
          <YAxis type="number" dataKey={spec.series[0].key} name={spec.series[0].label} {...AXIS} tickFormatter={(v: number) => formatNumber(v)} width={64} />
          <Tooltip {...TOOLTIP_STYLE} formatter={tooltipValue} cursor={{ strokeDasharray: "3 3" }} />
          <Scatter data={spec.data} name={spec.series[0].label} fill={SERIES_COLORS[0]} />
        </ScatterChart>
      );
    case "pie": {
      const key = spec.series[0].key;
      return (
        <PieChart>
          <Tooltip {...TOOLTIP_STYLE} formatter={tooltipValue} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Pie data={spec.data} dataKey={key} nameKey={spec.x_key} innerRadius="45%" outerRadius="80%" paddingAngle={1} stroke="#ffffff" strokeWidth={2}>
            {spec.data.map((_, i) => (
              <Cell key={i} fill={SERIES_COLORS[i] ?? OTHER_COLOR} />
            ))}
          </Pie>
        </PieChart>
      );
    }
  }
}
