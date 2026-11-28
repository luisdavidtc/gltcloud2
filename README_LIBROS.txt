Libros contables — Diario General, Libro Mayor, Balance de Prueba

No requieren migrate (no hay modelos nuevos). Solo copiar archivos:

1. accounting/services_libros.py          (nuevo)
2. accounting/views.py                    (reemplazar)
3. accounting/urls.py                     (reemplazar)
4. templates/accounting/diario_general.html
5. templates/accounting/libro_mayor.html
6. templates/accounting/libro_mayor_cuenta.html
7. templates/accounting/balance_prueba.html
8. security/privilegios.py y patches/privilegios.py (opcional)

Luego:
  python manage.py check

Los libros leen en tiempo real solo asientos en estado CONTABILIZADO.
