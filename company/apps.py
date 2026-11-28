from django.apps import AppConfig


class CompanyConfig(AppConfig):
    """Configuración de la app company (Configuración de Empresa)."""

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'company'
    verbose_name = 'Configuración de Empresa'

    def ready(self):
        # Al cerrar una sesión de caja (manual o automático) se acreditan
        # los saldos por método de pago; ver company.tesoreria.
        from django.db.models.signals import post_save

        from cashregister.models import CashSession

        from .tesoreria import acreditar_cierre_al_guardar

        post_save.connect(
            acreditar_cierre_al_guardar, sender=CashSession,
            dispatch_uid='company_tesoreria_acreditar_cierre',
        )
