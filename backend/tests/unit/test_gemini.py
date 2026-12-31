import httpx
import httpx2
import pytest
from google.genai import errors, types

from app.core.config import Settings
from app.services.gemini_service import check_gemini


def settings(key="fake-key", model="test-model"):
    return Settings(
        _env_file=None, gemini_api_key=key, gemini_model=model, gemini_timeout_seconds=7
    )


@pytest.mark.parametrize(
    ("key", "model", "missing"),
    [
        ("", "model", "GEMINI_API_KEY"),
        ("  ", "model", "GEMINI_API_KEY"),
        ("key", " ", "GEMINI_MODEL"),
    ],
)
def test_missing_configuration(key, model, missing, gemini_client):
    config = settings(key, model)
    assert not config.gemini_configured
    result = check_gemini(config)
    assert result.exit_code == 2
    assert missing in result.message
    gemini_client.assert_not_called()


def test_success(gemini_client):
    generate = gemini_client.return_value.__enter__.return_value.models.generate_content
    generate.return_value = types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(parts=[types.Part(text="SENTINEL_READY")]))
        ]
    )
    result = check_gemini(settings())
    assert result.message == "SENTINEL_READY"
    assert result.exit_code == 0
    assert gemini_client.call_args.kwargs["api_key"] == "fake-key"
    options = gemini_client.call_args.kwargs["http_options"]
    assert options.timeout == 7000
    assert options.retry_options.attempts == 1
    assert generate.call_args.kwargs["model"] == "test-model"
    assert generate.call_args.kwargs["config"].max_output_tokens == 16
    gemini_client.return_value.__exit__.assert_called_once()


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (errors.ClientError(400, {"reason": "API_KEY_INVALID", "message": "fake-key"}), 3),
        (errors.ClientError(401, {"message": "fake-key"}), 3),
        (errors.ClientError(403, {"message": "fake-key"}), 3),
        (errors.ClientError(404, {"message": "fake-key"}), 4),
        (errors.ClientError(429, {"message": "fake-key"}), 5),
        (errors.ServerError(504, {"message": "fake-key"}), 6),
        (httpx.ReadTimeout("fake-key"), 6),
        (httpx2.ReadTimeout("fake-key"), 6),
        (httpx.ConnectError("fake-key"), 7),
        (errors.ServerError(503, {"message": "fake-key"}), 7),
        (RuntimeError("fake-key"), 8),
    ],
)
def test_sanitized_errors(gemini_client, error, code):
    generate = gemini_client.return_value.__enter__.return_value.models.generate_content
    generate.side_effect = error
    result = check_gemini(settings())
    assert result.exit_code == code
    assert "fake-key" not in result.message


@pytest.mark.parametrize("text", [None, "wrong response"])
def test_unexpected_text(gemini_client, text):
    generate = gemini_client.return_value.__enter__.return_value.models.generate_content
    generate.return_value.text = text
    assert check_gemini(settings()).exit_code == 8
