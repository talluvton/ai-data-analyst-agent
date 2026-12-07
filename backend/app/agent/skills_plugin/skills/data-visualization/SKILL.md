---
name: data-visualization
description: Methodology for creating clear, honest charts with create_chart - choosing the chart type, aggregating to the chart grain, sorting, limiting categories, labeling, and avoiding misleading charts. Use whenever the user asks for a chart, graph, plot or visualization, or when a chart would clearly help explain a result.
---

# Data visualization methodology

## 1. Decide whether a chart helps
- Chart when the shape of the data matters (ranking, trend, distribution, relationship).
- A single number or a two-row comparison does not need a chart.

## 2. Choose the chart type
- bar: compare categories or rankings. Sort by value unless the categories have a natural order.
- line: values over continuous time. Use area only for a single cumulative or volume series.
- pie: parts of a whole, at most 6 slices, only when the values are non-negative and add up to a
  meaningful total. Otherwise use a bar chart.
- scatter: relationship between two numeric measures, one point per entity.

## 3. Shape the data in SQL
- Aggregate in the query to exactly one row per x value (the chart grain).
- Give result columns readable aliases; they become axis and legend labels.
- For time series, truncate dates to the chosen grain and order by time.
- Limit categories to a readable number (about 10-15): show the top N and group the rest as
  "Other", or say in the answer that only the top N are shown.

## 4. Keep it honest
- Bars start at zero; do not compare series with different units in one chart.
- Avoid dual axes and pie charts for non-additive measures (averages, rates).
- Apply the relational-analysis rules to any join used by the chart query to avoid inflated values.
- If the chart is truncated, say so in the answer.

## 5. Label clearly
- The title states what is shown and over which scope or period.
- Set axis labels with units when the column alias is not self-explanatory.
- The chart tool returns the charted rows: use them in the answer instead of re-running the query.
- After creating the chart, state the key values and the main takeaway in one or two sentences.
