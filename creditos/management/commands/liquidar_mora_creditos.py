"""Liquida la mora causada de los créditos con cuotas vencidas.

Uso (programar a diario, p. ej. con cron):  python manage.py liquidar_mora_creditos
Opcional: --empresa <id> para una sola empresa.
Es idempotente: ejecutarlo dos veces el mismo día no cobra mora doble.
"""
from django.core.management.base import BaseCommand

from creditos import services
from tenants.models import Empresa


class Command(BaseCommand):
    help = 'Liquida la mora causada de los créditos con cuotas vencidas (todas las empresas o una).'

    def add_arguments(self, parser):
        parser.add_argument('--empresa', type=int, default=None, help='ID de una empresa específica.')

    def handle(self, *args, **opciones):
        empresas = Empresa.objects.all()
        if opciones['empresa']:
            empresas = empresas.filter(pk=opciones['empresa'])
        for empresa in empresas:
            afectados, total = services.liquidar_mora_empresa(empresa)
            if afectados:
                self.stdout.write(f'{empresa}: {afectados} crédito(s), mora ${total:,.2f}')
        self.stdout.write(self.style.SUCCESS('Mora liquidada.'))
