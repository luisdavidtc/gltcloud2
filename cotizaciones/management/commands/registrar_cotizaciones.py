from django.core.management.base import BaseCommand
from platform_admin.models import Modulo
class Command(BaseCommand):
    help = 'Registra Cotizaciones en el catálogo sin activar ninguna empresa.'
    def handle(self, *args, **options):
        Modulo.objects.get_or_create(codigo='cotizaciones', defaults={
            'nombre':'Cotizaciones', 'icono':'bi-file-earmark-text', 'orden':35})
        self.stdout.write(self.style.SUCCESS('Catálogo listo. Actívalo desde el Superadministrador.'))
