"""A stand-in for a model provider, so the demo account can answer without a key or a download.

It speaks the OpenAI chat format on localhost and picks SQL by simple rules. It is not a model:
use it to look around the app, never to judge answers. Run it with `python -m demo.model`.
"""

import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from demo.content import QUESTIONS

PORT = 8020
MODELS = ("demo-analyst", "demo-quick")
_COLUMN = re.compile(r"^- (.+?) \((\w+)[^,]*, (\w+)\)", re.MULTILINE)


_TABLE = re.compile(r"^Table: (\w+) \(", re.MULTILINE)
_LINK = re.compile(r'^- dataset\."(.+?)" = (\w+)\."(.+?)" \(', re.MULTILINE)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower().replace("_", " ")))


def _join(prompt: str, asked: set[str]) -> str | None:
    """A total by a column of another table, if the question names one that can be joined."""
    parts = _TABLE.split(prompt)[1:]
    tables = {name: _COLUMN.findall(text) for name, text in zip(parts[::2], parts[1::2])}
    totals = [c[0] for c in tables.get("dataset", []) if c[2] in {"numeric", "currency"}]
    totals = [name for name in totals if _words(name) <= asked]
    for key, other, other_key in _LINK.findall(prompt):
        for name, _, kind in tables.get(other, []):
            if kind == "category" and _words(name) <= asked:
                value = (
                    f'ROUND(SUM(a."{totals[0]}"), 2) AS total' if totals else 'COUNT(*) AS "rows"'
                )
                return (
                    f'SELECT b."{name}", {value} FROM dataset AS a JOIN {other} AS b '
                    f'ON a."{key}" = b."{other_key}" GROUP BY b."{name}" ORDER BY 2 DESC LIMIT 20'
                )
    return None


def write_sql(prompt: str, model: str) -> str:
    """The prepared query for a known question, or a simple one from the columns it names."""
    question = prompt.rsplit("Question: ", 1)[-1].strip()
    if question in QUESTIONS:
        sql = QUESTIONS[question].sql
        # The quick one forgets to filter, so that comparing the two shows a difference.
        return re.sub(r" WHERE status = '\w+'", "", sql) if model == MODELS[1] else sql

    asked = _words(question)
    if joined := _join(prompt, asked):
        return joined
    columns = _COLUMN.findall(prompt.split("\n\nTable: ")[0])
    named = [column for column in columns if _words(column[0]) <= asked]

    def pick(*kinds: str, fallback: bool = True) -> str | None:
        pool = [c for c in named if c[2] in kinds] or (
            [c for c in columns if c[2] in kinds] if fallback else []
        )
        return f'"{pool[0][0]}"' if pool else None

    number = pick("numeric", "currency", fallback=False)
    value = f"ROUND(SUM({number}), 2) AS total" if number else 'COUNT(*) AS "rows"'
    if "average" in asked and number:
        value = f"ROUND(AVG({number}), 2) AS average"
    name = value.rsplit(" ", 1)[-1]
    day = pick("datetime")
    if day and asked & {"month", "trend", "time", "monthly"}:
        return (
            f"SELECT DATE_TRUNC('month', {day}) AS month, {value} "
            "FROM dataset GROUP BY month ORDER BY month"
        )
    if missing := (asked & {"missing", "empty"} and named):
        checks = " OR ".join(f'"{column[0]}" IS NULL' for column in missing)
        return f"SELECT * FROM dataset WHERE {checks} LIMIT 50"
    group = pick("category", "boolean")
    if group is None:
        return f"SELECT {value} FROM dataset"
    return f"SELECT {group}, {value} FROM dataset GROUP BY {group} ORDER BY {name} DESC LIMIT 20"


