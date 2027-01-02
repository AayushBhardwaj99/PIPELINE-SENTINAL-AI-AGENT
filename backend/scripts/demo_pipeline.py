"""Run from backend with python -m scripts.demo_pipeline. Loopback PostgreSQL only."""

from sqlalchemy import func, select

from app.models import FailedRecord, Invoice, PipelineRun, RunStatus
from app.pipelines.runner import execute_pipeline
from scripts.demo_processing import ROOT, disposable_database, register_source


def run_demo():
    samples = ROOT / "scripts/samples"
    with disposable_database() as sessions:
        source_id = register_source(sessions)
        print("Status | Inserted | Duplicates | Rejected | Error")
        for name, expected in (
            ("processing.csv", RunStatus.PARTIAL_SUCCESS),
            ("processing.csv", RunStatus.PARTIAL_SUCCESS),
            ("missing_columns.csv", RunStatus.FAILED),
            ("invoices.csv", RunStatus.SUCCEEDED),
        ):
            result = execute_pipeline(source_id, samples / name, sessions)
            print(
                result.status.value,
                result.inserted_count,
                result.duplicate_count,
                result.rejected_count,
                result.error_code or "-",
                sep=" | ",
            )
            if result.status != expected:
                raise RuntimeError("Unexpected run status")
        with sessions() as session:
            counts = [
                session.scalar(select(func.count()).select_from(model))
                for model in (PipelineRun, FailedRecord, Invoice)
            ]
            if counts != [4, 8, 2]:
                raise RuntimeError("Unexpected persisted counts")
    print("Verified 4 runs, 8 rejected records and 2 invoices. Disposable database removed.")


if __name__ == "__main__":
    try:
        run_demo()
    except (Exception, SystemExit):
        print(
            "Demo failed. Check local database access, run results and disposable database cleanup."
        )
        raise SystemExit(1) from None
