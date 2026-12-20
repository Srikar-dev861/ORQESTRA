"""Per-tenant worker concurrency quota; checkpoint retention for finished runs."""
from pathlib import Path

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    sql = (Path(__file__).parent / "0002_quotas_retention.sql").read_text()
    op.get_bind().connection.dbapi_connection.cursor().execute(sql)  # no param parsing


def downgrade() -> None:
    op.get_bind().exec_driver_sql("DROP FUNCTION IF EXISTS app.expired_threads(text[], int); "
                                  "ALTER TABLE app.tenants DROP COLUMN IF EXISTS max_concurrent_runs;")
