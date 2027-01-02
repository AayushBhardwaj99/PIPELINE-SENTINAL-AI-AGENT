"""Run from backend with python -m scripts.demo_extraction. Synthetic data only."""

import json
import sys
from pathlib import Path

import httpx

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipelines.extraction import APIEndpoint, ExtractionError, get_extractor
from app.pipelines.extraction.errors import InvalidSourceStructureError

SAMPLES = Path(__file__).resolve().parent / "samples"


def mock_response(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=(SAMPLES / "api_response.json").read_bytes())


def main() -> int:
    endpoint = APIEndpoint(url="https://billing.test/invoices", records_path="data.invoices")
    sources = {
        "CSV": (SAMPLES / "invoices.csv", {}),
        "EXCEL": (SAMPLES / "invoices.xlsx", {}),
        "JSON": (SAMPLES / "invoices.json", {}),
        "XML": (SAMPLES / "invoices.xml", {}),
        "REST_API": (
            "billing",
            {
                "endpoints": {"billing": endpoint},
                "transport": httpx.MockTransport(mock_response),
            },
        ),
    }
    expected = None
    try:
        for kind, (source, options) in sources.items():
            result = get_extractor(kind, **options).extract(source)
            records = [record.raw_data for record in result.records]
            preview = json.dumps(records[:1])
            print(f"{result.source_type.value} | {result.record_count} records | {preview}")
            if expected is None:
                expected = records
            if not records or records != expected:
                print("Unexpected sample data")
                return 1

        try:
            get_extractor("CSV").extract(SAMPLES / "missing_columns.csv")
        except InvalidSourceStructureError as error:
            print(f"Expected failure | {error.code} | {error}")
        else:
            print("Malformed sample was unexpectedly accepted")
            return 1
    except (ExtractionError, OSError) as error:
        print(f"Demo failed | {type(error).__name__}")
        return 1

    print("All five synthetic sources agree.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
