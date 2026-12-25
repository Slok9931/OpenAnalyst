"""Dashboards: queries pinned from an answer or an insight, in an order the user chose."""

from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.analysis import query_runner
from app.api.v1.ask import MAX_SAVED_ROWS
from app.api.v1.datasets import AuthenticatedUser, DatabaseSession, owned_dataset_file
from app.api.v1.limits import counts_as_query, room_for_dashboard
from app.api.v1.tables import load_tables
from app.data.query_runner import (
    QueryExecutionError,
    QueryMemoryError,
    QueryResult,
    QueryTimeoutError,
)
from app.data.sql_validator import SQLValidationError
from app.data.visualization import visualize
from app.exports.files import attachment
from app.exports.report import dashboard_sections, to_html
from app.models import Dashboard, DashboardItem, User
from app.schemas.dashboard import (
    MAX_ITEMS,
    DashboardChartPreview,
    DashboardCreate,
    DashboardItemCreate,
    DashboardListItem,
    DashboardListResponse,
    DashboardResponse,
    DashboardUpdate,
)

PREVIEW_CHARTS = 4

router = APIRouter(prefix="/dashboards", tags=["dashboards"])


def owned_dashboard(db: Session, dashboard_id: UUID, user: User) -> Dashboard:
    dashboard = db.get(Dashboard, dashboard_id)
    if dashboard is None or dashboard.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Dashboard not found")
    return dashboard


def _query(
    db: Session, user: User, dataset_id: UUID, sql: str, tables: Mapping[str, UUID]
) -> QueryResult:
    """Run a pinned query. The message of an HTTPException is safe to show."""
    _, path = owned_dataset_file(db, dataset_id, user)
    others = load_tables(db, user, tables)
    try:
        return query_runner(path, others)(sql)
    except (SQLValidationError, QueryTimeoutError, QueryMemoryError) as error:
        raise HTTPException(422, detail=str(error)) from None
    except QueryExecutionError:
        raise HTTPException(422, detail="The query could not be run") from None


def _store(item: DashboardItem, result: QueryResult) -> None:
    saved = result.model_dump()
    saved["rows"] = saved["rows"][:MAX_SAVED_ROWS]
    item.result, item.chart = saved, visualize(result).model_dump()
    item.error, item.refreshed_at = None, datetime.now(UTC)


def _touch(dashboard: Dashboard) -> None:
    dashboard.updated_at = datetime.now(UTC)


@router.get("", response_model=DashboardListResponse)
def list_dashboards(db: DatabaseSession, user: AuthenticatedUser) -> DashboardListResponse:
    rows = db.execute(
        select(Dashboard, func.count(DashboardItem.id))
        .outerjoin(DashboardItem)
        .where(Dashboard.owner_id == user.id)
        .group_by(Dashboard.id)
        .order_by(Dashboard.updated_at.desc())
    )
    charts: dict[UUID, list[DashboardChartPreview]] = {}
    pinned = db.execute(
        select(DashboardItem.dashboard_id, DashboardItem.title, DashboardItem.chart)
        .join(Dashboard)
        .where(Dashboard.owner_id == user.id)
        .order_by(DashboardItem.position)
    )
    for dashboard_id, title, chart in pinned:
        shown = charts.setdefault(dashboard_id, [])
        if len(shown) < PREVIEW_CHARTS:
            shown.append(DashboardChartPreview(title=title, kind=chart["kind"]))
    items = []
    for dashboard, count in rows:
        items.append(
            DashboardListItem(
                id=dashboard.id,
                name=dashboard.name,
                created_at=dashboard.created_at,
                updated_at=dashboard.updated_at,
                item_count=count,
                charts=charts.get(dashboard.id, []),
            )
        )
    return DashboardListResponse(items=items)


@router.post(
    "",
    response_model=DashboardResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(room_for_dashboard)],
)
def create_dashboard(
    body: DashboardCreate, db: DatabaseSession, user: AuthenticatedUser
) -> Dashboard:
    dashboard = Dashboard(owner_id=user.id, name=body.name)
    db.add(dashboard)
    db.commit()
    return dashboard


