"""Run from backend with python -m scripts.demo_processing against loopback PostgreSQL."""

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.session import build_engine
from app.models import DataSource, Invoice, SchemaMapping, SourceType, Transformation
from app.pipelines.extraction import get_extractor
from app.pipelines.processing import process_batch

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def disposable_database():
    url = Settings().db_url
    if url.host not in {"localhost", "127.0.0.1", "::1"} or url.query:
        raise ValueError("Local PostgreSQL required")
    name = f"sentinel_demo_{uuid4().hex}"
    identifier = sql.Identifier(name)
    with psycopg.connect(
        host=url.host,
        port=url.port,
        user=url.username,
        password=url.password,
        dbname="postgres",
        connect_timeout=4,
        autocommit=True,
    ) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        # Cleanup only runs if this process successfully created this exact database.
        try:
            target = url.set(database=name)
            config = Config(str(ROOT / "alembic.ini"))
            config.attributes["database_url"] = target
            command.upgrade(config, "head")
            engine = build_engine(target)
            try:
                yield sessionmaker(engine)
            finally:
                engine.dispose()
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))


def run_demo():
    batch = get_extractor("CSV").extract(ROOT / "scripts/samples/processing.csv")
    with disposable_database() as sessions:
        with sessions.begin() as session:
            source = DataSource(name="Synthetic billing", source_type=SourceType.CSV)
            for label, target in (
                ("bill_no", "invoice_number"),
                ("supplier", "vendor_name"),
                ("amt", "amount"),
                ("issued_on", "invoice_date"),
            ):
                source.schema_mappings.append(
                    SchemaMapping(
                        source_field=label,
                        target_field=target,
                        is_required=True,
                        transformation=Transformation.TRIM if label == "supplier" else None,
                    )
                )
            session.add(source)
            session.flush()
            source_id = source.id

        for label, expected in (("first", (1, 1, 4)), ("repeat", (0, 2, 4))):
            result = process_batch(source_id, batch, sessions)
            counts = (result.inserted_count, result.duplicate_count, result.rejected_count)
            codes = [issue.code for row in result.outcomes for issue in row.errors]
            print(
                f"{label} | received={result.received_count} inserted={counts[0]} "
                f"duplicates={counts[1]} rejected={counts[2]} | {', '.join(codes)}"
            )
            if counts != expected or codes != [
                "conflicting_duplicate",
                "conflicting_duplicate",
                "invalid_amount",
                "invalid_invoice_date",
            ]:
                raise RuntimeError("Unexpected demo outcomes")
        with sessions() as session:
            if session.scalar(select(func.count()).select_from(Invoice)) != 1:
                raise RuntimeError("Unexpected invoice count")
    print("Verified one stored invoice after two passes. Disposable database removed.")


if __name__ == "__main__":
    try:
        run_demo()
    except (Exception, SystemExit):
        print("Demo failed. Check loopback PostgreSQL, database creation rights and demo cleanup.")
        raise SystemExit(1) from None
