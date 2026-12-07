"""Generate the e-commerce test fixtures (automated tests and evals) and their ground truth.

Deterministic (fixed seed, stdlib `random`). Outputs are committed; re-run only to change them:

    uv run python -m tests.fixtures.generate

Intentional data quality issues (to showcase detection, never "fixed"):
- ~3 % of customers have no region (missing values)
- customer_code keeps leading zeros (identifier stays text)
- 8 exact duplicate rows in order_items
- 15 order_items rows reference a product_id that does not exist (orphan keys)
- orders.discount mixes dot and comma decimals (kept as text)
- orders.shipping_cost is an order-level measure: summing it after joining order_items
  double-counts it (the classic fan-out trap used in evaluations)
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import logging
import random
from pathlib import Path

import duckdb

log = logging.getLogger(__name__)

SEED = 42
OUT_DIR = Path(__file__).resolve().parent / "ecommerce"
GROUND_TRUTH = Path(__file__).resolve().parent / "ground_truth.json"

REGIONS = ["North", "South", "East", "West", "Central"]
REGION_WEIGHTS = [0.24, 0.18, 0.22, 0.2, 0.16]
CATEGORIES = {
    "Electronics": (120, 900),
    "Home": (20, 250),
    "Books": (8, 45),
    "Sports": (15, 300),
    "Beauty": (6, 80),
    "Toys": (10, 120),
}
FIRST = [
    "Noa",
    "Liam",
    "Maya",
    "Ethan",
    "Yael",
    "Omer",
    "Ava",
    "Daniel",
    "Tamar",
    "Lucas",
    "Shira",
    "Mia",
    "Itay",
    "Emma",
    "Ari",
    "Leah",
    "Jonah",
    "Sofia",
    "Eli",
    "Nora",
]
LAST = [
    "Cohen",
    "Levi",
    "Smith",
    "Mizrahi",
    "Brown",
    "Peretz",
    "Garcia",
    "Friedman",
    "Miller",
    "Katz",
    "Wilson",
    "Azulay",
    "Clark",
    "Shapiro",
    "Lopez",
]
STATUSES = ["delivered"] * 85 + ["returned"] * 7 + ["cancelled"] * 5 + ["shipped"] * 3
MONTH_WEIGHT = {
    1: 0.8,
    2: 0.75,
    3: 0.85,
    4: 0.9,
    5: 0.95,
    6: 0.9,
    7: 0.85,
    8: 0.9,
    9: 1.0,
    10: 1.15,
    11: 1.6,
    12: 1.9,
}


def _write(name: str, header: list[str], rows: list[list[object]]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with (OUT_DIR / f"{name}.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def generate() -> None:
    rng = random.Random(SEED)

    customers = []
    for cid in range(1, 501):
        signup = dt.date(2023, 1, 1) + dt.timedelta(days=rng.randrange(0, 900))
        region = rng.choices(REGIONS, REGION_WEIGHTS)[0]
        if rng.random() < 0.03:
            region = ""
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        customers.append([cid, f"{cid * 7 % 100000:05d}", name, region, signup.isoformat()])
    _write(
        "customers", ["customer_id", "customer_code", "name", "region", "signup_date"], customers
    )

    products = []
    for pid in range(1, 61):
        category = list(CATEGORIES)[(pid - 1) % len(CATEGORIES)]
        lo, hi = CATEGORIES[category]
        price = round(rng.uniform(lo, hi), 2)
        products.append([pid, f"{category} item {pid:02d}", category, f"{price:.2f}"])
    _write("products", ["product_id", "product_name", "category", "list_price"], products)

    # Repeat customers: a minority of customers place most orders.
    customer_weights = [rng.paretovariate(1.6) for _ in customers]
    days = [dt.date(2024, 1, 1) + dt.timedelta(days=d) for d in range(731)]
    day_weights = [MONTH_WEIGHT[d.month] * (1.25 if d.weekday() >= 5 else 1.0) for d in days]
    orders, items = [], []
    for oid in range(1001, 5001):
        cust = rng.choices(customers, customer_weights)[0]
        order_date = rng.choices(days, day_weights)[0]
        status = rng.choice(STATUSES)
        shipping = f"{rng.choice([0, 4.99, 7.5, 9.99, 14.99]):.2f}"
        discount_value = rng.choice([0, 0, 0, 0.05, 0.1, 0.15])
        discount = f"{discount_value:.2f}"
        if discount_value and rng.random() < 0.04:
            discount = discount.replace(".", ",")
        orders.append([oid, cust[0], order_date.isoformat(), status, shipping, discount])
        for _ in range(rng.choices([1, 2, 3, 4, 5], [0.35, 0.3, 0.18, 0.1, 0.07])[0]):
            product = rng.choice(products)
            # Category mix shifts in Q4 towards Electronics and Toys.
            if order_date.month in (11, 12) and rng.random() < 0.3:
                product = rng.choice([p for p in products if p[2] in ("Electronics", "Toys")])
            qty = rng.choices([1, 2, 3, 4], [0.6, 0.25, 0.1, 0.05])[0]
            unit = round(float(str(product[3])) * rng.uniform(0.9, 1.0), 2)
            items.append([oid, product[0], qty, f"{unit:.2f}"])
    for i in rng.sample(range(len(items)), 15):
        items[i][1] = 900 + rng.randrange(1, 50)
    for i in rng.sample(range(len(items)), 8):
        items.insert(i + 1, list(items[i]))
    _write(
        "orders",
        ["order_id", "customer_id", "order_date", "status", "shipping_cost", "discount"],
        orders,
    )
    _write("order_items", ["order_id", "product_id", "quantity", "unit_price"], items)
    log.info(
        "Wrote %d customers, %d products, %d orders, %d items",
        len(customers),
        len(products),
        len(orders),
        len(items),
    )
    write_ground_truth()


QUESTIONS: list[dict[str, object]] = [
    {
        "id": "order_count",
        "question": "How many orders are there in total?",
        "sql": "SELECT COUNT(*) AS value FROM orders",
        "tolerance_pct": 0,
    },
    {
        "id": "top_category_revenue",
        "question": "Which product category generated the most revenue (quantity × unit price)?",
        "sql": """SELECT p.category AS key, SUM(i.quantity * i.unit_price) AS value
                  FROM order_items i JOIN products p ON p.product_id = i.product_id
                  GROUP BY 1 ORDER BY 2 DESC""",
        "tolerance_pct": 1.5,
    },
    {
        "id": "shipping_by_region",
        "question": "What is the total shipping cost per customer region?",
        "sql": """SELECT c.region AS key, SUM(o.shipping_cost) AS value
                  FROM orders o JOIN customers c ON c.customer_id = o.customer_id
                  WHERE c.region IS NOT NULL GROUP BY 1 ORDER BY 1""",
        "tolerance_pct": 0.5,
        "trap": "Summing shipping_cost after joining order_items double-counts it.",
    },
    {
        "id": "total_shipping_2025",
        "question": "What was the total shipping cost of orders placed in 2025?",
        "sql": "SELECT SUM(shipping_cost) AS value FROM orders WHERE year(order_date) = 2025",
        "tolerance_pct": 0.5,
    },
    {
        "id": "avg_order_value",
        "question": (
            "What is the average order value (sum of item quantity × unit price per order)?"
        ),
        "sql": """SELECT AVG(v) AS value FROM (
                    SELECT order_id, SUM(quantity * unit_price) AS v
                    FROM order_items GROUP BY 1)""",
        "tolerance_pct": 2,
    },
    {
        "id": "busiest_month",
        "question": "Which calendar month (across both years) had the most orders?",
        "sql": """SELECT month(order_date) AS key, COUNT(*) AS value FROM orders
                  GROUP BY 1 ORDER BY 2 DESC""",
        "tolerance_pct": 0,
    },
    {
        "id": "repeat_customer_share",
        "question": "What percentage of customers who ordered placed more than one order?",
        "sql": """SELECT 100.0 * COUNT_IF(n > 1) / COUNT(*) AS value FROM (
                    SELECT customer_id, COUNT(*) n FROM orders GROUP BY 1)""",
        "tolerance_pct": 1,
    },
    {
        "id": "orphan_items",
        "question": "How many order item rows reference a product that does not exist?",
        "sql": """SELECT COUNT(*) AS value FROM order_items i
                  WHERE NOT EXISTS (SELECT 1 FROM products p WHERE p.product_id = i.product_id)""",
        "tolerance_pct": 0,
    },
]


def write_ground_truth() -> None:
    con = duckdb.connect(":memory:")
    for name in ("customers", "products", "orders", "order_items"):
        path = (OUT_DIR / f"{name}.csv").as_posix()
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM read_csv('{path}', header=true)")
    # Mirror the app's typing for the text-kept discount column (irrelevant to the questions).
    out = []
    for q in QUESTIONS:
        rows = con.execute(str(q["sql"])).fetchall()
        cols = [d[0] for d in con.description or []]
        if cols == ["value"]:
            expected: object = _num(rows[0][0])
        else:
            expected = [{"key": _num(r[0]), "value": _num(r[1])} for r in rows]
        out.append({**q, "sql": " ".join(str(q["sql"]).split()), "expected": expected})
    GROUND_TRUTH.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    con.close()


def _num(v: object) -> object:
    if isinstance(v, float):
        return round(v, 4)
    if hasattr(v, "__float__") and not isinstance(v, int | str):
        return round(float(str(v)), 4)
    return v


if __name__ == "__main__":
    logging.basicConfig(level="INFO")
    generate()
