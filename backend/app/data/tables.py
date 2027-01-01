"""Questions over several datasets: names for the extra tables, and how they fit together.

The dataset that is open is always the table "dataset". The others get a name made from theirs.
"""

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import duckdb
import sqlglot
from pydantic import AfterValidator, StringConstraints
from sqlglot import exp

from app.data.query_runner import MEMORY_LIMIT, THREADS

MAIN_TABLE = "dataset"
MAX_OTHER_TABLES = 3
MAX_NAME_CHARS = 40
NAME_PATTERN = r"^[a-z_][a-z0-9_]{0,39}$"
MAX_PAIRS = 16  # Compared between two tables. Each one reads both files.
MAX_LINKS = 3
MIN_OVERLAP = 0.3
MIN_OVERLAP_OTHER_NAME = 0.8
MIN_DISTINCT_OTHER_NAME = 5


def _check(tables: dict[str, UUID]) -> dict[str, UUID]:
    if len(tables) > MAX_OTHER_TABLES:
        raise ValueError(f"at most {MAX_OTHER_TABLES} more tables")
    if MAIN_TABLE in tables:
        raise ValueError(f'"{MAIN_TABLE}" is the name of the main table')
    return tables


Tables = Annotated[
    dict[Annotated[str, StringConstraints(pattern=NAME_PATTERN)], UUID], AfterValidator(_check)
]


@dataclass(frozen=True)
class OtherTable:
    id: UUID
    title: str
    path: Path
    columns: Mapping[str, str]
    profile: Mapping[str, Any] | None
    descriptions: Mapping[str, str] | None = None


@dataclass(frozen=True)
class Link:
    left: str
    left_column: str
    right: str
    right_column: str
    overlap: float
    left_unique: bool
    right_unique: bool
    same_type: bool

    def describe(self) -> str:
        left = f'{self.left}."{self.left_column}"'
        right = f'{self.right}."{self.right_column}"'
        if not self.same_type:
            left, right = f"CAST({left} AS VARCHAR)", f"CAST({right} AS VARCHAR)"
        if self.right_unique:
            note = f"one {self.right} row for each value"
        elif self.left_unique:
            note = f"one {self.left} row for each value"
        else:
            note = "values repeat in both tables"
        return f"- {left} = {right} ({self.overlap:.0%} of values match, {note})"


def name_tables(titles: Sequence[str], taken: Collection[str] = (MAIN_TABLE,)) -> list[str]:
    """A short SQL name for each dataset, such as "customers" for "Customers (2025).csv"."""
    used, names = set(taken), []
    for title in titles:
        stem = re.sub(
            r"\.(csv|tsv|xlsx?|jsonl|ndjson|json|parquet)$", "", title.strip(), flags=re.IGNORECASE
        )
        base = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_") or "table"
        base = (f"t_{base}" if base[0].isdigit() else base)[:MAX_NAME_CHARS].rstrip("_")
        name, number = base, 2
        while name in used or name.upper() in _KEYWORDS:
            suffix = f"_{number}"
            name, number = base[: MAX_NAME_CHARS - len(suffix)] + suffix, number + 1
        used.add(name)
        names.append(name)
    return names


# Words that DuckDB does not accept as a bare table name, and that files are likely to have.
_KEYWORDS = frozenset(
    ["ALL", "ANALYZE", "CASE", "CHECK", "COLUMN", "DEFAULT", "DESC", "END", "FROM", "GROUP"]
    + ["LIMIT", "OFFSET", "ORDER", "PRIMARY", "REFERENCES", "SELECT", "SUMMARIZE", "TABLE"]
    + ["UNION", "UNIQUE", "USER", "USING", "WHERE", "WINDOW", "WITH"]
)


def used_tables(sql: str, names: Collection[str]) -> set[str]:
    """Which of the extra tables a query that passed validation reads."""
    tree = sqlglot.parse_one(sql, read="duckdb")
    found = {table.name.lower() for table in tree.find_all(exp.Table)}
    return {name for name in names if name.lower() in found}


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _singular(name: str) -> str:
    return f"{name[:-3]}y" if name.endswith("ies") else name.removesuffix("s")


