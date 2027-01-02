from pathlib import Path

import pytest


@pytest.fixture
def samples() -> Path:
    return Path(__file__).resolve().parents[3] / "scripts" / "samples"


@pytest.fixture
def source_file(tmp_path):
    def write(data: str | bytes) -> Path:
        path = tmp_path / "private-input"
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return path

    return write
