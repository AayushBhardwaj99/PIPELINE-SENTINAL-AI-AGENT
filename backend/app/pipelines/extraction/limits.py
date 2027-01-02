from dataclasses import dataclass, fields
from math import isfinite


@dataclass(frozen=True, slots=True, kw_only=True)
class ExtractionLimits:
    max_input_bytes: int = 10 * 1024 * 1024
    max_records: int = 10_000
    max_depth: int = 32
    max_excel_uncompressed_bytes: int = 50 * 1024 * 1024
    max_archive_members: int = 512
    max_excel_rows: int = 100_000
    max_columns: int = 1024
    max_cells: int = 500_000
    max_response_bytes: int = 10 * 1024 * 1024
    timeout_seconds: float = 15

    def __post_init__(self) -> None:
        for setting in fields(self):
            value = getattr(self, setting.name)
            if setting.name == "timeout_seconds":
                if type(value) not in (int, float) or not isfinite(value) or value <= 0:
                    raise ValueError("Timeout must be finite and positive")
            elif type(value) is not int or value <= 0:
                raise ValueError(f"{setting.name} must be a positive integer")
