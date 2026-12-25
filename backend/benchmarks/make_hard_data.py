"""Write the datasets of the hard and the tables suite. The seed is fixed, so they never change.

The first four have the kind of mess real exports have: spellings that differ, dates and amounts stored as
text, codes for missing values, a totals row among the data, refunds, and short column names. The last function writes four files
that belong together, for questions that need a join.
Run it with `python -m benchmarks.make_hard_data`.
"""

import csv
import random
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta

from benchmarks.suite import DATASETS_DIR

Row = Sequence[object]
SEED = 2025


def _write(name: str, header: Sequence[str], rows: Iterable[Row]) -> None:
    with (DATASETS_DIR / f"{name}.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def clinic_visits(rng: random.Random) -> None:
    """Dates as DD/MM/YYYY, fees as "$1,250.00", one department spelled in several ways."""
    spellings = {
        "Cardiology": ["Cardiology", "cardiology", "CARDIOLOGY", "Cardiology "],
        "Radiology": ["Radiology", "radiology"],
        "Pediatrics": ["Pediatrics", "PEDIATRICS"],
        "Dermatology": ["Dermatology"],
    }
    rows = []
    for number in range(1, 141):
        department = rng.choice(list(spellings))
        day = date(2025, 1, 1) + timedelta(days=rng.randrange(365))
        wait = rng.choice(["N/A", "", *[str(rng.randrange(4, 95)) for _ in range(10)]])
        rows.append(
            [
                f"P{rng.randrange(1, 71):03d}",
                f"{day:%d/%m/%Y}",
                rng.choice(spellings[department]),
                wait,
                f"${rng.randrange(60, 2400) + rng.choice([0, 0.5]):,.2f}",
                rng.choice(["DIS", "DIS", "DIS", "ADM", "REF"]),
                rng.choice(["Y", "Y", "N", ""]),
            ]
        )
    header = ["Pt ID", "Visit Dt", "Dept.", "Wait (min)", "Fee", "Outcome", "Insured?"]
    _write("clinic_visits", header, rows)


def fleet_trips(rng: random.Random) -> None:
    """Short column names, status codes, and -999 where the fuel reading is missing."""
    rows = []
    for number in range(1, 151):
        start = datetime(2025, 3, 1, 5) + timedelta(minutes=rng.randrange(60 * 24 * 90))
        distance = round(rng.uniform(8, 420), 1)
        status = rng.choice(["C", "C", "C", "C", "X", "P"])
        ended = start + timedelta(minutes=int(distance * rng.uniform(0.9, 1.6)))
        fuel = -999 if rng.random() < 0.12 else round(distance * rng.uniform(0.07, 0.16), 1)
        rows.append(
            [
                number,
                f"VAN-{rng.randrange(1, 9):02d}",
                rng.choice(["amir", "bea", "chen", "dora", "eli"]),
                f"{start:%Y-%m-%d %H:%M}",
                f"{ended:%Y-%m-%d %H:%M}" if status == "C" else "",
                distance if status != "X" else 0,
                fuel if status != "X" else 0,
                status,
            ]
        )
    _write("fleet_trips", ["trip", "veh", "drv", "dep_ts", "arr_ts", "km", "fuel_l", "st"], rows)


def plant_output(rng: random.Random) -> None:
    """One column per month, and a totals row that must not be counted twice."""
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun"]
    rows: list[list[object]] = []
    for site, country in [
        ("Aachen", "DE"), ("Bilbao", "ES"), ("Cork", "IE"), ("Dresden", "DE"),
        ("Evora", "PT"), ("Faro", "PT"), ("Gijon", "ES"), ("Hamburg", "DE"),
    ]:  # fmt: skip
        for line in ("A", "B"):
            rows.append([site, country, line, *[rng.randrange(120, 980) for _ in months]])
    totals = [sum(int(str(row[3 + i])) for row in rows) for i in range(len(months))]
    rows[3][5] = ""  # Nobody reported this month. The totals row was typed by hand before that.
    rows.append(["TOTAL", "", "", *totals])
    _write("plant_output", ["Site", "Country", "Line", *months], rows)


def donations(rng: random.Random) -> None:
    """Refunds as negative amounts, two currencies, repeated donors and look-alike campaigns."""
    campaigns = ["Spring Gala", "Spring Appeal", "Winter Appeal", "School Books"]
    donors = [f"donor{n:02d}@example.org" for n in range(1, 41)]
    rows = []
    for number in range(1001, 1161):
        day = date(2024, 1, 1) + timedelta(days=rng.randrange(700))
        amount = rng.choice([10, 20, 25, 50, 75, 100, 250, 500])
        refunded = rng.random() < 0.1
        donor = rng.choice(donors)
        rows.append(
            [
                number,
                "" if rng.random() < 0.05 else day.isoformat(),
                donor.upper() if rng.random() < 0.2 else donor,
                rng.choice(campaigns),
                -amount if refunded else amount,
                rng.choice(["EUR", "EUR", "USD"]),
                rng.choice(["card", "bank", "cash"]),
            ]
        )
    header = ["ref", "received", "donor_email", "campaign", "amt", "ccy", "via"]
    _write("donations", header, rows)


def club_files(rng: random.Random) -> None:
    """Members who never bought anything, and goals that repeat a city, as purchases do."""
    cities = ["Lyon", "Porto", "Graz", "Turku"]
    members = [
        [
            f"M{number:03d}",
            rng.choice(cities),
            rng.choice(["basic", "basic", "plus", "gold"]),
            (date(2023, 1, 1) + timedelta(days=rng.randrange(900))).isoformat(),
        ]
        for number in range(1, 46)
    ]
    _write("club_members", ["member_id", "city", "tier", "joined"], members)
    names = ["Tent", "Stove", "Rope", "Lamp", "Boots", "Map", "Bottle", "Jacket", "Skis", "Helmet"]
    catalog = [
        [f"SKU-{i:02d}", name, rng.choice(["Alpina", "Borealis", "Cima"]), rng.randrange(8, 240)]
        for i, name in enumerate(names, start=1)
    ]
    _write("club_catalog", ["sku", "product", "maker", "price"], catalog)
    buyers = [member[0] for member in members if rng.random() > 0.2]
    purchases = [
        [
            number,
            rng.choice(buyers),
            f"SKU-{rng.randrange(1, 10):02d}",  # Nobody buys the last product.
            rng.randrange(1, 6),
            (date(2025, 1, 1) + timedelta(days=rng.randrange(181))).isoformat(),
        ]
        for number in range(1, 181)
    ]
    header = ["purchase_id", "member_id", "sku", "units", "bought_on"]
    _write("club_purchases", header, purchases)
    goals = [
        [city, f"2025-{month:02d}-01", rng.randrange(20, 60)]
        for city in cities
        for month in range(1, 7)
    ]
    _write("club_goals", ["city", "month", "goal_units"], goals)


if __name__ == "__main__":
    club_files(random.Random(SEED + 10))
    for number, make in enumerate((clinic_visits, fleet_trips, plant_output, donations)):
        make(random.Random(SEED + number))
