"""Hide names, emails, phone numbers and other chosen columns from the model.

Real values are swapped for placeholders such as PERSON_1 before anything is sent, and swapped back
in the SQL, code and answers that come back. The mapping lives only for one question, on the server.

What is masked: every value of the columns the user chose, in samples and in results; emails and
phone numbers anywhere; and values of those columns that a question names in full, or by a
capitalised part. A name inside free text of another column is not recognised.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

import duckdb
import sqlglot
from sqlglot import exp

from app.data.query_runner import QueryResult
from app.data.schema_summary import STOP_WORDS
from app.data.visualization import column_kind

Kind = Literal["PERSON", "EMAIL", "PHONE", "VALUE"]

MAX_MATCHES = 200
LARGE_NUMBER = 1_000_000
_PLACEHOLDER = re.compile(r"(?<![A-Za-z0-9])(PERSON|EMAIL|PHONE|VALUE)_(\d+)(?!\d)", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(
    r"(?<![\w.+-])(?:"
    r"\+\d[\d ().-]{6,17}\d"
    r"|\(\d{2,5}\)[ .-]?\d{3,4}[ .-]?\d{3,4}"
    r"|\d{3}[ .-]\d{3}[ .-]\d{4}"
    r"|\d{5}[ -]\d{5}"
    r"|0\d{2,4}[ -]\d{3,4}[ -]\d{3,4}"
    r")(?![\w-]|\.\d)"
)
_LITERAL = re.compile(r"'((?:[^']|'')*)'")
_QUOTED = re.compile(r"'([^'\n]+)'|\"([^\"\n]+)\"")
_WORD = re.compile(r"[^\W\d_][\w'’-]*")
_REQUEST_WORDS = frozenset(
    [
        "average",
        "compare",
        "count",
        "find",
        "give",
        "list",
        "plot",
        "rank",
        "sum",
        "tell",
        "top",
        "total",
        "will",
    ]
)

_PERSON_WHOLE = frozenset(
    [
        "name",
        "names",
        "firstname",
        "lastname",
        "fullname",
        "surname",
        "forename",
        "nickname",
        "username",
        "middlename",
    ]
)
_PEOPLE = frozenset(
    [
        "author",
        "buyer",
        "client",
        "contact",
        "customer",
        "display",
        "doctor",
        "driver",
        "employee",
        "family",
        "first",
        "full",
        "given",
        "guest",
        "last",
        "maiden",
        "manager",
        "member",
        "middle",
        "nick",
        "owner",
        "passenger",
        "patient",
        "person",
        "player",
        "rep",
        "seller",
        "staff",
        "student",
        "teacher",
        "user",
    ]
)
_PHONE_WORDS = frozenset(
    ["phone", "telephone", "mobile", "cell", "cellphone", "fax", "whatsapp", "tel"]
)


def _tokens(name: str) -> list[str]:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return re.findall(r"[a-z]+", spaced.lower())


def suggest_kind(name: str, samples: Iterable[object] = ()) -> Kind | None:
    """What personal data a column probably holds, from its name and a few of its values."""
    tokens = set(_tokens(name))
    texts = [str(value) for value in samples if value is not None]
    if tokens & {"email", "mail"} or _mostly(_EMAIL, texts):
        return "EMAIL"
    if tokens & _PHONE_WORDS or {"contact", "number"} <= tokens or _mostly(_PHONE, texts):
        return "PHONE"
    if tokens & (_PERSON_WHOLE - {"name", "names"}):
        return "PERSON"
    if tokens & {"name", "names"} and (len(tokens) == 1 or tokens & _PEOPLE):
        return "PERSON"
    return None


def _mostly(pattern: re.Pattern[str], texts: Sequence[str]) -> bool:
    return bool(texts) and sum(bool(pattern.search(t)) for t in texts) * 2 > len(texts)


def suggest_columns(profile: dict[str, Any] | None) -> dict[str, Kind]:
    found = {}
    for column in (profile or {}).get("columns", []):
        kind = suggest_kind(column["name"], column.get("sample_values") or [])
        if kind:
            found[column["name"]] = kind
    return found


def _identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class Masker:
    def __init__(
        self,
        masked: Iterable[str],
        columns: Mapping[str, str],
        profile: dict[str, Any] | None = None,
    ) -> None:
        suggested = suggest_columns(profile)
        names = {name.lower(): name for name in columns}
        self.kinds: dict[str, Kind] = {
            name.lower(): suggested.get(name) or suggest_kind(name) or "VALUE"
            for name in masked
            if name.lower() in names
        }
        self._names = names
        self._numeric = {
            name for name in self.kinds if column_kind(name, columns[names[name]]) == "number"
        }
        self._placeholders: dict[str, str] = {}  # Text as it appears -> placeholder.
        self._values: dict[str, str] = {}  # Placeholder -> the value to put back.
        self._counts: dict[str, int] = {}
        self._pattern: re.Pattern[str] | None = None

    # Hiding

    def value(self, original: object, kind: Kind, *, stands_for: str | None = None) -> str:
        """The placeholder of a value. `stands_for` is how the data spells it, if different."""
        text, real = str(original), stands_for or str(original)
        if text in self._placeholders:
            return self._placeholders[text]
        placeholder = self._placeholders.get(real)
        if placeholder is None:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            placeholder = f"{kind}_{self._counts[kind]}"
            self._values[placeholder] = real
        self._placeholders[text] = self._placeholders[real] = placeholder
        self._pattern = None
        return placeholder

    def text(self, text: str) -> str:
        """Hide every value seen so far, and all emails and phone numbers."""
        if self._pattern is None:
            known = [value for value in self._placeholders if self._findable(value)]
            known.sort(key=len, reverse=True)
            joined = "|".join(re.escape(value) for value in known) or r"(?!)"
            self._pattern = re.compile(rf"(?<!\w)(?:{joined})(?!\w)")
        text = self._pattern.sub(lambda match: self._placeholders[match.group()], text)
        text = _EMAIL.sub(lambda match: self.value(match.group(), "EMAIL"), text)
        return _PHONE.sub(lambda match: self.value(match.group(), "PHONE"), text)

    def _findable(self, value: str) -> bool:
        """Short numbers and column names appear everywhere, so they are only hidden in cells."""
        if len(value) < 2 or value.lower() in self._names:
            return False
        return any(c.isalpha() for c in value) or len(re.sub(r"\D", "", value)) >= 7

    def _cell(self, value: Any, kind: Kind | None) -> Any:
        if isinstance(value, list):
            return [self._cell(item, kind) for item in value]
        if isinstance(value, dict):
            return {key: self._cell(item, kind) for key, item in value.items()}
        if value is None or isinstance(value, bool):
            return value
        if kind:
            return self.value(value, kind)
        return self.text(value) if isinstance(value, str) else value

    def profile(self, profile: dict[str, Any]) -> dict[str, Any]:
        """A profile whose samples, common values and ranges show nothing personal."""
        columns = []
        for column in profile["columns"]:
            kind = self.kinds.get(column["name"].lower())
            column = dict(column)
            column["sample_values"] = self._cell(column.get("sample_values") or [], kind)
            column["top_values"] = [
                {**top, "value": self._cell(top["value"], kind)}
                for top in column.get("top_values") or []
            ]
            for bound in ("min", "max"):
                column[bound] = None if kind else self._cell(column.get(bound), None)
            if kind:
                column.update(dict.fromkeys(("mean", "std", "q25", "median", "q75")))
            columns.append(column)
        masked = {**profile, "columns": columns}
        if profile.get("checks"):
            checks = dict(profile["checks"])
            for key in ("constant_columns", "outlier_columns", "mixed_type_columns"):
                kept = [c for c in checks.get(key) or [] if c["name"].lower() not in self.kinds]
                checks[key] = [
                    {
                        **item,
                        **{
                            k: self._cell(item[k], None) for k in ("value", "examples") if k in item
                        },
                    }
                    for item in kept
                ]
            masked["checks"] = checks
        return masked

    def _read_by(self, sql: str) -> set[str]:
        """The masked columns a query reads. Unsure means all of them."""
        try:
            tree = sqlglot.parse_one(sql, read="duckdb")
        except sqlglot.errors.SqlglotError:
            return set(self.kinds)
        if any(not isinstance(star.parent, exp.Count) for star in tree.find_all(exp.Star)):
            return set(self.kinds)
        return {column.name.lower() for column in tree.find_all(exp.Column)} & set(self.kinds)

    def result(self, result: QueryResult, sql: str, shown: int) -> QueryResult:
        """The first `shown` rows with personal values hidden. The other rows are emptied.

        An alias, a join of columns or a MAX can carry a value into any column. So when the query
        reads a masked column, all of its text is hidden, not only the column of that name. Large
        numbers are hidden only if a masked column holds numbers, such as phone numbers.
        """
        read = self._read_by(sql) if self.kinds else set()
        numbers = bool(read & self._numeric)

        def kind_of(name: str, value: Any) -> Kind | None:
            named = self.kinds.get(name.lower())
            if not read or named:
                return named
            large = numbers and isinstance(value, int | float) and abs(value) >= LARGE_NUMBER
            return "VALUE" if large or isinstance(value, str | list | dict) else None

        rows = [
            [
                self._cell(value, kind_of(column.name, value))
                for column, value in zip(result.columns, row, strict=True)
            ]
            for row in result.rows[:shown]
        ]
        empty = [None] * len(result.columns)
        rows += [empty] * (len(result.rows) - len(rows))
        return QueryResult(columns=result.columns, rows=rows)

    def error(self, message: str, sql: str) -> str:
        """Databases quote the value that failed, as in: Could not convert string 'Ana' to DATE."""

        def hide(match: re.Match[str]) -> str:
            quoted = match.group(1) or match.group(2)
            if quoted.lower() in self._names or _PLACEHOLDER.search(quoted) or quoted in sql:
                return match.group()
            quote = match.group()[0]
            return quote + self.value(quoted, "VALUE") + quote

        return self.text(_QUOTED.sub(hide, message) if self.kinds else message)

    def learn(self, path: Path, questions: Iterable[str], queries: Iterable[str] = ()) -> None:
        """Find values of the masked columns that the user typed, so they are hidden too."""
        texts = list(questions)
        for sql in queries:
            texts += [found.replace("''", "'") for found in _LITERAL.findall(sql)]
        texts = [text for text in texts if text.strip()]
        if not self.kinds or not texts:
            return
        everything = "\n".join(texts).lower()
        words = {word.lower() for text in texts for word in self._name_words(text)}
        connection = duckdb.connect(database=":memory:")
        try:
            file = str(path.resolve())
            for lowered, kind in self.kinds.items():
                column = f"CAST({_identifier(self._names[lowered])} AS VARCHAR)"
                whole = connection.execute(
                    f"SELECT DISTINCT {column} FROM read_parquet(?) WHERE length(trim({column})) > 1 "
                    f"AND contains(?, lower(trim({column}))) ORDER BY 1 LIMIT {MAX_MATCHES}",
                    [file, everything],
                ).fetchall()
                for (value,) in whole:
                    self._learn_value(value.strip(), kind, texts, stands_for=value)
                if words and kind in {"PERSON", "VALUE"}:
                    parts = connection.execute(
                        "SELECT DISTINCT part FROM (SELECT unnest(string_split_regex("
                        f"lower({column}), '[\\s,.;()]+')) AS part FROM read_parquet(?)) "
                        "WHERE list_contains(?, part) ORDER BY 1",
                        [file, sorted(words)],
                    ).fetchall()
                    for (part,) in parts:
                        self._learn_value(part, kind, texts)
        finally:
            connection.close()

    def _learn_value(
        self, value: str, kind: Kind, texts: Sequence[str], stands_for: str | None = None
    ) -> None:
        pattern = re.compile(rf"(?<!\w){re.escape(value)}(?!\w)", re.IGNORECASE)
        for text in texts:
            for match in pattern.finditer(text):
                if stands_for or match.group()[0].isupper():
                    self.value(match.group(), kind, stands_for=stands_for)

    @staticmethod
    def _name_words(text: str) -> list[str]:
        words = _WORD.findall(text)
        return [
            re.sub(r"['’]s$", "", word)
            for index, word in enumerate(words)
            if word[0].isupper()
            and len(word) > 1
            and not (index == 0 and word.lower() in STOP_WORDS | _REQUEST_WORDS)
        ]

    # Putting back

    def _restore(self, text: str, quote: dict[str, str | int | None]) -> str:
        def original(match: re.Match[str]) -> str:
            value = self._values.get(match.group().upper())
            if value is None:
                return match.group()
            return value.translate(str.maketrans(quote))

        return _PLACEHOLDER.sub(original, text)

    def restore(self, text: str) -> str:
        return self._restore(text, {})

    def restore_sql(self, sql: str) -> str:
        """Placeholders sit inside string literals, where a quote is written twice."""
        return self._restore(sql, {"'": "''"})

    def restore_code(self, code: str) -> str:
        return self._restore(code, {"\\": "\\\\", "'": "\\'", '"': '\\"', "\n": "\\n"})

    @property
    def used(self) -> bool:
        return bool(self._values)
