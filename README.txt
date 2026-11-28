Estados financieros y cartera — sin migraciones nuevas.

Copiar sobre el proyecto:
- accounting/services_estados.py (nuevo)
- accounting/views.py, urls.py (reemplazar)
- templates/accounting/balance_general.html, estado_resultados.html,
  cuentas_por_cobrar.html, cuentas_por_pagar.html
- security/privilegios.py y patches/privilegios.py (opcional)

python manage.py check
