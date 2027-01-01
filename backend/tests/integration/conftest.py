"""Shared PostgreSQL fixtures. Each test owns a newly created, disposable database."""

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import Engine
from sqlalchemy.engine import URL

from app.core.config import Settings
from app.db.session import build_engine


@pytest.fixture
def isolated_database() -> Iterator[URL]:
    target = os.getenv("TEST_POSTGRES_URL")
    if not target:
        pytest.skip("Set TEST_POSTGRES_URL=local to create disposable PostgreSQL databases")
    settings = (
        Settings()
        if target == "local"
        else Settings(_env_file=None, database_url=target, database_host_override=None)
    )
    url = settings.db_url
    if url.host not in {"127.0.0.1", "localhost", "::1"} or url.query:
        pytest.fail("Integration tests require a local PostgreSQL host without URL options")

    name = f"sentinel_test_{uuid4().hex}"
    identifier = sql.Identifier(name)
    with psycopg.connect(
        host=url.host,
        port=url.port or 5432,
        user=url.username,
        password=url.password,
        dbname="postgres",
        autocommit=True,
        connect_timeout=4,
    ) as admin:
        # Only enter cleanup after we successfully create our own unique database.
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        try:
            yield url.set(database=name)
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))


@pytest.fixture
def migration_config(isolated_database: URL) -> Config:
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.attributes["database_url"] = isolated_database
    return config


@pytest.fixture
def migrations(migration_config: Config) -> Config:
    command.upgrade(migration_config, "head")
    return migration_config


@pytest.fixture
def engine(isolated_database: URL, migrations: Config) -> Iterator[Engine]:
    db = build_engine(isolated_database)
    try:
        yield db
    finally:
        db.dispose()
