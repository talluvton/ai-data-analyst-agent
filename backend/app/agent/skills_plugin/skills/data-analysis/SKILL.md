---
name: data-analysis
description: Methodology for analytical questions about tabular data - framing the question, descriptive statistics, comparisons, trends over time, outliers, and interpreting data quality issues before reporting results. Use for any question that needs calculations, aggregation or interpretation of the data.
---

# Data analysis methodology

## 1. Frame the question
- Restate what is being measured, over which rows, at which grain (per row, per entity, per period).
- Identify the measure, the dimensions, any filters and the time window. If the question is
  ambiguous, pick the most reasonable reading, say which one you used, and offer the alternative.

## 2. Inspect before querying
- Check column types, roles, missing values and data quality findings for every column you use.
- Text columns that hold numbers (for example decimal commas or mixed formats) need an explicit,
  documented conversion in SQL (`TRY_CAST`, `replace`), and the affected rows must be reported.
- Confirm value sets of categorical filters with a quick `SELECT DISTINCT` instead of guessing
  spellings or casing.

## 3. Descriptive statistics
- Report counts with the base ("312 of 4,000 rows, 7.8%").
- Compare mean and median; when they differ a lot the distribution is skewed, so prefer the median
  for "typical" values and mention the skew.
- Report spread (min, max, percentiles via `quantile_cont`) when variability matters.
- `COUNT(column)` ignores NULLs while `COUNT(*)` does not; choose deliberately and say which.

## 4. Comparisons
- Use consistent denominators across groups; show both absolute values and shares or rates.
- Small groups produce unstable rates: show the group size next to any rate.
- Rank with `ORDER BY ... DESC` and state ties explicitly.

## 5. Trends over time
- Choose a time grain that matches the question (`date_trunc('month', col)`).
- Flag incomplete first or last periods instead of reading them as a drop or spike.
- Compare like with like (same period of a previous year) before claiming growth or seasonality.

## 6. Outliers
- Detect with the IQR rule or z-scores in SQL, then investigate the rows before concluding.
- Never silently exclude outliers. If you exclude them in an analysis, say how many and show the
  result with and without them.

## 7. Data quality while analyzing
- Missing values: state how many rows were excluded and whether that could bias the result.
- Duplicate rows: report them; if they affect totals, show the impact rather than silently
  deduplicating.
- Never claim the data was cleaned or fixed. The uploaded data is never modified.

## 8. Reporting
- Lead with the direct answer, then the supporting numbers, then caveats.
- Give numbers with units and sensible rounding; keep percentages and their bases together.
- Separate facts (query results) from interpretation (possible explanations).
- Mention limitations: missing values, truncation, small samples, assumptions you made.
