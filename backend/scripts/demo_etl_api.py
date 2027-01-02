"""Run a local HTTP workflow and verify the results in disposable PostgreSQL."""

from contextlib import contextmanager
from uuid import UUID

from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from app.core.config import Settings
from app.main import create_app
from app.models import Invoice
from scripts.demo_processing import disposable_database
from scripts.synthetic_invoices import MAPPINGS, expected_counts, synthetic_csv

BASE = "/api/v1"


@contextmanager
def isolated_api():
    with disposable_database() as sessions:
        with sessions() as session:
            url = session.get_bind().url
        settings = Settings(
            _env_file=None,
            app_env="test",
            database_url=SecretStr(url.render_as_string(hide_password=False)),
            database_host_override=None,
            gemini_api_key="",
        )
        with TestClient(create_app(settings)) as client:
            yield client, sessions


def register(client, name):
    response = client.post(f"{BASE}/data-sources", json={"name": name, "source_type": "CSV"})
    response.raise_for_status()
    key = response.json()["id"]
    client.put(f"{BASE}/data-sources/{key}/mappings", json=MAPPINGS).raise_for_status()
    return key


def upload(client, key, data):
    response = client.post(
        f"{BASE}/data-sources/{key}/runs", files={"file": ("synthetic.csv", data, "text/csv")}
    )
    response.raise_for_status()
    return response.json()


def verify(run, expected):
    actual = tuple(run[field + "_count"] for field in ("inserted", "duplicate", "rejected"))
    if actual != expected or sum(actual) != run["received_count"]:
        raise RuntimeError("Incorrect outcome accounting")


def invoice_count(sessions, key):
    with sessions() as session:
        return session.scalar(
            select(func.count()).select_from(Invoice).where(Invoice.source_id == UUID(key))
        )


def main():
    with isolated_api() as (client, sessions):
        key = register(client, "Synthetic paper billing")
        data = synthetic_csv(100)
        inserted, duplicates, rejected = expected_counts(100)
        first = upload(client, key, data)
        verify(first, (inserted, duplicates, rejected))
        detail = client.get(f"{BASE}/pipeline-runs/{first['id']}").json()
        failures = client.get(f"{BASE}/pipeline-runs/{first['id']}/failed-records").json()["items"]
        invoices = client.get(f"{BASE}/invoices", params={"source_id": key, "limit": 100}).json()[
            "items"
        ]
        if (
            detail != first
            or len(failures) != rejected
            or len(invoices) != inserted
            or not all(isinstance(item["amount"], str) for item in invoices)
        ):
            raise RuntimeError("Unexpected history or invoices")
        print(
            "First pass",
            first["status"],
            "inserted",
            inserted,
            "duplicates",
            duplicates,
            "rejected",
            rejected,
        )
        print("Rejections", sorted(issue["code"] for row in failures for issue in row["issues"]))
        replay = upload(client, key, data)
        verify(replay, (0, inserted + duplicates, rejected))
        history = client.get(f"{BASE}/pipeline-runs", params={"source_id": key}).json()["items"]
        if (
            len(history) != 2
            or first["id"] == replay["id"]
            or invoice_count(sessions, key) != inserted
        ):
            raise RuntimeError("Unexpected replay")
        print(
            "Replay inserted",
            replay["inserted_count"],
            "duplicates",
            replay["duplicate_count"],
            "rejected",
            replay["rejected_count"],
        )
        print("Verified two runs and", inserted, "canonical invoices.")
    print("Disposable database removed.")


if __name__ == "__main__":
    main()
