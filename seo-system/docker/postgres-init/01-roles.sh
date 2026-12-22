#!/bin/bash
# First start only: two login roles (D-008). The migrator owns the database and bypasses RLS;
# the app role does not, and RLS is forced on every table by the migrations.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v mig_pw="$SEO_MIGRATOR_PASSWORD" -v app_pw="$SEO_APP_PASSWORD" <<'SQL'
create role seo_migrator login bypassrls password :'mig_pw';
create role seo_app login nobypassrls password :'app_pw';
create database seo owner seo_migrator;
revoke all on database seo from public;
grant connect on database seo to seo_app;
SQL
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname seo -c "alter schema public owner to seo_migrator;"
