from pathlib import Path
from unittest.mock import MagicMock

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

import app.database as database
import app.models  # noqa: F401
from app.database import Base, engine, get_db

BACKEND_DIR = Path(__file__).resolve().parents[2]


def test_engine_uses_postgresql_psycopg_dialect() -> None:
    assert engine.dialect.name == "postgresql"
    assert engine.dialect.driver == "psycopg"


def test_get_db_yields_and_closes_session(monkeypatch) -> None:
    mock_session = MagicMock()
    monkeypatch.setattr(database, "SessionLocal", lambda: mock_session)

    gen = get_db()
    yielded = next(gen)
    assert yielded is mock_session

    with pytest.raises(StopIteration):
        next(gen)

    mock_session.close.assert_called_once()


def test_get_db_propagates_exceptions_and_closes_session(monkeypatch) -> None:
    mock_session = MagicMock()
    monkeypatch.setattr(database, "SessionLocal", lambda: mock_session)

    gen = get_db()
    next(gen)

    with pytest.raises(RuntimeError, match="database failure"):
        gen.throw(RuntimeError("database failure"))

    mock_session.close.assert_called_once()


def test_metadata_and_alembic_initial_revision_configured() -> None:
    assert {"users", "projects", "submissions"}.issubset(Base.metadata.tables.keys())

    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    script = ScriptDirectory.from_config(alembic_cfg)
    heads = script.get_heads()

    assert len(heads) == 1
