import { formatNumber } from "@/lib/format";
import type { Cardinality, Relationship, RelationshipStatus, TableProfile } from "@/lib/types";

const NODE_W = 184;
const HEADER_H = 30;
const ROW_H = 22;
const NODE_PAD = 6;
const GAP_X = 96;
const GAP_Y = 40;
const MARGIN_X = 48;
const MARGIN_Y = 12;

export const EDGE_STYLE: Record<RelationshipStatus, { stroke: string; dash?: string; width: number; opacity: number }> = {
  confirmed: { stroke: "#6650e3", width: 2, opacity: 1 },
  suggested: { stroke: "#94a3b8", dash: "5 4", width: 1.75, opacity: 1 },
  rejected: { stroke: "#e11d48", dash: "2 4", width: 1.5, opacity: 0.6 },
};

/** Labels at the (from, to) ends; relationships point from the referencing side to the referenced side. */
const END_LABELS: Record<Cardinality, [string, string]> = { "1:N": ["N", "1"], "1:1": ["1", "1"], "N:M": ["N", "M"] };

type Role = "unique" | "ref";

/** Join columns per table, in the table's column order, with their inferred key role. */
function joinColumns(tables: TableProfile[], relationships: Relationship[]) {
  const roles = new Map<string, Role>();
  const key = (t: string, c: string) => `${t}\u0000${c}`;
  for (const r of relationships) {
    if (r.status === "rejected") continue;
    roles.set(key(r.from_table, r.from_column), r.cardinality === "1:1" ? "unique" : "ref");
    if (r.cardinality !== "N:M") roles.set(key(r.to_table, r.to_column), "unique");
    else if (!roles.has(key(r.to_table, r.to_column))) roles.set(key(r.to_table, r.to_column), "ref");
  }
  const used = new Set(relationships.flatMap((r) => [key(r.from_table, r.from_column), key(r.to_table, r.to_column)]));
  return new Map(
    tables.map((t) => [
      t.table_name,
      t.columns
        .filter((c) => used.has(key(t.table_name, c.name)))
        .map((c) => ({ name: c.name, role: roles.get(key(t.table_name, c.name)) ?? null })),
    ]),
  );
}

const clip = (text: string, max: number) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);

