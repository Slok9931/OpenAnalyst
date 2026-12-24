"""Read dates that are stored as text, also when a column mixes several ways to write them.

"01/02/2024" can be January or February. A way of writing is only read if the column itself
settles it, by holding a value such as 26 in one of the two places.
"""

from dataclasses import dataclass

from app.data.timeseries import RunQuery, quote

MIN_READ_SHARE = 0.8
MAX_WAYS = 20


@dataclass
class DateWay:
    pattern: str  # Such as YYYY-NN-NN.
    count: int
    date_format: str | None  # None if the order of day and month is unclear.
    either: bool = False  # Every value could be read with the day or the month first.

    def describe(self) -> str:
        if self.date_format:
            return self.date_format.replace("%Y", "YYYY").replace("%m", "MM").replace("%d", "DD")
        return self.pattern or "other text"


@dataclass
class TextDates:
    expression: str
    ways: list[DateWay]
    unread: int
    sql: str  # Counts the rows per way of writing.

    @property
    def usable(self) -> bool:
        rows = sum(way.count for way in self.ways)
        return bool(rows) and self.unread <= rows * (1 - MIN_READ_SHARE)


def _format(pattern: str, first: int, second: int) -> str | None:
    separator = pattern.strip("YN")[:1]
    if pattern == f"YYYY{separator}NN{separator}NN":
        return f"%Y{separator}%m{separator}%d"
    if pattern == f"NN{separator}NN{separator}YYYY" and (first > 12) != (second > 12):
        order = ("%d", "%m") if first > 12 else ("%m", "%d")
        return separator.join((*order, "%Y"))
    return None


def _written_as(name: str) -> tuple[str, str]:
    """SQL for the date in a value, and for how it is written."""
    part = f"regexp_extract(trim({quote(name)}), '^[0-9]+[-/.][0-9]+[-/.][0-9]+')"
    pattern = f"regexp_replace(regexp_replace({part}, '[0-9]{{4}}', 'YYYY'), '[0-9]+', 'NN', 'g')"
    return part, pattern


def _source(name: str) -> str:
    return f"FROM dataset WHERE {quote(name)} IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1"


def find_date_ways(run: RunQuery, name: str) -> list[DateWay]:
    """The ways a text column writes dates, most common first."""
    part, pattern = _written_as(name)

    def piece(position: int) -> str:
        return f"MAX(TRY_CAST(split_part(regexp_replace({part}, '[/.]', '-', 'g'), '-', {position}) AS BIGINT))"

    rows = run(
        f"SELECT {pattern} AS pattern, COUNT(*) AS n, {piece(1)} AS a, {piece(2)} AS b "
        f"{_source(name)} LIMIT {MAX_WAYS}"
    ).rows
    return [
        DateWay(
            pattern,
            count,
            _format(pattern, first or 0, second or 0),
            pattern.startswith("NN") and max(first or 0, second or 0) <= 12,
        )
        for pattern, count, first, second in rows
    ]


def read_text_dates(run: RunQuery, name: str) -> TextDates | None:
    part, pattern = _written_as(name)
    ways = find_date_ways(run, name)
    formats = [way.date_format for way in ways if way.date_format]
    if not formats:
        return None
    parsed = ", ".join(f"TRY_STRPTIME({part}, '{shape}')" for shape in formats)
    expression = f"CAST(COALESCE({parsed}, NULL) AS DATE)"
    counted = run(f"SELECT COUNT({quote(name)}) - COUNT({expression}) AS unread FROM dataset")
    sql = f"SELECT {pattern} AS written_as, COUNT(*) AS number_of_rows {_source(name)}"
    return TextDates(expression, ways, int(counted.rows[0][0]), sql)
