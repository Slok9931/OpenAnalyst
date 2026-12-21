from pydantic import BaseModel


class HistogramBin(BaseModel):
    start: float
    end: float
    count: int


class Histogram(BaseModel):
    name: str
    bins: list[HistogramBin]


class Correlation(BaseModel):
    columns: list[str]
    matrix: list[list[float | None]]


class DatasetChartsResponse(BaseModel):
    histograms: list[Histogram]
    correlation: Correlation | None
    omitted_columns: int
