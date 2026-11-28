"""
Configuración de la app `core`: utilidades compartidas entre los módulos
nuevos del ERP (Proveedores, Compras, Cotizaciones y los que sigan).

No define pantallas propias; solo funciones/decoradores reutilizables:
- history.py     -> historial de cambios con IP (sobre django-simple-history)
- excel.py       -> exportar listados a .xlsx
- pdf.py         -> generar documentos PDF con reportlab
- whatsapp.py    -> enlaces wa.me
- permissions.py -> decorador de permisos nativos de Django
"""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'
    verbose_name = 'Utilidades compartidas'

    def ready(self):
        # Conecta la señal que agrega la IP al historial de cambios
        # (ver core/history.py). Se importa aquí, no a nivel de módulo,
        # siguiendo la práctica recomendada por Django para señales.
        from . import history  # noqa: F401
