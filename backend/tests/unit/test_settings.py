import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.mark.parametrize("origin", ["*", "https://*.example.org", "http://localhost:5173/path"])
def test_reject_unsafe_origin(origin):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cors_origins=[origin])


@pytest.mark.parametrize("timeout", [0, 121])
def test_timeout_bounds(timeout):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, gemini_timeout_seconds=timeout)


def test_docker_host_override_and_hidden_secrets():
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:fake%40password@localhost:9999/example",
        database_host_override="postgres",
        gemini_api_key="fake-key",
    )
    assert settings.db_url.host == "postgres"
    assert settings.db_url.port == 5432
    assert settings.db_url.password == "fake@password"
    text = repr(settings) + settings.model_dump_json()
    assert "fake" not in text


def test_reject_wrong_driver():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="sqlite://")
