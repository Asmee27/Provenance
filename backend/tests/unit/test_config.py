from app.config import Settings


def _clear_db_env(monkeypatch) -> None:
    for key in (
        "DATABASE_URL",
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "DB_ECHO",
    ):
        monkeypatch.delenv(key, raising=False)


def test_default_settings_without_env_file(monkeypatch) -> None:
    _clear_db_env(monkeypatch)

    cfg = Settings(_env_file=None)

    assert cfg.app_name == "ProjectPulse API"
    assert cfg.postgres_host == "localhost"
    assert cfg.postgres_port == 5432
    assert cfg.postgres_db == "projectpulse"
    assert cfg.sqlalchemy_database_url == "postgresql+psycopg://localhost:5432/projectpulse"


def test_database_url_normalizes_to_psycopg_driver(monkeypatch) -> None:
    _clear_db_env(monkeypatch)

    cfg_postgres = Settings(
        _env_file=None,
        database_url="postgres://alice:secret@db.internal:5432/projectpulse",
    )
    cfg_postgresql = Settings(
        _env_file=None,
        database_url="postgresql://alice:secret@db.internal:5432/projectpulse",
    )
    cfg_psycopg = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://alice:secret@db.internal:5432/projectpulse",
    )

    expected = "postgresql+psycopg://alice:secret@db.internal:5432/projectpulse"
    assert cfg_postgres.sqlalchemy_database_url == expected
    assert cfg_postgresql.sqlalchemy_database_url == expected
    assert cfg_psycopg.sqlalchemy_database_url == expected


def test_database_url_built_from_postgres_components_encodes_password(monkeypatch) -> None:
    _clear_db_env(monkeypatch)

    cfg = Settings(
        _env_file=None,
        postgres_host="localhost",
        postgres_port=5433,
        postgres_db="projectpulse_test",
        postgres_user="pulse_user",
        postgres_password="p@ss/word#1",
    )

    assert cfg.sqlalchemy_database_url == (
        "postgresql+psycopg://pulse_user:p%40ss%2Fword%231@localhost:5433/projectpulse_test"
    )