/** Plain SVG diagram: table nodes list their join columns; connectors run between those columns. */
export function RelationshipDiagram({ tables, relationships }: { tables: TableProfile[]; relationships: Relationship[] }) {
  const columnsPerRow = tables.length <= 2 ? tables.length : tables.length <= 4 ? 2 : 3;
  const joins = joinColumns(tables, relationships);
  const nodeHeight = (t: string) => HEADER_H + Math.max(joins.get(t)?.length ?? 0, 1) * ROW_H + NODE_PAD;

  const rowCount = Math.ceil(tables.length / Math.max(columnsPerRow, 1));
  const rowHeights = Array.from({ length: rowCount }, (_, row) =>
    Math.max(...tables.slice(row * columnsPerRow, (row + 1) * columnsPerRow).map((t) => nodeHeight(t.table_name))),
  );
  const rowTop = rowHeights.map((_, row) => MARGIN_Y + rowHeights.slice(0, row).reduce((s, h) => s + h + GAP_Y, 0));
  const nodes = new Map(
    tables.map((t, i) => {
      const col = i % columnsPerRow;
      const row = Math.floor(i / columnsPerRow);
      return [t.table_name, { table: t, col, x: MARGIN_X + col * (NODE_W + GAP_X), y: rowTop[row], h: nodeHeight(t.table_name) }];
    }),
  );
  const width = 2 * MARGIN_X + columnsPerRow * NODE_W + (columnsPerRow - 1) * GAP_X;
  const height = MARGIN_Y * 2 + rowHeights.reduce((s, h) => s + h, 0) + (rowCount - 1) * GAP_Y;

  const anchorY = (table: string, column: string) => {
    const node = nodes.get(table);
    const index = Math.max(joins.get(table)?.findIndex((c) => c.name === column) ?? 0, 0);
    return (node?.y ?? 0) + HEADER_H + index * ROW_H + ROW_H / 2;
  };

  return (
    <svg
      role="img"
      aria-label={`Diagram of ${tables.length} tables and ${relationships.length} relationships`}
      viewBox={`0 0 ${width} ${height}`}
      className="mx-auto block h-auto w-full"
      style={{ maxWidth: width }}
      fontFamily="var(--font-sans)"
    >
      {tables.map((t) => {
        const n = nodes.get(t.table_name);
        if (!n) return null;
        const cols = joins.get(t.table_name) ?? [];
        return (
          <g key={t.table_name}>
            <rect x={n.x} y={n.y} width={NODE_W} height={n.h} rx={10} fill="white" stroke="#e2e8f0" />
            <path
              d={`M${n.x} ${n.y + HEADER_H}V${n.y + 10}a10 10 0 0 1 10 -10H${n.x + NODE_W - 10}a10 10 0 0 1 10 10V${n.y + HEADER_H}Z`}
              fill="#f8fafc"
            />
            <line x1={n.x} x2={n.x + NODE_W} y1={n.y + HEADER_H} y2={n.y + HEADER_H} stroke="#e2e8f0" />
            <text x={n.x + 12} y={n.y + 19} fontSize={12} fontWeight={600} fontFamily="var(--font-mono)" fill="#0f172a">
              {clip(t.table_name, 15)}
            </text>
            <text x={n.x + NODE_W - 12} y={n.y + 19} fontSize={10} textAnchor="end" fill="#64748b">
              {formatNumber(t.row_count)} rows
            </text>
            {cols.length === 0 && (
              <text x={n.x + 12} y={n.y + HEADER_H + 15} fontSize={10.5} fontStyle="italic" fill="#94a3b8">
                no relationships
              </text>
            )}
            {cols.map((c, i) => {
              const y = n.y + HEADER_H + i * ROW_H;
              return (
                <g key={c.name}>
                  <text x={n.x + 12} y={y + 15} fontSize={11} fontFamily="var(--font-mono)" fill="#334155">
                    {clip(c.name, 20)}
                  </text>
                  {c.role && (
                    <g>
                      <rect
                        x={n.x + NODE_W - (c.role === "unique" ? 54 : 36)}
                        y={y + 4}
                        width={c.role === "unique" ? 44 : 26}
                        height={14}
                        rx={4}
                        fill={c.role === "unique" ? "#f5f4ff" : "#f1f5f9"}
                        stroke={c.role === "unique" ? "#dbd8fd" : "#e2e8f0"}
                        strokeDasharray="2 1.5"
                      />
                      <text
                        x={n.x + NODE_W - (c.role === "unique" ? 32 : 23)}
                        y={y + 14.5}
                        fontSize={9}
                        textAnchor="middle"
                        fill={c.role === "unique" ? "#5540c8" : "#64748b"}
                      >
                        {c.role}
                      </text>
                    </g>
                  )}
                </g>
              );
            })}
          </g>
        );
      })}

      {relationships.map((r) => {
        const a = nodes.get(r.from_table);
        const b = nodes.get(r.to_table);
        if (!a || !b) return null;
        const style = EDGE_STYLE[r.status];
        // Sides: facing each other across columns; both on the outer side within one column.
        const sameColumn = a.col === b.col;
        const outward = a.col === 0 && columnsPerRow > 1 ? -1 : 1;
        const da = sameColumn ? outward : a.col < b.col ? 1 : -1;
        const db = sameColumn ? outward : -da;
        const x1 = da > 0 ? a.x + NODE_W : a.x;
        const x2 = db > 0 ? b.x + NODE_W : b.x;
        const y1 = anchorY(r.from_table, r.from_column);
        const y2 = anchorY(r.to_table, r.to_column);
        const k = sameColumn ? 44 : Math.max(36, Math.abs(x2 - x1) / 2);
        const c1x = x1 + da * k;
        const c2x = x2 + db * k;
        const mid = { x: (x1 + 3 * c1x + 3 * c2x + x2) / 8, y: (y1 + 3 * y1 + 3 * y2 + y2) / 8 };
        const [fromLabel, toLabel] = END_LABELS[r.cardinality];
        return (
          <g key={r.id} opacity={style.opacity}>
            <title>{`${r.from_table}.${r.from_column} → ${r.to_table}.${r.to_column} · ${r.cardinality} · ${r.status}`}</title>
            <path
              d={`M${x1} ${y1}C${c1x} ${y1} ${c2x} ${y2} ${x2} ${y2}`}
              fill="none"
              stroke={style.stroke}
              strokeWidth={style.width}
              strokeDasharray={style.dash}
              strokeLinecap="round"
            />
            <circle cx={x1} cy={y1} r={3} fill="white" stroke={style.stroke} strokeWidth={1.5} />
            <circle cx={x2} cy={y2} r={3} fill="white" stroke={style.stroke} strokeWidth={1.5} />
            <text x={x1 + da * 9} y={y1 - 6} fontSize={10} fontWeight={600} textAnchor={da > 0 ? "start" : "end"} fill={style.stroke}>
              {fromLabel}
            </text>
            <text x={x2 + db * 9} y={y2 - 6} fontSize={10} fontWeight={600} textAnchor={db > 0 ? "start" : "end"} fill={style.stroke}>
              {toLabel}
            </text>
            {r.status === "rejected" && (
              <g>
                <circle cx={mid.x} cy={mid.y} r={7} fill="white" stroke={style.stroke} />
                <path d={`M${mid.x - 3} ${mid.y - 3}l6 6m0 -6l-6 6`} stroke={style.stroke} strokeWidth={1.5} strokeLinecap="round" />
              </g>
            )}
          </g>
        );
      })}
    </svg>
  );
}
