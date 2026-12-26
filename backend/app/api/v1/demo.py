"""Look around without an account: every visitor gets one of their own, for a day."""

import secrets
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, NamedTuple
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select

from app.api.v1.analysis import query_runner
from app.api.v1.auth import DatabaseSession, start_session
from app.api.v1.datasets import get_upload_storage_dir
from app.core import quotas
from app.core.config import get_settings
from app.core.security import hash_password
from app.data.dataset_checks import build_profile_with_checks
from app.data.duckdb_store import convert_to_parquet
from app.data.lifecycle import delete_account, delete_expired_accounts
from app.data.visualization import visualize
from app.models import Dashboard, DashboardItem, Dataset, Metric, User
from app.schemas.auth import TokenResponse

LIFETIME = timedelta(hours=24)
MAX_ACCOUNTS = 300
PER_ADDRESS_AND_HOUR = 10

router = APIRouter(prefix="/demo", tags=["demo"])


class Table(NamedTuple):
    file: bytes  # Parquet.
    values: dict[str, Any]


class Sample(NamedTuple):
    """The content of a demo account. Making it takes a second, copying it does not."""

    tables: dict[str, Table]
    metrics: dict[str, str]
    # The name of each dashboard, and for each chart its table and values.
    boards: list[tuple[str, list[tuple[str, dict[str, Any]]]]]


def _tables(folder: Path) -> Iterator[tuple[str, Table]]:
    from demo.content import DESCRIPTIONS, write_generated

    for source in write_generated(folder):
        stored = folder / f"{source.stem}.parquet"
        converted = convert_to_parquet(source, "csv", stored)
        values = {
            "name": source.stem,
            "original_filename": source.name,
            "file_format": "csv",
            "file_size_bytes": source.stat().st_size,
            "row_count": converted.row_count,
            "column_count": converted.column_count,
            "profile": build_profile_with_checks(stored),
            "column_descriptions": DESCRIPTIONS.get(source.stem, {}),
        }
        yield source.stem, Table(stored.read_bytes(), values)


@lru_cache
def sample() -> Sample:
    from demo.content import DASHBOARDS, METRICS, QUESTIONS

    boards = []
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        tables = dict(_tables(folder))
        for title, pins in DASHBOARDS:
            charts = []
            for heading, text, wide in pins:
                question = QUESTIONS[text]
                if question.dataset not in tables:
                    continue
                result = query_runner(folder / f"{question.dataset}.parquet")(question.sql)
                chart = {
                    "title": heading,
                    "width": 2 if wide else 1,
                    "sql": question.sql,
                    "result": result.model_dump(),
                    "chart": visualize(result).model_dump(),
                }
                charts.append((question.dataset, chart))
            if charts:
                boards.append((title, charts))
    return Sample(tables, METRICS, boards)


def fill(db: DatabaseSession, user: User, folder: Path) -> None:
    content, now = sample(), datetime.now(UTC)
    folder.mkdir(parents=True, exist_ok=True)
    ids = {}
    # The last ones are the newest, so that lists show the best first.
    for age, (name, table) in zip(range(len(content.tables), 0, -1), content.tables.items()):
        ids[name] = uuid4()
        path = folder / f"{ids[name]}.parquet"
        db.add(
            Dataset(
                id=ids[name],
                owner_id=user.id,
                storage_path=str(path),
                created_at=now - timedelta(minutes=age),
                **table.values,
            )
        )
        db.flush()  # A failed copy then has a record, by which the account's removal finds it.
        path.write_bytes(table.file)
    for name, expression in content.metrics.items():
        db.add(Metric(owner_id=user.id, name=name, name_key=name.lower(), expression=expression))
    for age, (title, charts) in zip(range(len(content.boards), 0, -1), content.boards):
        when = now - timedelta(minutes=age)
        board = Dashboard(owner_id=user.id, name=title, created_at=when, updated_at=when)
        board.items = [
            DashboardItem(dataset_id=ids[table], position=place, refreshed_at=now, **values)
            for place, (table, values) in enumerate(charts)
        ]
        db.add(board)
    db.commit()


@router.post("", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def start_demo(
    request: Request,
    response: Response,
    db: DatabaseSession,
    folder: Annotated[Path, Depends(get_upload_storage_dir)],
) -> TokenResponse:
    if not get_settings().demo_mode:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="This server has no demo")
    address = request.client.host if request.client else "unknown"
    quotas.demos.spend(address, PER_ADDRESS_AND_HOUR)
    delete_expired_accounts(db)
    alive = select(func.count()).select_from(User).where(User.expires_at.is_not(None))
    if (db.scalar(alive) or 0) >= MAX_ACCOUNTS:
        raise HTTPException(503, detail="The demo has many visitors now. Try again later.")
    user = User(
        email=f"demo-{secrets.token_hex(4)}@example.com",
        password_hash=hash_password(secrets.token_urlsafe(32)),  # Nobody knows it.
        expires_at=datetime.now(UTC) + LIFETIME,
    )
    db.add(user)
    db.commit()
    user_id = user.id
    try:
        fill(db, user, folder)
    except Exception:
        db.rollback()
        delete_account(db, user_id)
        raise
    return start_session(request, response, str(user_id))
