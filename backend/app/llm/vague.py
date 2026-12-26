"""Notice a question that names no way to judge, such as "Which region is best?", and ask first.

Models tend to pick a meaning in silence, small ones nearly always. This check is code, so it
works the same with every model and costs nothing. It only looks for judging words ("best",
"fair", "should we"). A question it does not recognise still goes to the router, which can ask too.

It must stay quiet when the question does say how to judge: "best region by revenue" is clear.
"""

import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from app.data.schema_summary import question_terms

MAX_COLUMNS = 2
MIN_SHORT_FORM = 3
MIN_ROWS_TO_SPOT_REFERENCES = 50

# Words that rank or praise. A named measure settles them: "best region by quantity".
_RANKING = (
    r"best|worst|better|worse|top|bottom|strong(?:est|er)?|weak(?:est|er)?|good|bad|great|poor"
    r"|successful|popular|important|valuable|efficient|effective|interesting|promising|healthy"
    r"|(?:under|out|over)?perform(?:s|ed|ing|ers?|ance)?|improv(?:e|es|ed|ing)"
    r"|(?:are|is|am|was|were) (?:\w+ ){1,4}?(?:doing|going)|(?:doing|going) (?:well|badly|ok(?:ay)?)"
)
# Words that need a limit or a goal. Naming a column does not settle them: "Is the salary fair?"
_VERDICT = (
    r"fair(?:ly)?|enough|reasonable|acceptable|on track|worth it"
    r"|too (?:many|much|few|little|high|low|long|short|slow|fast|big|small|expensive|cheap)"
    r"|(?:should|shall|must) (?:we|i|they|you)|(?:we|i|they) should|needs? (?:\w+ )?attention"
)
_JUDGING = re.compile(rf"\b(?:{_RANKING})\b", re.IGNORECASE)
_DECIDING = re.compile(rf"\b(?:{_VERDICT})\b", re.IGNORECASE)
# "Most orders" can be counted. "Most valuable" cannot.
_MEASURE = re.compile(
    r"\b(?:how many|how much|how often|number of|count|totals?|sum|average|mean|median|highest"
    r"|lowest|fewest|largest|biggest|smallest|longest|shortest|fastest|slowest|oldest|newest"
    r"|latest|earliest|percent(?:age)?|share|ratio|revenue|sales|turnover|profit|costs?|spend(?:ing)?"
    rf"|(?:most|least)(?! (?:{_RANKING})\b))\b",
    re.IGNORECASE,
)
# A limit such as "below 20", "at least 3" or "= 0".
_LIMIT = re.compile(
    r"(?:\b(?:below|under|above|over|than|least|most|within|exceeds?|equals?|is|to)|[<>=])\s*"
    r"[$€£₹]?\d",
    re.IGNORECASE,
)
_COMPARED = re.compile(r"\b(?:than|below|above|exceeds?)\b", re.IGNORECASE)
_LOW = re.compile(r"\b(?:worst|worse|bottom|weak\w*|poor|bad|underperform\w*)\b", re.IGNORECASE)
# Values that make sense as an average and not as a sum.
_AVERAGED = re.compile(
    r"price|salary|wage|rate|rating|score|percent|pct|discount|age\b|hours|minutes|duration"
    r"|tenure|temperature|satisfaction|speed",
    re.IGNORECASE,
)
_YEAR = re.compile(r"(?:^|[ _])(?:year|yr)$", re.IGNORECASE)


class Clarification(BaseModel):
    question: str
    options: list[str]  # Answers to choose from, written so that they can be sent as they are.


def _measured(column: Mapping[str, Any]) -> bool:
    return column.get("semantic_type") in {"numeric", "currency"}


def _mentions(question: str, names: str) -> bool:
    """Whether a word of the question is one of the names, or short for it: "June" and "Jun"."""

    def same(word: str, name: str) -> bool:
        short, long = sorted((word, name), key=len)
        return word == name or (len(short) >= MIN_SHORT_FORM and long.startswith(short))

    words, wanted = question_terms(question), question_terms(names)
    return any(same(word, name) for word in words for name in wanted)


def _data_words(profile: Mapping[str, Any]) -> set[str]:
    """Words of the table itself. "Top" is no judgement in a column called top_speed."""
    words: set[str] = set()
    for column in profile.get("columns", []):
        words |= question_terms(column["name"])
        for item in column.get("top_values", []):
            if isinstance(item["value"], str):
                words |= question_terms(item["value"])
    return words


def _options(profile: Mapping[str, Any], metrics: Mapping[str, str], end: str) -> list[str]:
    """`end` is "Highest", "Lowest", or "Compare" when the question ranks nothing."""
    options = [f"{end} {name}" for name in list(metrics)[:MAX_COLUMNS]]
    columns = [
        c for c in profile.get("columns", []) if _measured(c) and not _YEAR.search(c["name"])
    ]
    # A column of numbers that never repeats is probably a reference and not a measure.
    rows = profile.get("row_count") or 0
    columns = [
        c
        for c in columns
        if not (
            c["dtype"].upper().endswith("INT")
            and rows >= MIN_ROWS_TO_SPOT_REFERENCES
            and c.get("distinct_count") == rows
        )
    ]
    for column in columns[: MAX_COLUMNS if not options else 1]:
        how = "average" if _AVERAGED.search(column["name"]) else "total"
        options.append(f"{end} {how} {column['name']}")
    rows_option = {"Highest": "Most rows", "Lowest": "Fewest rows"}.get(end, "Compare row counts")
    return [*options, rows_option]


def find_vague(
    question: str, profile: Mapping[str, Any], metrics: Mapping[str, str] | None = None
) -> Clarification | None:
    """What to ask, or None if the question seems to say what it wants."""
    metrics = metrics or {}
    in_data = _data_words(profile)

    def first(pattern: re.Pattern[str]) -> str | None:
        for found in pattern.finditer(question):
            if not question_terms(found.group()) or not question_terms(found.group()) <= in_data:
                return found.group()
        return None

    limited = _LIMIT.search(question) or _COMPARED.search(question)
    verdict = None if limited else first(_DECIDING)
    if verdict is None:
        judged = first(_JUDGING)
        if judged is None or limited or _MEASURE.search(question):
            return None
        measures = [c["name"] for c in profile.get("columns", []) if _measured(c)]
        if _mentions(question, " ".join([*measures, *metrics])):
            return None
    end = "Compare" if verdict else "Lowest" if _LOW.search(question) else "Highest"
    return Clarification(
        question=_wording(verdict, first(_JUDGING)), options=_options(profile, metrics, end)
    )


def _wording(verdict: str | None, judged: str | None) -> str:
    if verdict is None and judged and len(judged.split()) == 1:
        return f'What should "{judged.lower()}" mean here? Pick a measure, or describe your own.'
    return "How should I judge that? Pick a measure, or give me a goal or limit to compare with."
