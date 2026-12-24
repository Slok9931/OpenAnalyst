from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1.datasets import get_max_upload_bytes, get_upload_storage_dir
from app.core.database import get_db
from app.core.login_guard import login_guard
from app.core.request_limits import ApiLimitsMiddleware
from app.main import app
from app.models import Base


def _reset_rate_limiter() -> None:
    layer = getattr(app, "middleware_stack", None)
    while layer is not None:
        if isinstance(layer, ApiLimitsMiddleware):
            layer.request_times.clear()
            return
        layer = getattr(layer, "app", None)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        session = test_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_upload_storage_dir] = lambda: tmp_path / "uploads"
    app.dependency_overrides[get_max_upload_bytes] = lambda: 1024 * 1024
    _reset_rate_limiter()
    login_guard.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()
