#!/bin/sh
# Runs once when the Postgres volume is first created (docker-entrypoint-initdb.d).
# The database owner (POSTGRES_USER) is the migrator. Runtime roles get no BYPASSRLS.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
CREATE ROLE app_rw      LOGIN PASSWORD '${APP_DB_PASSWORD}'      NOBYPASSRLS;
CREATE ROLE platform_rw LOGIN PASSWORD '${PLATFORM_DB_PASSWORD}' NOBYPASSRLS;
CREATE ROLE lg_rw       LOGIN PASSWORD '${LG_DB_PASSWORD}'       NOBYPASSRLS;
CREATE ROLE auth_lookup NOLOGIN NOBYPASSRLS;
CREATE ROLE purger      NOLOGIN NOBYPASSRLS;
GRANT auth_lookup, purger, lg_rw TO "$POSTGRES_USER";
SQL
