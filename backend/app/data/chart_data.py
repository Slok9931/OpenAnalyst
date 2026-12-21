"""Histogram and correlation data for the profile charts, computed by DuckDB."""

import math
from pathlib import Path

import duckdb

from app.data.profiler import _quote_identifier, _sql_literal, _type_family
from app.schemas.dataset_charts import Correlation, Histogram, HistogramBin

BIN_COUNT = 20
MAX_COLUMNS = 20
_NUMERIC_FAMILIES = {"integer", "float", "decimal"}


def _finite(column: str) -> str:
    value = f"CAST({_quote_identifier(column)} AS DOUBLE)"
    return f"CASE WHEN isfinite({value}) THEN {value} END"


def _histogram(
    connection: duckdb.DuckDBPyConnection, name: str, low: float, high: float
) -> Histogram:
    bins = BIN_COUNT if high > low else 1
    width = (high - low) / bins
    index = f"LEAST(FLOOR((x - ?) / ?), {bins - 1})" if width else "0"
    rows = connection.execute(
        f"SELECT CAST({index} AS INTEGER), COUNT(*) "
        f"FROM (SELECT {_finite(name)} AS x FROM data) WHERE x IS NOT NULL GROUP BY 1",
        [low, width] if width else [],
    ).fetchall()
    counts = {int(i): int(count) for i, count in rows}
    return Histogram(
        name=name,
        bins=[
            HistogramBin(start=low + i * width, end=low + (i + 1) * width, count=counts.get(i, 0))
            for i in range(bins)
        ],
    )


def _correlation(connection: duckdb.DuckDBPyConnection, names: list[str]) -> Correlation:
    size = len(names)
    matrix: list[list[float | None]] = [[None] * size for _ in range(size)]
    pairs = [(i, j) for i in range(size) for j in range(i + 1, size)]
    selects = ", ".join(f"corr({_finite(names[i])}, {_finite(names[j])})" for i, j in pairs)
    try:
        row = connection.execute(f"SELECT {selects} FROM data").fetchone()
    except duckdb.OutOfRangeException:
        # Values too large to correlate; show the matrix as unknown.
        row = None
    for i in range(size):
        matrix[i][i] = 1.0
    for (i, j), value in zip(pairs, row or [], strict=False):
        if value is not None and math.isfinite(value):
            matrix[i][j] = matrix[j][i] = round(value, 4)
    return Correlation(columns=names, matrix=matrix)


def build_chart_data(
    parquet_path: Path, skip: set[str]
) -> tuple[list[Histogram], Correlation | None, int]:
    """Return histograms, correlation and the number of numeric columns left out."""
    connection = duckdb.connect(database=":memory:")
    try:
        connection.execute(
            f"CREATE VIEW data AS SELECT * FROM read_parquet({_sql_literal(parquet_path)})"
        )
        numeric = [
            str(row[0])
            for row in connection.execute("DESCRIBE data").fetchall()
            if _type_family(str(row[1])) in _NUMERIC_FAMILIES and str(row[0]) not in skip
        ]
        histograms: list[Histogram] = []
        varying: list[str] = []
        for name in numeric[:MAX_COLUMNS]:
            low, high = connection.execute(
                f"SELECT MIN(x), MAX(x) FROM (SELECT {_finite(name)} AS x FROM data)"
            ).fetchone() or (None, None)
            if low is None or high is None or not math.isfinite(high - low):
                continue
            histograms.append(_histogram(connection, name, low, high))
            if high > low:
                varying.append(name)
        correlation = _correlation(connection, varying) if len(varying) > 1 else None
        return histograms, correlation, max(0, len(numeric) - MAX_COLUMNS)
    finally:
        connection.close()
