"""Run against databases created by this fixture only."""

import os
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from pydantic import SecretStr
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import build_engine
from app.main import create_app
from app.models import DataSource, SourceType

pytestmark = pytest.mark.integration


@pytest.fixture
def isolated_database():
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
def migrations(isolated_database):
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.attributes["database_url"] = isolated_database
    command.upgrade(config, "head")
    return config


@pytest.fixture
def engine(isolated_database, migrations):
    db = build_engine(isolated_database)
    try:
        yield db
    finally:
        db.dispose()


def test_upgrade_downgrade_upgrade(engine, migrations):
    assert inspect(engine).has_table("data_sources")
    command.downgrade(migrations, "base")
    assert not inspect(engine).has_table("data_sources")
    command.upgrade(migrations, "head")
    assert inspect(engine).has_table("data_sources")
    command.check(migrations)


def test_database_backed_endpoints(isolated_database, migrations):
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=SecretStr(isolated_database.render_as_string(hide_password=False)),
        database_host_override=None,
        gemini_api_key="",
        gemini_model="",
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/health/ready").json() == {
            "status": "ready",
            "database": "connected",
        }
        assert client.get("/api/v1/system/status").json()["database"] == {"status": "connected"}


def test_valid_types_defaults_and_update(engine):
    with Session(engine, expire_on_commit=False) as session:
        with session.begin():
            sources = [DataSource(name=t.value, source_type=t) for t in SourceType]
            session.add_all(sources)
        for source in sources:
            assert isinstance(source.id, UUID)
            assert source.is_active is True
            assert source.description is None
            assert source.created_at.utcoffset().total_seconds() == 0
            assert source.updated_at == source.created_at
        with session.begin():
            sources[0].description = "Test input"
        session.refresh(sources[0])
        assert sources[0].updated_at > sources[0].created_at


@pytest.mark.parametrize(
    ("name", "source_type", "sqlstate"),
    [
        (None, "CSV", "23502"),
        ("  \t", "JSON", "23514"),
        ("Sample", "BAD", "23514"),
        ("Sample", None, "23502"),
        ("Duplicate", "CSV", "23505"),
    ],
)
def test_database_rejects_invalid_data(engine, name, source_type, sqlstate):
    insert = text(
        "INSERT INTO data_sources (id, name, source_type) VALUES (:id, :name, :source_type)"
    )
    with engine.begin() as connection:
        connection.execute(insert, {"id": uuid4(), "name": "Duplicate", "source_type": "XML"})
    with pytest.raises(IntegrityError) as error, engine.begin() as connection:
        connection.execute(insert, {"id": uuid4(), "name": name, "source_type": source_type})
    assert error.value.orig.sqlstate == sqlstate
