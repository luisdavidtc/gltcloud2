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
        PGSSLMODE=require python manage.py migrate platform_admin --noinput
        PGSSLMODE=require python manage.py migrate gastronomia --noinput
        ;;
    preview|development)
        ;;
    *)
        echo "VERCEL_ENV must identify the deployment environment." >&2
        exit 1
        ;;
esac
