from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def gemini_client():
    # Even an accidental provider call in a test can never use a developer's API key.
    with patch("google.genai.Client") as client:
        yield client
