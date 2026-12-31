from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import get_session
from app.main import create_app


@pytest.fixture
def client():
    settings = Settings(
        _env_file=None,
        app_env="test",
        app_name="Pipeline Sentinel",
        app_version="0.1.0",
        cors_origins=["http://localhost:5173"],
        gemini_api_key="",
        gemini_model="",
    )
    app = create_app(settings)
    # Only SELECT 1 is exercised here. Schema and migrations run on real PostgreSQL.
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})

    def session():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_session] = session
    with TestClient(app) as client:
        yield client
    engine.dispose()


def test_root(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {
        "name": "Pipeline Sentinel",
        "version": "0.1.0",
        "description": "AI-powered integration observability platform",
    }


def test_docs(client):
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").json()["info"]["title"] == "Pipeline Sentinel API"


def test_live_has_no_dependencies(client, gemini_client):
    def forbidden():
        pytest.fail("Liveness requested a database session")

    client.app.dependency_overrides[get_session] = forbidden
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}
    gemini_client.assert_not_called()


def test_ready(client):
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "connected"}


def test_unavailable_database(client, capsys):
    failure = OperationalError("SELECT 1", {}, Exception("sensitive-driver-detail"))
    with patch.object(Session, "scalar", side_effect=failure):
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "not_ready", "database": "disconnected"}
        status = client.get("/api/v1/system/status")
        assert status.status_code == 200
        assert status.json()["database"] == {"status": "disconnected"}
        assert "sensitive-driver-detail" not in status.text + capsys.readouterr().err


def test_status_without_key(client, gemini_client):
    response = client.get("/api/v1/system/status")
    assert response.status_code == 200
    assert response.json() == {
        "application": "Pipeline Sentinel",
        "version": "0.1.0",
        "environment": "test",
        "database": {"status": "connected"},
        "ai": {"provider": "gemini", "configured": False, "connectivity": "not_checked"},
    }
    gemini_client.assert_not_called()


def test_configured_is_not_authenticated(client, gemini_client):
    client.app.state.settings = Settings(
        _env_file=None, gemini_api_key="test-only", gemini_model="test-model"
    )
    response = client.get("/api/v1/system/status")
    assert response.json()["ai"] == {
        "provider": "gemini",
        "configured": True,
        "connectivity": "not_checked",
    }
    assert "test-only" not in response.text
    gemini_client.assert_not_called()


def test_cors(client):
    url = "/api/v1/system/status"
    origin = "http://localhost:5173"
    assert (
        client.get(url, headers={"Origin": origin}).headers["access-control-allow-origin"] == origin
    )
    denied = client.get(url, headers={"Origin": "https://other.invalid"})
    assert "access-control-allow-origin" not in denied.headers


def test_safe_unexpected_error(client):
    with patch.object(Session, "scalar", side_effect=RuntimeError("private-detail")):
        response = client.get("/api/v1/health/ready")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
