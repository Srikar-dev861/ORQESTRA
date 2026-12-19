from alembic import context
from sqlalchemy import create_engine

from app.core.config import get_settings

url = get_settings().database_url_migrator


def run() -> None:
    engine = create_engine(url)
    with engine.connect() as conn:
        context.configure(connection=conn, version_table_schema="public")
        with context.begin_transaction():
            context.run_migrations()


run()