@router.get("/{dashboard_id}", response_model=DashboardResponse)
def get_dashboard(dashboard_id: UUID, db: DatabaseSession, user: AuthenticatedUser) -> Dashboard:
    return owned_dashboard(db, dashboard_id, user)


@router.get("/{dashboard_id}/export", response_class=HTMLResponse)
def export_dashboard(
    dashboard_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> HTMLResponse:
    """The dashboard as one HTML file, which also prints well."""
    dashboard = owned_dashboard(db, dashboard_id, user)
    report = to_html(dashboard.name, dashboard_sections(dashboard.items))
    return HTMLResponse(report, headers=attachment(dashboard.name, "html"))


@router.patch("/{dashboard_id}", response_model=DashboardResponse)
def update_dashboard(
    dashboard_id: UUID, body: DashboardUpdate, db: DatabaseSession, user: AuthenticatedUser
) -> Dashboard:
    """Rename a dashboard, or save the order, titles and widths of its items."""
    dashboard = owned_dashboard(db, dashboard_id, user)
    if body.name is not None:
        dashboard.name = body.name
    if body.items is not None:
        items = {item.id: item for item in dashboard.items}
        if sorted(items) != sorted(entry.id for entry in body.items):
            # Something was pinned or removed elsewhere. Saving would lose it.
            raise HTTPException(409, detail="The dashboard has changed. Reload it and try again.")
        for position, entry in enumerate(body.items):
            item = items[entry.id]
            item.position, item.title, item.width = position, entry.title, entry.width
    _touch(dashboard)
    db.commit()
    db.refresh(dashboard)
    return dashboard


@router.delete("/{dashboard_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dashboard(dashboard_id: UUID, db: DatabaseSession, user: AuthenticatedUser) -> Response:
    db.delete(owned_dashboard(db, dashboard_id, user))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{dashboard_id}/items",
    response_model=DashboardResponse,
    status_code=201,
    dependencies=[Depends(counts_as_query)],
)
def pin_item(
    dashboard_id: UUID, body: DashboardItemCreate, db: DatabaseSession, user: AuthenticatedUser
) -> Dashboard:
    """Pin a query. It runs here, so the chart always comes from the data."""
    dashboard = owned_dashboard(db, dashboard_id, user)
    if len(dashboard.items) >= MAX_ITEMS:
        raise HTTPException(409, detail=f"A dashboard holds at most {MAX_ITEMS} charts")
    item = DashboardItem(
        dataset_id=body.dataset_id,
        position=max((other.position for other in dashboard.items), default=-1) + 1,
        title=body.title,
        note=body.note,
        sql=body.sql,
        tables={name: str(dataset_id) for name, dataset_id in (body.tables or {}).items()} or None,
    )
    _store(item, _query(db, user, body.dataset_id, body.sql, body.tables or {}))
    dashboard.items.append(item)
    _touch(dashboard)
    db.commit()
    return dashboard


@router.delete("/{dashboard_id}/items/{item_id}", response_model=DashboardResponse)
def unpin_item(
    dashboard_id: UUID, item_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> Dashboard:
    dashboard = owned_dashboard(db, dashboard_id, user)
    item = next((item for item in dashboard.items if item.id == item_id), None)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Chart not found")
    dashboard.items.remove(item)
    _touch(dashboard)
    db.commit()
    return dashboard


@router.post(
    "/{dashboard_id}/refresh",
    response_model=DashboardResponse,
    dependencies=[Depends(counts_as_query)],
)
def refresh_dashboard(
    dashboard_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> Dashboard:
    """Run every query again. One that fails keeps its last result and says why."""
    dashboard = owned_dashboard(db, dashboard_id, user)
    for item in dashboard.items:
        before = item.result
        try:
            tables = {name: UUID(dataset_id) for name, dataset_id in (item.tables or {}).items()}
            _store(item, _query(db, user, item.dataset_id, item.sql, tables))
        except HTTPException as error:
            item.error = str(error.detail)[:500]
            continue
        if item.result != before:
            item.note = None  # It described the old numbers.
    db.commit()
    return dashboard
