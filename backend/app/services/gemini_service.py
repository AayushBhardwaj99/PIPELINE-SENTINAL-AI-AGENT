"""Manual connectivity probe. No client is created when the API starts."""

from dataclasses import dataclass

import httpx
import httpx2
from google import genai
from google.genai import errors, types

from app.core.config import Settings

EXPECTED = "SENTINEL_READY"


@dataclass(frozen=True)
class ProbeResult:
    message: str
    exit_code: int


def _api_failure(error: errors.APIError) -> ProbeResult:
    if error.code in (401, 403) or (error.code == 400 and "API_KEY_INVALID" in str(error.details)):
        return ProbeResult("Gemini rejected the API key or access permissions.", 3)
    if error.code in (400, 404):
        return ProbeResult("Check the Gemini model, API key and request settings.", 4)
    if error.code == 429:
        return ProbeResult("Gemini rate limit or quota reached.", 5)
    if error.code in (408, 504):
        return ProbeResult("Gemini request timed out.", 6)
    return ProbeResult("Gemini service unavailable or request rejected.", 7)


def check_gemini(settings: Settings) -> ProbeResult:
    key = settings.gemini_api_key.get_secret_value().strip()
    if not key:
        return ProbeResult("Set GEMINI_API_KEY to run the check.", 2)
    if not settings.gemini_model:
        return ProbeResult("Set GEMINI_MODEL to run the check.", 2)

    try:
        options = types.HttpOptions(
            timeout=settings.gemini_timeout_seconds * 1000,
            retry_options=types.HttpRetryOptions(attempts=1),
        )
        with genai.Client(api_key=key, enterprise=False, http_options=options) as client:
            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=f"Reply with exactly {EXPECTED}",
                config=types.GenerateContentConfig(max_output_tokens=16),
            )
            if (response.text or "").strip() == EXPECTED:
                return ProbeResult(EXPECTED, 0)
            return ProbeResult("Gemini returned an unexpected or empty response.", 8)
    except errors.APIError as error:
        return _api_failure(error)
    except (TimeoutError, httpx.TimeoutException, httpx2.TimeoutException):
        return ProbeResult("Gemini request timed out.", 6)
    except (OSError, httpx.RequestError, httpx2.RequestError):
        return ProbeResult("Network error connecting to Gemini.", 7)
    except Exception:
        # A provider exception may contain credentials or the entire request.
        return ProbeResult("Unexpected error during the Gemini check.", 8)
