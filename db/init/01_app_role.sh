#!/bin/bash
# Runs once when the database is first created.
# The app connects as "route_app": a normal (non-admin) login, so PostgreSQL
# row-level security applies to it and each business only sees its own rows.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-SQL
  CREATE ROLE route_app LOGIN PASSWORD '${APP_DB_PASSWORD}' NOSUPERUSER NOBYPASSRLS;
  GRANT CONNECT ON DATABASE ${POSTGRES_DB} TO route_app;
  GRANT USAGE ON SCHEMA public TO route_app;
  ALTER DEFAULT PRIVILEGES FOR ROLE ${POSTGRES_USER} IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO route_app;
SQL
