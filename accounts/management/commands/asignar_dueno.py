"""python manage.py asignar_dueno <usuario> [--quitar]

Marca (o desmarca con --quitar) a un administrador como Dueño de su empresa.
El Dueño tiene acceso total y es el único que edita Roles y privilegios."""

from django.core.management.base import BaseCommand, CommandError

from accounts.models import CustomUser


class Command(BaseCommand):
    help = 'Marca a un usuario administrador como Dueño de su empresa.'

    def add_arguments(self, parser):
        parser.add_argument('username')
        parser.add_argument('--quitar', action='store_true', help='Quita la marca de Dueño.')

    def handle(self, *args, **opts):
        try:
            usuario = CustomUser.objects.get(username=opts['username'])
        except CustomUser.DoesNotExist:
            raise CommandError(f"No existe el usuario '{opts['username']}'.")
        if not opts['quitar'] and usuario.role != CustomUser.Roles.ADMIN:
            raise CommandError('Solo un usuario con rol Administrador puede ser Dueño.')
        usuario.es_dueno = not opts['quitar']
        usuario.save(update_fields=['es_dueno'])
        self.stdout.write(self.style.SUCCESS(
            f"{usuario.username}: {'es Dueño' if usuario.es_dueno else 'ya no es Dueño'}."))
