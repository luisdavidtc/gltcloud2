from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from cashregister.daily import fecha_operacion
from core.modulos import empresa_tiene_modulo
from tenants.models import Empresa

from ...models import Depreciacion
from ...services import aprobar, preparar_pendientes, validar_responsable


class Command(BaseCommand):
    help = 'Prepara depreciaciones y, si se indica un usuario, contabiliza las categorías automáticas.'

    def add_arguments(self, parser):
        parser.add_argument('--empresa', type=int, required=True)
        parser.add_argument('--usuario', help='Usuario administrador o contador para contabilizar categorías automáticas.')

    def handle(self, *args, empresa, usuario, **options):
        empresa = Empresa.objects.filter(pk=empresa).first()
        if not empresa or not empresa_tiene_modulo(empresa, 'contabilidad'):
            raise CommandError('La empresa debe existir y tener Contabilidad activa.')
        if usuario:
            usuario = get_user_model().objects.filter(username=usuario).first()
            if not usuario or usuario.rol_en(empresa) not in ('admin', 'contador'):
                raise CommandError('Indica un administrador o contador de la empresa.')
            try:
                validar_responsable(empresa, usuario)
            except ValueError as error:
                raise CommandError(str(error)) from error
        fecha = fecha_operacion(empresa)
        cantidad = preparar_pendientes(empresa, fecha)
        contabilizadas = 0
        errores = 0
        if usuario:
            propuestas = Depreciacion.objects.filter(
                activo__empresa=empresa, activo__categoria__contabilizar_automaticamente=True,
                activo__fecha_baja__isnull=True, activo__compra_anulada=False, asiento__isnull=True, fecha__lte=fecha,
            ).order_by('activo_id', 'fecha')
            for propuesta in list(propuestas):
                try:
                    aprobar(empresa, usuario, propuesta.activo_id, propuesta.pk, automatica=True)
                except ValueError as error:
                    errores += 1
                    self.stderr.write(f'Propuesta {propuesta.pk}: {error}')
                else:
                    contabilizadas += 1
        self.stdout.write(self.style.SUCCESS(f'Propuestas preparadas: {cantidad}. Contabilizadas: {contabilizadas}.'))
        if errores:
            raise CommandError(f'{errores} propuestas requieren revisión.')
