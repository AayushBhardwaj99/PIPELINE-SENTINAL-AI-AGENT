from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.db.base import Base
from app.models import DataSource  # noqa: F401 - register the mapping on Base.metadata

config = context.config
url = config.attributes.get("database_url") or get_settings().db_url


def run_migrations() -> None:
    if context.is_offline_mode():
        context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    except OperationalError:
        raise SystemExit("Migration failed. Check PostgreSQL connectivity and settings.") from None
    finally:
        engine.dispose()


run_migrations()