def _number(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{value:,}" if isinstance(value, int | float) else str(value)


def _facts(prompt: str) -> dict[str, str]:
    """The figures the app worked out, such as {"Highest total": "48,514 (North)"}."""
    block = re.search(r"^Facts about .*:\n((?:- .*\n)+)", prompt, re.MULTILINE)
    lines = block.group(1).splitlines() if block else []
    return dict(line.removeprefix("- ").split(": ", 1) for line in lines if ": " in line)


def _split(fact: str) -> tuple[str, str]:
    """ "48,514 (North)" as the value and its label."""
    value, _, label = fact.partition(" (")
    return value, label.removesuffix(")")


def _next(prompt: str) -> str:
    """Prepared questions about the same columns, which the app offers as follow-ups."""
    asked = prompt.split("Question: ", 1)[-1].split("\n", 1)[0].strip()
    if asked not in QUESTIONS:
        return ""
    dataset = QUESTIONS[asked].dataset
    others = [q.text for q in QUESTIONS.values() if q.dataset == dataset and q.text != asked]
    others = [text for text in others if not re.search(r"\d", text)][:3]
    return "\n\nNext:\n" + "\n".join(f"- {text}" for text in others) if others else ""


def explain(prompt: str) -> str:
    """The answer, and points taken from the facts. Every number comes from the prompt."""
    result = json.loads(prompt.rsplit("rows shown):\n", 1)[-1])
    names, rows = result["columns"], result["rows"]
    label = names[-1].replace("_", " ")
    if len(names) == 1:
        text = (
            f"The {label} is **{_number(rows[0][0])}**."
            if len(rows) == 1
            else f"Found **{len(rows)}** values."
        )
        return text + _next(prompt)

    facts = _facts(prompt)
    measures = [key[8:] for key in facts if key.startswith("Highest ")]
    measure = measures[-1] if measures else None
    if measure is None:
        return f"**{len(rows)}** rows match. They are in the table below." + _next(prompt)
    ends = ["highest", "lowest"]
    if _words(prompt.split("\n", 1)[0]) & {"lowest", "least", "fewest", "cheapest", "worst"}:
        ends.reverse()
    (value, where), (other, elsewhere) = (
        _split(facts[f"{end.capitalize()} {measure}"]) for end in ends
    )
    text = f"The {ends[0]} {measure} is **{value}** ({where})."
    points = [f"The {ends[1]} is {other} ({elsewhere})."]
    share = facts.get(f"Share of the highest {measure} in the total")
    if share and ends[0] == "highest":
        points.append(f"{where} makes up {share} of the total.")
    changes = [key for key in facts if key.startswith(f"{measure} from ")]
    points += [f"{key[0].upper()}{key[1:]}: {facts[key]}." for key in changes]
    return text + "\n\n" + "\n".join(f"- {point}" for point in points[:3]) + _next(prompt)


def reply(messages: list[dict[str, Any]], model: str) -> str:
    system, prompt = str(messages[0]["content"]), str(messages[-1]["content"])
    if system.startswith("Choose how"):
        return "SQL"
    if "rows shown):" in prompt:
        return explain(prompt)
    if "<schema>" in prompt:
        return f"```sql\n{write_sql(prompt, model)}\n```"
    return "ok"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send(self, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._send({"object": "list", "data": [{"id": m, "object": "model"} for m in MODELS]})

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        text = reply(body["messages"], body["model"])
        time.sleep(self.server.delay)  # type: ignore[attr-defined]
        sent = sum(len(str(message["content"])) for message in body["messages"]) // 4
        got = len(text) // 4 + 1
        choice = {
            "index": 0,
            "finish_reason": "stop",
            "message": {"role": "assistant", "content": text},
        }
        self._send(
            {
                "id": "demo",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": body["model"],
                "choices": [choice],
                "usage": {
                    "prompt_tokens": sent,
                    "completion_tokens": got,
                    "total_tokens": sent + got,
                },
            }
        )


def make_server(port: int = PORT, delay: float = 0.6) -> ThreadingHTTPServer:
    """`delay` makes the app's progress steps visible."""
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.delay = delay  # type: ignore[attr-defined]
    return server


if __name__ == "__main__":
    print(f"Demo model on http://127.0.0.1:{PORT}/v1 (made-up answers, for looking around only)")
    make_server().serve_forever()
