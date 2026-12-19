"""Initial schema: tables, roles' grants, RLS policies, definer functions."""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    sql = (Path(__file__).parent / "0001_initial.sql").read_text()
    op.get_bind().connection.dbapi_connection.cursor().execute(sql)  # no param parsing


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP SCHEMA IF EXISTS app CASCADE; DROP SCHEMA IF EXISTS lg CASCADE;")
