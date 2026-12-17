import csv
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from io import StringIO
from pathlib import Path

from charset_normalizer import from_bytes

SAMPLE_SIZE = 64 * 1024
ENCODING_FALLBACKS = (
    "utf-8-sig",
    "utf-8",
    "cp1252",
    "cp1250",
    "cp1251",
    "cp1256",
    "iso-8859-15",
    "latin-1",
    "utf-16",
    "utf-16-le",
    "utf-16-be",
)
DELIMITERS = (",", "\t", ";", "|")
BOMS = (
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe", "utf-16"),
    (b"\xfe\xff", "utf-16"),
)


class CsvLoadError(ValueError):
    """Raised when a CSV file cannot be consistently decoded or parsed."""


@dataclass(frozen=True)
class CsvTable:
    path: Path
    encoding: str
    delimiter: str
    has_header: bool
    columns: tuple[str, ...]

    def iter_rows(self) -> Iterator[dict[str, str]]:
        try:
            with self.path.open("r", encoding=self.encoding, newline="") as source:
                reader = csv.reader(source, delimiter=self.delimiter, strict=True)
                if self.has_header:
                    next(reader, None)
                for row in reader:
                    if len(row) > len(self.columns):
                        raise CsvLoadError(
                            f"CSV row {reader.line_num} has more fields than the detected columns"
                        )
                    row.extend([""] * (len(self.columns) - len(row)))
                    yield dict(zip(self.columns, row, strict=True))
        except (csv.Error, UnicodeError) as error:
            raise CsvLoadError("CSV content could not be decoded or parsed") from error


def detect_encoding(sample: bytes) -> str:
    if not sample:
        raise CsvLoadError("CSV file is empty")
    for marker, encoding in BOMS:
        if sample.startswith(marker):
            return encoding
    even_nulls = sample[0::2].count(0)
    odd_nulls = sample[1::2].count(0)
    sample_pairs = max(1, len(sample) // 2)
    if odd_nulls / sample_pairs > 0.2 and even_nulls / sample_pairs < 0.05:
        return "utf-16-le"
    if even_nulls / sample_pairs > 0.2 and odd_nulls / sample_pairs < 0.05:
        return "utf-16-be"
    try:
        sample.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass

    for encoding, script, minimum_count in (
        ("cp1251", "CYRILLIC", 3),
        ("cp1256", "ARABIC", 6),
    ):
        try:
            decoded = sample.decode(encoding)
        except UnicodeDecodeError:
            continue
        alpha_count = sum(char.isalpha() for char in decoded)
        script_chars = [char for char in decoded if script in unicodedata.name(char, "")]
        script_count = len(script_chars)
        script_ratio = script_count / max(1, alpha_count)
        uppercase_ratio = sum(char.isupper() for char in script_chars) / max(1, script_count)
        if (
            script_count >= minimum_count
            and script_ratio >= 0.3
            and (script != "CYRILLIC" or uppercase_ratio <= 0.3)
        ):
            return encoding

    try:
        sample.decode("cp1252")
        return "cp1252"
    except UnicodeDecodeError:
        pass

    match = from_bytes(sample).best()
    if match is not None and match.encoding:
        try:
            sample.decode(match.encoding)
            return match.encoding
        except (LookupError, UnicodeDecodeError):
            pass

    for encoding in ENCODING_FALLBACKS:
        try:
            sample.decode(encoding)
            return encoding
        except (LookupError, UnicodeDecodeError):
            continue
    raise CsvLoadError("CSV character encoding could not be detected")


def detect_delimiter(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters="".join(DELIMITERS)).delimiter
    except csv.Error:
        scores: list[tuple[int, int, str]] = []
        for delimiter in DELIMITERS:
            try:
                rows = list(csv.reader(StringIO(sample), delimiter=delimiter, strict=True))[:20]
            except csv.Error:
                rows = []
            widths = [len(row) for row in rows if row]
            if not widths:
                scores.append((0, 0, delimiter))
                continue
            consistent = sum(width == widths[0] for width in widths)
            scores.append((consistent, widths[0], delimiter))
        best = max(scores, key=lambda item: (item[0], item[1], -DELIMITERS.index(item[2])))
        return best[2] if best[1] > 1 else ","


def normalize_columns(values: list[str]) -> tuple[str, ...]:
    columns: list[str] = []
    seen: dict[str, int] = {}
    for index, value in enumerate(values, start=1):
        name = value.strip() or f"column_{index}"
        count = seen.get(name, 0) + 1
        seen[name] = count
        columns.append(name if count == 1 else f"{name}_{count}")
    return tuple(columns)


def _looks_numeric(value: str) -> bool:
    try:
        float(value.strip().replace(",", ""))
        return True
    except ValueError:
        return False


def _detect_header(sample: str, rows: list[list[str]]) -> bool:
    try:
        if csv.Sniffer().has_header(sample):
            return True
    except csv.Error:
        pass

    if len(rows) < 2:
        return False
    first_row = rows[0]
    nonempty_first_row = [value.strip() for value in first_row if value.strip()]
    if len(nonempty_first_row) != len(set(nonempty_first_row)):
        return True
    first_ascii_letters = sum(
        char.isascii() and char.isalpha() for cell in first_row for char in cell
    )
    later_non_ascii_letters = sum(
        char.isalpha() and not char.isascii() for row in rows[1:] for cell in row for char in cell
    )
    if first_ascii_letters and later_non_ascii_letters:
        return True
    if all(cell.strip() and not _looks_numeric(cell) for cell in first_row):
        # A first row made only of text cells is a header: without numeric data cells to
        # compare against, the vote below cannot separate a header from data rows, and CSV
        # files are conventionally headed.
        return True
    votes = 0
    for index, first_value in enumerate(first_row):
        later_values = [row[index] for row in rows[1:] if len(row) > index and row[index].strip()]
        if (
            first_value.strip()
            and not _looks_numeric(first_value)
            and later_values
            and sum(_looks_numeric(value) for value in later_values) >= (len(later_values) + 1) // 2
        ):
            votes += 1
    return votes >= max(1, (len(first_row) + 1) // 2)


def load_csv(path: str | Path) -> CsvTable:
    csv_path = Path(path)
    try:
        with csv_path.open("rb") as source:
            raw_sample = source.read(SAMPLE_SIZE)
    except OSError as error:
        raise CsvLoadError("CSV file could not be read") from error

    encoding = detect_encoding(raw_sample)
    try:
        text_sample = raw_sample.decode(encoding)
    except UnicodeDecodeError as error:
        raise CsvLoadError("CSV sample could not be decoded") from error
    if not text_sample.strip():
        raise CsvLoadError("CSV file is empty")

    delimiter = detect_delimiter(text_sample)
    try:
        sample_rows = list(csv.reader(StringIO(text_sample), delimiter=delimiter, strict=True))
    except csv.Error as error:
        raise CsvLoadError("CSV header or sample rows could not be parsed") from error
    sample_rows = [row for row in sample_rows if row]
    if not sample_rows:
        raise CsvLoadError("CSV file contains no rows")

    has_header = _detect_header(text_sample, sample_rows)
    first_row = sample_rows[0]
    columns = (
        normalize_columns(first_row)
        if has_header
        else tuple(f"column_{index}" for index in range(1, max(map(len, sample_rows)) + 1))
    )
    return CsvTable(
        path=csv_path,
        encoding=encoding,
        delimiter=delimiter,
        has_header=has_header,
        columns=columns,
    )
