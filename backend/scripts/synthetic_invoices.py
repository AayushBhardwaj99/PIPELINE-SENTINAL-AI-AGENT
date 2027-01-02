"""Reproducible CSV with an independent expected-count formula."""

import csv
from io import StringIO
from random import Random

from app.pipelines.extraction import ExtractionLimits

SEED = 20260115
MAPPINGS = [
    {"source_field": key, "target_field": field, "is_required": True}
    for key, field in (
        ("bill_no", "invoice_number"),
        ("supplier", "vendor_name"),
        ("amt", "amount"),
        ("issued_on", "invoice_date"),
    )
]


def expected_counts(size: int) -> tuple[int, int, int]:
    groups, remainder = divmod(size, 100)
    return groups * 90 + remainder, groups * 4, groups * 6


def synthetic_csv(size: int, seed: int = SEED) -> bytes:
    if not 1 <= size <= ExtractionLimits().max_records:
        raise ValueError("Choose a positive size within the extraction limit")
    random = Random(seed)
    rows = []
    for start in range(0, size, 100):
        length = min(size - start, 100)
        for i in range(90 if length == 100 else length):
            cents = random.randint(1, 99999999)
            rows.append(
                [
                    f"{start + i:08}",
                    f"Fictional Paperworks {i % 11}",
                    f"{cents // 100}.{cents % 100:02}",
                    "2026-01-15",
                ]
            )
        if length == 100:
            rows.extend(rows[start : start + 4])
            for i, (supplier, amount, issued) in enumerate(
                [
                    ("Fablefinch", "1.00", "2026-01-15"),
                    ("Fablefinch", "2.00", "2026-01-15"),
                    ("Fablefinch", "-1.00", "2026-01-15"),
                    ("Fablefinch", "1.00", "2026-02-31"),
                    ("", "1.00", "2026-01-15"),
                    ("Fablefinch", "1.001", "2026-01-15"),
                ]
            ):
                rows.append([f"{start + 94 + max(i - 1, 0):08}", supplier, amount, issued])
    random.shuffle(rows)
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["bill_no", "supplier", "amt", "issued_on"])
    writer.writerows(rows)
    return buffer.getvalue().encode()
