"""
Comando: python manage.py seed_planes

Crea (o actualiza si ya existen) los 4 planes pedidos en la Fase 5:
Prueba gratuita, Básico, Profesional, Empresarial. Es idempotente
(usa update_or_create por `codigo`), así que se puede correr varias
veces sin duplicar filas ni pisar cambios manuales de precio hechos
desde el admin (solo actualiza nombre/duración de prueba, nunca el
precio, para no sobreescribir un ajuste comercial ya hecho a mano).

Todavía no hay cobros (Fase 5 lo deja explícito): `precio_mensual`
queda en 0 la primera vez que se crea cada plan; se edita luego desde
/admin/tenants/plan/ cuando se defina la tarifa real.
"""

from django.core.management.base import BaseCommand

from tenants.models import Plan


PLANES_BASE = [
    {'codigo': Plan.Codigo.PRUEBA, 'nombre_comercial': 'Prueba gratuita', 'duracion_prueba_dias': 15},
    {'codigo': Plan.Codigo.BASICO, 'nombre_comercial': 'Básico', 'duracion_prueba_dias': 0},
    {'codigo': Plan.Codigo.PROFESIONAL, 'nombre_comercial': 'Profesional', 'duracion_prueba_dias': 0},
    {'codigo': Plan.Codigo.EMPRESARIAL, 'nombre_comercial': 'Empresarial', 'duracion_prueba_dias': 0},
]


class Command(BaseCommand):
    help = 'Crea o actualiza los 4 planes base del SaaS (sin definir precios de cobro).'

    def handle(self, *args, **options):
        for datos in PLANES_BASE:
            plan, creado = Plan.objects.update_or_create(
                codigo=datos['codigo'],
                defaults={
                    'nombre_comercial': datos['nombre_comercial'],
                    'duracion_prueba_dias': datos['duracion_prueba_dias'],
                },
            )
            accion = 'creado' if creado else 'ya existía (actualizado)'
            self.stdout.write(self.style.SUCCESS(f'Plan "{plan}" {accion}.'))
