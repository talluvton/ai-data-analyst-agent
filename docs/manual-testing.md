# Manual testing with `demo-data/`

`demo-data/` holds two small, clean, synthetic CSV files for trying the app by hand. Upload them
through the normal upload area; the application has no special handling for them.

| File | Rows | Columns |
|---|---|---|
| `customers.csv` | 10 | `customer_id`, `customer_name`, `region` |
| `orders.csv` | 28 | `order_id`, `customer_id`, `order_date`, `quantity`, `unit_price`, `shipping_cost` |

**What the app should detect:**
- one relationship, `orders.customer_id → customers.customer_id`, with cardinality 1:N and status
  `suggested`;
- no data quality findings.

**Conventions:**
- All orders were placed between January and June 2025.
- Each region has 2–3 customers. One customer, Hannah Weiss (South), has no orders.
- **Revenue** means `quantity × unit_price` and excludes `shipping_cost`. Total revenue is
  **2,421.96**; total shipping is **128.00**.

The expected answers below were calculated independently with Python's `csv` module and exact decimal
arithmetic, without DuckDB or any application code. They were then cross-checked by running the same
questions through the app's own ingestion.

## Questions and expected answers

### 1. "What is the total revenue by region? Show it as a bar chart."
This needs a JOIN, a SUM and a bar chart.

| Region | Revenue | Orders |
|---|---:|---:|
| East | 801.00 | 7 |
| North | 791.96 | 10 |
| West | 447.00 | 5 |
| South | 382.00 | 6 |

East leads North by only 9.04, even though North has the most orders.

### 2. "Who are the top 3 customers by revenue, and how many orders did each place?"
This needs a JOIN, a GROUP BY and a ranking.

| Customer | Region | Revenue | Orders |
|---|---|---:|---:|
| Liam Patel | East | 526.00 | 4 |
| Ethan Garcia | North | 330.00 | 3 |
| Daniel Levi | East | 275.00 | 3 |

The 4th customer, Sofia Rossi, has 270.00.

### 3. "Show monthly revenue for 2025 as a line chart."
This needs date grouping and a line chart.

| Month | Revenue | Orders |
|---|---:|---:|
| 2025-01 | 338.96 | 5 |
| 2025-02 | 286.00 | 4 |
| 2025-03 | 455.00 | 5 |
| 2025-04 | 468.00 | 4 |
| 2025-05 | 441.00 | 5 |
| 2025-06 | 433.00 | 5 |

Revenue is highest in April and lowest in February.

### 4. "Compare the average shipping cost per order and the average order value across regions."
This needs a JOIN, averages and a comparison.

| Region | Avg shipping per order | Avg order value (revenue / orders) |
|---|---:|---:|
| West | 6.00 | 89.40 |
| North | 5.60 | 79.20 |
| South | 4.50 | 63.67 |
| East | 2.14 | 114.43 |

East has the highest order value but the lowest shipping cost: all four of Liam Patel's East orders
shipped for 0.00.

### 5. "Which customers have never placed an order, and how many customers does each region have?"
This needs a LEFT JOIN (anti-join) and a count.
- Customers without orders: only **Hannah Weiss** (South).
- Customers per region: North 3, South 3, East 2, West 2.

## Hebrew check
Ask question 1 in Hebrew: "מה סך ההכנסות לפי אזור? הצג כתרשים עמודות". The answer should come back
in Hebrew with the same numbers as question 1.
