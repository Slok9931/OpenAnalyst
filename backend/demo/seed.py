"""Fill a demo account, so that every page has something on it: `python -m demo.seed`.

Everything goes through the app's own API, with the stand-in from `demo.model` as the model. Only
the account demo@example.com is touched. Running it again replaces that account's content.
The password is public, so this refuses to run on anything but a local SQLite database.
"""

import random
import sys
import tempfile
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.main import create_app
from app.models import Conversation, Dashboard, Dataset, LLMCall, User
from demo.content import (
    CONVERSATIONS,
    DASHBOARDS,
    DATASETS,
    DESCRIPTIONS,
    METRICS,
    QUESTIONS,
    write_datasets,
)
from demo.model import MODELS, make_server

EMAIL, PASSWORD = "demo@example.com", "demo-password"
# Made-up calls for the usage page: provider, model, share of calls, dollars per 1,000 tokens.
PAST_CALLS = [
    ("openai", "gpt-4o-mini", 6, 0.0003),
    ("anthropic", "claude-haiku-4-5", 3, 0.002),
    ("ollama", "qwen2.5-coder:3b", 2, 0.0),
]


class Api:
    def __init__(self, client: TestClient) -> None:
        self.client = client

    def __call__(self, method: str, path: str, **options: Any) -> Any:
        response = self.client.request(method, f"/api/v1/{path}", **options)
        if response.is_error:
            raise SystemExit(f"{method} {path} failed: {response.status_code} {response.text}")
        is_json = response.headers.get("content-type", "").startswith("application/json")
        return response.json() if is_json else response.text


def sign_in(client: TestClient) -> None:
    body = {"email": EMAIL, "password": PASSWORD}
    response = client.post("/api/v1/auth/register", json=body)
    if response.status_code == 409:
        response = client.post("/api/v1/auth/login", json=body)
        if response.is_error:
            raise SystemExit(f"{EMAIL} exists with another password. Nothing was changed.")
    client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"


def clear(api: Api) -> None:
    for path in ("conversations", "dashboards", "metrics", "datasets"):
        for item in api("GET", path)["items"]:
            api("DELETE", f"{path}/{item['id']}")


def fill(api: Api, base_url: str) -> None:
    with tempfile.TemporaryDirectory() as folder:
        ids = {}
        for path in write_datasets(Path(folder)):
            files = {"file": (path.name, path.read_bytes(), "text/csv")}
            ids[path.stem] = api("POST", "datasets", files=files)["id"]
    for name, descriptions in DESCRIPTIONS.items():
        api("PATCH", f"datasets/{ids[name]}/columns", json={"descriptions": descriptions})
    for name, expression in METRICS.items():
        api("POST", "metrics", json={"name": name, "expression": expression})

    model = {"provider": "openai_compatible", "model": MODELS[0], "api_base": base_url}
    for turns in CONVERSATIONS:
        conversation = None
        for question in turns:
            body = {"question": question.text, "provider": model, "conversation_id": conversation}
            events = api("POST", f"datasets/{ids[question.dataset]}/ask", json=body)
            if "event: done" not in events:
                raise SystemExit(f"No answer to {question.text!r}: {events}")
            conversation = conversation or api("GET", "conversations")["items"][0]["id"]
        last = api("GET", f"conversations/{conversation}")["messages"][-1]
        rating = f"conversations/{conversation}/messages/{last['id']}/feedback"
        api("PUT", rating, json={"rating": "up", "use_as_example": False})

    for name, pins in DASHBOARDS:
        board = api("POST", "dashboards", json={"name": name})
        for title, text, _ in pins:
            question = QUESTIONS[text]
            item = {"dataset_id": ids[question.dataset], "title": title, "sql": question.sql}
            board = api("POST", f"dashboards/{board['id']}/items", json=item)
        layout = [
            {"id": item["id"], "title": item["title"], "width": 2 if wide else 1}
            for item, (_, _, wide) in zip(board["items"], pins, strict=True)
        ]
        api("PATCH", f"dashboards/{board['id']}", json={"items": layout})

    api("PUT", f"datasets/{ids['customers']}/privacy",
        json={"enabled": True, "columns": ["full_name", "email", "phone"]})  # fmt: skip


def spread_over_time() -> None:
    """Give the content believable dates, and the usage page a month of made-up calls."""
    rng = random.Random(5)
    now = datetime.now(UTC)
    with get_session_factory()() as db:
        user = db.scalars(select(User).where(User.email == EMAIL)).one()
        ages: dict[str, timedelta] = {}  # By name or title. The last of each list is the newest.
        for names, step in (
            (DATASETS, 5.0),
            ([turns[0].text for turns in CONVERSATIONS], 1.3),
            ([name for name, _ in DASHBOARDS], 2.2),
        ):
            for index, name in enumerate(reversed(names)):
                ages[name] = timedelta(days=index * step, minutes=12)
        content: list[Dataset | Conversation | Dashboard]
        content = [*user.datasets, *user.conversations, *user.dashboards]
        for row in content:
            name = row.title if isinstance(row, Conversation) else row.name
            row.created_at = row.updated_at = now - ages[name]
            if isinstance(row, Conversation):
                for offset, message in enumerate(row.messages):
                    message.created_at = row.created_at + timedelta(seconds=offset)
        db.execute(delete(LLMCall).where(LLMCall.owner_id == user.id))
        for day in range(60):
            when = now - timedelta(days=day)
            busy = 4 if when.weekday() >= 5 else 14
            for _ in range(rng.randrange(busy // 2, busy)):
                provider, name, _, price = rng.choices(PAST_CALLS, [c[2] for c in PAST_CALLS])[0]
                sent, got = rng.randrange(700, 2600), rng.randrange(40, 320)
                db.add(
                    LLMCall(
                        owner_id=user.id,
                        provider=provider,
                        model=name,
                        purpose="sql_generation",
                        prompt_tokens=sent,
                        completion_tokens=got,
                        total_tokens=sent + got,
                        cost_usd=round((sent + got) / 1000 * price, 6),
                        cost_source="catalog",
                        latency_ms=rng.randrange(400, 5200),
                        created_at=when - timedelta(minutes=rng.randrange(300)),
                    )
                )
        db.commit()


def main() -> None:
    settings = get_settings()
    if not settings.database_url.startswith("sqlite"):
        sys.exit(
            "The demo account has a public password, so it is only for a local SQLite database."
        )
    settings.rate_limit_requests = 10_000  # For this process only.
    server = make_server(port=0, delay=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with TestClient(create_app()) as client:
        sign_in(client)
        api = Api(client)
        clear(api)
        fill(api, f"http://127.0.0.1:{server.server_address[1]}/v1")
    spread_over_time()
    server.shutdown()
    print(f"Demo account ready. Sign in with {EMAIL} and the password {PASSWORD}")


if __name__ == "__main__":
    main()
