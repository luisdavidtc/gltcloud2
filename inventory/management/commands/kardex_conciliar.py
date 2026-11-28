"""Concilia el Kardex con el inventario real.

Por defecto SOLO MUESTRA qué productos tienen descuadre o existencias sin
historial. Con --aplicar inserta, por cada uno, un movimiento "saldo inicial /
conciliación" (nunca modifica ni borra movimientos existentes y no cambia el
stock ni las bodegas).

    python manage.py kardex_conciliar                    # simulación, todas las empresas
    python manage.py kardex_conciliar --empresa 1        # simulación de una empresa
    python manage.py kardex_conciliar --empresa 1 --aplicar
"""

from django.core.management.base import BaseCommand, CommandError

from inventory import kardex
from tenants.models import Empresa


class Command(BaseCommand):
    help = 'Muestra (o aplica con --aplicar) la conciliación del Kardex con el inventario real.'

    def add_arguments(self, parser):
        parser.add_argument('--empresa', type=int, help='ID de la empresa/sucursal (por defecto, todas).')
        parser.add_argument('--aplicar', action='store_true', help='Inserta los movimientos de conciliación.')

    def handle(self, *args, **opts):
        empresas = Empresa.objects.all()
        if opts['empresa']:
            empresas = empresas.filter(pk=opts['empresa'])
            if not empresas.exists():
                raise CommandError(f'No existe la empresa {opts["empresa"]}.')
        total = 0
        for e in empresas.order_by('pk'):
            pendientes = kardex.conciliar_empresa(e, usuario=None, aplicar=opts['aplicar'])
            for producto, c in pendientes:
                self.stdout.write(
                    f'[{e.pk}] {producto.codigo} {producto.nombre}: kardex {c["unidades_kardex"]} u / real '
                    f'{c["unidades_real"]} u ({c["estado"]})')
            total += len(pendientes)
        self.stdout.write(self.style.SUCCESS(
            f'{total} producto(s) {"conciliado(s)" if opts["aplicar"] else "por conciliar (simulación; use --aplicar)"}.'))
