"""What the demo account contains: made-up tables, and questions with queries that answer them."""

import csv
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any, NamedTuple

# Oldest first, like everything below.
DATASETS = ["employees", "support_tickets", "marketing_spend", "customers", "store_orders"]
BENCHMARKS = Path(__file__).parent.parent / "benchmarks" / "datasets"
REGIONS = {"North": 1.0, "South": 0.8, "East": 1.25, "West": 1.5}
PRODUCTS = {
    "Furniture": [("Oak desk", 420), ("Lounge chair", 310), ("Bookshelf", 180)],
    "Lighting": [("Desk lamp", 58), ("Floor lamp", 130), ("Pendant light", 95)],
    "Textiles": [("Wool throw", 72), ("Linen curtains", 88), ("Area rug", 240)],
    "Kitchen": [("Stoneware set", 110), ("Chef knife", 85), ("Cast iron pan", 64)],
}
FIRST = [
    "Ana",
    "Ben",
    "Chloe",
    "Dev",
    "Elif",
    "Femi",
    "Grace",
    "Hugo",
    "Ines",
    "Jonas",
    "Kavya",
    "Liam",
    "Mara",
    "Noah",
    "Olga",
    "Priya",
]
LAST = [
    "Adler",
    "Bianchi",
    "Costa",
    "Dubois",
    "Evans",
    "Fischer",
    "Garcia",
    "Haddad",
    "Ito",
    "Jensen",
    "Kaur",
    "Lopez",
]
CITIES = {"Lisbon": "Portugal", "Berlin": "Germany", "Lyon": "France", "Leeds": "United Kingdom"}


class Question(NamedTuple):
    dataset: str
    text: str
    sql: str


def orders() -> list[dict[str, Any]]:
    rng = random.Random(7)
    rows = []
    start = date(2024, 1, 1)
    for number in range(2600):
        day = start + timedelta(days=int(730 * rng.random() ** 0.8))
        # More orders are kept before the holidays, so that the data has a season.
        while day.month not in (11, 12) and rng.random() < 0.18:
            day = start + timedelta(days=rng.randrange(730))
        category = rng.choices(list(PRODUCTS), weights=[4, 3, 2, 3])[0]
        product, price = rng.choice(PRODUCTS[category])
        rows.append(
            {
                "order_id": 10001 + number,
                "order_date": day.isoformat(),
                "region": rng.choices(list(REGIONS), weights=list(REGIONS.values()))[0],
                "channel": rng.choices(["Online", "Store", "Partner"], weights=[6, 3, 1])[0],
                "category": category,
                "product": product,
                "quantity": rng.choices([1, 2, 3, 4, 6], weights=[50, 25, 12, 8, 5])[0],
                "unit_price": round(price * rng.uniform(0.92, 1.12), 2),
                "discount": rng.choices([0, 0.05, 0.1, 0.2, ""], weights=[60, 14, 12, 8, 6])[0],
                "status": rng.choices(["Delivered", "Returned", "Cancelled"], weights=[90, 7, 3])[
                    0
                ],
            }
        )
    return sorted(rows, key=lambda row: str(row["order_date"]))


def customers() -> list[dict[str, Any]]:
    """Has personal data, and small mistakes for the cleaning page to find."""
    rng = random.Random(11)
    rows = []
    for number in range(480):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        city = rng.choice(list(CITIES))
        plan = rng.choices(["Free", "Team", "Business"], weights=[5, 3, 2])[0]
        calls = rng.choices(range(8), weights=[30, 22, 16, 11, 8, 6, 4, 3])[0]
        spend = {"Free": 0, "Team": 49, "Business": 240}[plan] * rng.uniform(0.8, 1.9)
        churned = rng.random() < 0.06 + calls * 0.06
        rows.append(
            {
                "customer_id": f"C{number + 1:04d}",
                "full_name": f"{first} {last}",
                "email": f"{first}.{last}{number}@example.com".lower(),
                "phone": f"+44 20 7946 {rng.randrange(1000):04d}",
                "city": rng.choices([city, f" {city} ", city.upper()], weights=[90, 6, 4])[0],
                "country": CITIES[city] if rng.random() > 0.05 else "",
                "plan": plan,
                "signup_date": (date(2023, 1, 1) + timedelta(days=rng.randrange(900))).isoformat(),
                "monthly_spend": round(spend, 2),
                "support_calls": calls,
                "churned": churned,
            }
        )
    return rows + rows[:6]


def marketing() -> list[dict[str, Any]]:
    rng = random.Random(3)
    rows = []
    for offset in range(365):
        day = date(2025, 1, 1) + timedelta(days=offset)
        for channel, budget, clicks_per_unit in (
            ("Search", 320, 0.9),
            ("Social", 210, 1.4),
            ("Email", 60, 3.1),
        ):
            spend = budget * (1 + 0.25 * (day.month in (11, 12))) * rng.uniform(0.7, 1.3)
            clicks = int(spend * clicks_per_unit * rng.uniform(0.8, 1.2))
            rows.append(
                {
                    "date": day.isoformat(),
                    "channel": channel,
                    "spend": round(spend, 2),
                    "impressions": clicks * rng.randrange(28, 46),
                    "clicks": clicks,
                    "conversions": int(clicks * rng.uniform(0.02, 0.06)),
                }
            )
    return rows


def write_datasets(folder: Path) -> list[Path]:
    return [*(BENCHMARKS / f"{name}.csv" for name in DATASETS[:2]), *write_generated(folder)]