def _same_key(left: str, left_table: str, right: str, right_table: str) -> bool:
    """Whether two column names look like the same key: "customer_id" and "id" of customers."""
    a, b = _plain(left), _plain(right)
    if a == b:
        return a not in {"id", "name"}
    in_right = {_singular(_plain(right_table)) + end for end in ("id", "code", "no", "key", "")}
    in_left = {_singular(_plain(left_table)) + end for end in ("id", "code", "no", "key", "")}
    return (a in in_right and b in {"id", "code", "key", "name"}) or (
        b in in_left and a in {"id", "code", "key", "name"}
    )


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _measure(
    connection: duckdb.DuckDBPyConnection, left: tuple[str, str], right: tuple[str, str]
) -> tuple[float, int, bool, bool] | None:
    """(share of the smaller side that matches, its distinct values, left and right unique)."""

    def values(side: tuple[str, str]) -> str:
        column = _quote(side[1])
        return (
            f"SELECT CAST({column} AS VARCHAR) AS v, COUNT(*) AS n "
            f"FROM read_parquet(?) WHERE {column} IS NOT NULL GROUP BY v"
        )

    row = connection.execute(
        f"WITH a AS ({values(left)}), b AS ({values(right)}) SELECT "
        "(SELECT COUNT(*) FROM a), (SELECT COUNT(*) FROM b), "
        "(SELECT COUNT(*) FROM a JOIN b USING (v)), "
        "(SELECT MAX(n) FROM a), (SELECT MAX(n) FROM b)",
        [left[0], right[0]],
    ).fetchone()
    if row is None or not row[0] or not row[1]:
        return None
    smaller = min(row[0], row[1])
    return row[2] / smaller, smaller, row[3] == 1, row[4] == 1


def _base(dtype: str) -> str:
    base = dtype.upper().split("(")[0]
    return "INTEGER" if base.endswith("INT") or base == "INTEGER" else base


def find_links(
    main: tuple[str, Path, Mapping[str, str]], others: Mapping[str, OtherTable]
) -> list[Link]:
    """Columns that join the tables, best first. The values are checked, not only the names."""
    tables = [main, *((name, table.path, table.columns) for name, table in others.items())]
    links: list[Link] = []
    with duckdb.connect(config={"memory_limit": MEMORY_LIMIT, "threads": THREADS}) as connection:
        for index, (left, left_path, left_columns) in enumerate(tables):
            for right, right_path, right_columns in tables[index + 1 :]:
                pairs = [
                    (a, b, _same_key(a, left, b, right))
                    for a in left_columns
                    for b in right_columns
                ]
                named = [pair for pair in pairs if pair[2]]
                # Without a shared name, text values can still show that two columns belong together.
                # Numbers cannot: 1, 2, 3 in one file mean nothing in the other.
                text = [
                    pair
                    for pair in pairs
                    if left_columns[pair[0]] == "VARCHAR" and right_columns[pair[1]] == "VARCHAR"
                ]
                found = []
                for a, b, same_name in (named or text)[:MAX_PAIRS]:
                    measured = _measure(connection, (str(left_path), a), (str(right_path), b))
                    if measured is None:
                        continue
                    overlap, distinct, left_unique, right_unique = measured
                    if overlap < (MIN_OVERLAP if same_name else MIN_OVERLAP_OTHER_NAME):
                        continue
                    if not same_name and distinct < MIN_DISTINCT_OTHER_NAME:
                        continue
                    same_type = _base(left_columns[a]) == _base(right_columns[b])
                    found.append(
                        Link(left, a, right, b, overlap, left_unique, right_unique, same_type)
                    )
                found.sort(key=lambda x: (not (x.left_unique or x.right_unique), -x.overlap))
                links += found[:MAX_LINKS]
    return links


def join_text(title: str, others: Mapping[str, OtherTable], links: Sequence[Link]) -> str:
    """What the model needs to know on top of the schema of each table."""
    names = [f'- dataset is the file "{title}"']
    names += [f'- {name} is the file "{table.title}"' for name, table in others.items()]
    lines = ["Tables:", *(" ".join(line.split())[:120] for line in names)]
    if links:
        lines += ["Joins:", *(link.describe() for link in links)]
    else:
        lines.append("Joins: no shared values were found.")
    return "\n".join(lines)


def merge_profiles(
    profile: Mapping[str, Any] | None, others: Sequence[Mapping[str, Any] | None]
) -> dict[str, Any]:
    """One profile with the columns whose name occurs once, so that no text mixes two up."""
    profiles = [item for item in (profile, *others) if item]
    seen = [column["name"].lower() for item in profiles for column in item.get("columns", [])]
    return {
        "row_count": (profile or {}).get("row_count"),
        "columns": [
            column
            for item in profiles
            for column in item.get("columns", [])
            if seen.count(column["name"].lower()) == 1
        ],
    }
