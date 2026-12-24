"""A slow model must not keep a database connection, or a few chats would stop the server."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import get_db
from app.llm import CompletionRequest, CompletionResponse
from app.main import app
from app.models import Base
from tests.test_ask_endpoint import PROVIDER, SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]


@pytest.mark.parametrize("route", ["ask", "compare"])
def test_models_are_called_without_a_connection(
    client: TestClient, fake: FakeClient, tmp_path: Path, route: str
) -> None:
    engine = create_engine(
        f"sqlite:///{tmp_path}/pool.db", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def file_db():  # type: ignore[no-untyped-def]
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = file_db
    held: list[int] = []
    complete = fake.complete

    async def watched(request: CompletionRequest) -> CompletionResponse:
        held.append(engine.pool.checkedout())  # type: ignore[attr-defined]
        return await complete(request)

    fake.complete = watched  # type: ignore[method-assign]
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    fake.replies = [f"```sql\n{SQL}\n```"] * 2 + ["South leads."]
    if route == "ask":
        fake.replies.pop(0)
        assert "done" in dict(ask(client, headers, dataset))
    else:
        body: dict[str, Any] = {"question": "q", "providers": [PROVIDER, PROVIDER]}
        url = f"/api/v1/datasets/{dataset}/compare"
        assert client.post(url, headers=headers, json=body).status_code == 200
    assert held and set(held) == {0}
    engine.dispose()