def write_generated(folder: Path) -> list[Path]:
    """The tables that need nothing but this file, so a server can make them too."""
    paths = []
    for name, rows in zip(DATASETS[2:], (marketing(), customers(), orders()), strict=True):
        path = folder / f"{name}.csv"
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        paths.append(path)
    return paths


# Each line is one conversation.
CONVERSATIONS: list[list[Question]] = [
    [
        Question(
            "employees",
            "What is the average salary by department?",
            "SELECT department, ROUND(AVG(salary)) AS average_salary FROM dataset "
            "GROUP BY department ORDER BY average_salary DESC",
        ),
    ],
    [
        Question(
            "support_tickets",
            "Which channel takes longest to resolve?",
            "SELECT channel, ROUND(AVG(resolution_hours), 1) AS average_hours FROM dataset "
            "GROUP BY channel ORDER BY average_hours DESC",
        ),
        Question(
            "support_tickets",
            "How does satisfaction differ by priority?",
            "SELECT priority, ROUND(AVG(satisfaction), 2) AS average_satisfaction FROM dataset "
            "GROUP BY priority ORDER BY average_satisfaction DESC",
        ),
    ],
    [
        Question(
            "marketing_spend",
            "Which channel has the lowest cost per conversion?",
            "SELECT channel, ROUND(SUM(spend) / SUM(conversions), 2) AS cost_per_conversion "
            "FROM dataset GROUP BY channel ORDER BY cost_per_conversion",
        ),
        Question(
            "marketing_spend",
            "Show spend by month",
            "SELECT DATE_TRUNC('month', date) AS month, ROUND(SUM(spend)) AS spend "
            "FROM dataset GROUP BY month ORDER BY month",
        ),
    ],
    [
        Question(
            "customers",
            "Do customers who call support more often leave?",
            "SELECT CAST(support_calls AS VARCHAR) AS support_calls, "
            "ROUND(100.0 * AVG(CASE WHEN churned THEN 1 ELSE 0 END), 1) AS churn_percent "
            "FROM dataset GROUP BY support_calls ORDER BY support_calls",
        ),
        Question(
            "customers",
            "How many customers are on each plan?",
            "SELECT plan, COUNT(*) AS customers FROM dataset GROUP BY plan ORDER BY customers DESC",
        ),
    ],
    [
        Question(
            "store_orders",
            "What share of orders is returned in each category?",
            "SELECT category, ROUND(100.0 * AVG(CASE WHEN status = 'Returned' THEN 1 ELSE 0 END), 1)"
            " AS returned_percent FROM dataset GROUP BY category ORDER BY returned_percent DESC",
        ),
    ],
    [
        Question(
            "store_orders",
            "Which region brings in the most revenue?",
            "SELECT region, ROUND(SUM(quantity * unit_price)) AS revenue FROM dataset "
            "WHERE status = 'Delivered' GROUP BY region ORDER BY revenue DESC",
        ),
        Question(
            "store_orders",
            "Show revenue by month",
            "SELECT DATE_TRUNC('month', order_date) AS month, "
            "ROUND(SUM(quantity * unit_price)) AS revenue FROM dataset "
            "WHERE status = 'Delivered' GROUP BY month ORDER BY month",
        ),
        Question(
            "store_orders",
            "What are the 5 best-selling products?",
            "SELECT product, SUM(quantity) AS units FROM dataset "
            "WHERE status = 'Delivered' GROUP BY product ORDER BY units DESC LIMIT 5",
        ),
        Question(
            "store_orders",
            "What is the total revenue?",
            "SELECT ROUND(SUM(quantity * unit_price)) AS revenue FROM dataset "
            "WHERE status = 'Delivered'",
        ),
        Question(
            "store_orders",
            "List the largest orders with their region and product",
            "SELECT order_id, order_date, region, product, quantity, "
            "ROUND(quantity * unit_price, 2) AS value FROM dataset ORDER BY value DESC LIMIT 25",
        ),
    ],
]
QUESTIONS = {question.text: question for turns in CONVERSATIONS for question in turns}

METRICS = {
    "Revenue": "SUM(quantity * unit_price)",
    "Average order value": "AVG(quantity * unit_price)",
    "Cost per conversion": "SUM(spend) / SUM(conversions)",
    "Click-through rate": "SUM(clicks) / SUM(impressions)",
    "Churn rate": "AVG(CASE WHEN churned THEN 1 ELSE 0 END)",
}
# (name, [(title, question, is wide)])
DASHBOARDS: list[tuple[str, list[tuple[str, str, bool]]]] = [
    ("Support quality", [("Hours to resolve", "Which channel takes longest to resolve?", False)]),
    (
        "Marketing performance",
        [
            ("Spend by month", "Show spend by month", True),
            (
                "Cost per conversion",
                "Which channel has the lowest cost per conversion?",
                False,
            ),
            ("Churn by support calls", "Do customers who call support more often leave?", False),
        ],
    ),
    (
        "Store overview",
        [
            ("Total revenue", "What is the total revenue?", False),
            ("Customers by plan", "How many customers are on each plan?", False),
            ("Revenue by month", "Show revenue by month", True),
            ("Revenue by region", "Which region brings in the most revenue?", False),
            ("Best-selling products", "What are the 5 best-selling products?", False),
        ],
    ),
]
DESCRIPTIONS = {
    "store_orders": {
        "unit_price": "Price of one item in euros, before the discount",
        "discount": "Share of the price, so 0.1 means 10%",
        "status": "Returned and cancelled orders bring in no revenue",
    },
}
