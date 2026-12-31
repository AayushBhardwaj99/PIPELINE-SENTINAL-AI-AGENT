"""Run from backend with python -m scripts.check_gemini. May consume API quota."""

import logging
import sys
from pathlib import Path

from pydantic import ValidationError
from pydantic_settings import SettingsError

if __package__ in (None, ""):
    # Also support running this file directly from outside the backend directory.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.services.gemini_service import check_gemini


def main() -> int:
    # The CLI only prints our fixed result messages, never HTTP or provider logs.
    logging.disable(logging.CRITICAL)
    try:
        settings = get_settings()
    except (ValidationError, SettingsError):
        print("Invalid environment settings. Check the project .env file.")
        return 2
    result = check_gemini(settings)
    print(result.message)
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
