from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from app.core.config import get_settings

BACKEND = Path(__file__).resolve().parents[1]


def test_migrations_match_the_models_and_can_be_undone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'app.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    config = Config()
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    try:
        command.upgrade(config, "head")
        command.check(config)  # Raises if a model has something no migration creates.
        command.downgrade(config, "base")
    finally:
        get_settings.cache_clear()

    assert inspect(create_engine(url)).get_table_names() == ["alembic_version"]
