"""A stand-in for a model provider, so the demo account can answer without a key or a download.

It speaks the OpenAI chat format on localhost and picks SQL by simple rules. It is not a model:
use it to look around the app, never to judge answers. Run it with `python -m demo.model`.
"""

import json
import re
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from demo.content import QUESTIONS

PORT = 8020
MODELS = ("demo-analyst", "demo-quick")
_COLUMN = re.compile(r"^- (.+?) \((\w+)[^,]*, (\w+)\)", re.MULTILINE)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower().replace("_", " ")))


def write_sql(prompt: str, model: str) -> str:
    """The prepared query for a known question, or a simple one from the columns it names."""
    question = prompt.rsplit("Question: ", 1)[-1].strip()
    if question in QUESTIONS:
        sql = QUESTIONS[question].sql
        # The quick one forgets to filter, so that comparing the two shows a difference.
        return re.sub(r" WHERE status = '\w+'", "", sql) if model == MODELS[1] else sql

    columns = _COLUMN.findall(prompt)
    asked = _words(question)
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


def explain(prompt: str) -> str:
    """One or two sentences that only use values from the result."""
    result = json.loads(prompt.rsplit("rows shown):\n", 1)[-1])
    names, rows = result["columns"], result["rows"]
    if not rows:
        return "No rows match this question."
    label = names[-1].replace("_", " ")
    first, last = rows[0], rows[-1]
    if len(names) == 1:
        return (
            f"The {label} is {_number(first[0])}."
            if len(rows) == 1
            else f"Found {len(rows)} values."
        )
    if len(names) > 2:
        return "The table shows the matching rows, in the order you asked for."
    if re.fullmatch(r"\d{4}-\d\d-\d\d.*", str(first[0])):
        top = max(rows, key=lambda row: row[1] or 0)
        month = f"{date.fromisoformat(str(top[0])[:10]):%B %Y}"
        return f"The {label} peaked in {month} at {_number(top[1])}. The latest month is {_number(last[1])}."
    text = f"{first[0]} comes first with {label} of {_number(first[1])}"
    return (
        f"{text}, and {last[0]} is last with {_number(last[1])}." if len(rows) > 1 else f"{text}."
    )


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
