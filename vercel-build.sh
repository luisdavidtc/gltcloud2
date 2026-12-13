#!/bin/sh
set -eu

case "${VERCEL_ENV:-}" in
    production)
        if [ "${DB_ENGINE:-}" != "postgresql" ] || [ -z "${DB_HOST:-}" ]; then
            echo "Production requires a configured PostgreSQL connection." >&2
            exit 1
        fi
        PGSSLMODE=require python manage.py migrate company --noinput
        PGSSLMODE=require python manage.py migrate accounting --noinput
        PGSSLMODE=require python manage.py migrate purchases --noinput
        PGSSLMODE=require python manage.py migrate accounts --noinput
        PGSSLMODE=require python manage.py migrate cashregister --noinput
        PGSSLMODE=require python manage.py migrate tenants --noinput
        PGSSLMODE=require python manage.py migrate inventory --noinput
        PGSSLMODE=require python manage.py migrate cotizaciones --noinput
        PGSSLMODE=require python manage.py migrate sales --noinput
        PGSSLMODE=require python manage.py migrate tienda --noinput
        ;;
    preview)
        if [ "${VERCEL_GIT_COMMIT_REF:-}" = "codex/gastronomia-glt" ]; then
            if [ "${DB_ENGINE:-}" != "postgresql" ] || [ "${DB_NAME:-}" != "glt_gastronomia_pruebas" ]; then
                echo "Gastronomia Preview requires the dedicated glt_gastronomia_pruebas PostgreSQL database." >&2
                exit 1
            fi
            case "${DB_HOST:-}" in
                ep-*-pooler.*.neon.tech)
                    DB_HOST=$(printf '%s\n' "$DB_HOST" | sed 's/-pooler\././')
                    export DB_HOST
                    ;;
                ep-*.neon.tech) ;;
                *) echo "Set DB_HOST to the direct Neon hostname of the Gastronomia test branch." >&2; exit 1 ;;
            esac
            PGSSLMODE=require python manage.py shell -c '
from django.core.management import call_command
from django.db import connection

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    if cursor.fetchone()[0] != "glt_gastronomia_pruebas":
        raise SystemExit("Refusing to migrate a database outside Gastronomia Preview.")
    cursor.execute("SELECT pg_advisory_lock(680421913)")
    try:
        call_command("migrate", interactive=False)
    finally:
        cursor.execute("SELECT pg_advisory_unlock(680421913)")
'
        fi
        ;;
    development)
        ;;
    *)
        echo "VERCEL_ENV must identify the deployment environment." >&2
        exit 1
        ;;
esac
