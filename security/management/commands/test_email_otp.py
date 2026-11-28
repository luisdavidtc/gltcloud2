"""
Comando: python manage.py test_email_otp destinatario@ejemplo.com

Diagnóstico directo del envío de correo del OTP, sin pasar por todo el
flujo de login + módulo protegido + modal. Muestra la configuración de
correo que Django está usando de verdad en este momento (no la que
"debería" estar en el .env, sino la que efectivamente cargó) y, si el
envío falla, el error real del servidor SMTP (o del socket/DNS), sin
que `fail_silently` lo esconda — al contrario que el envío real del
OTP, este comando siempre usa `fail_silently=False`.
"""

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Envía un correo de prueba con la configuración SMTP actual y muestra el error real si falla.'

    def add_arguments(self, parser):
        parser.add_argument('destinatario', help='Correo al que se enviará el mensaje de prueba.')

    def handle(self, *args, **options):
        destinatario = options['destinatario']

        self.stdout.write(self.style.MIGRATE_HEADING('Configuración de correo actual:'))
        self.stdout.write(f'  EMAIL_BACKEND       = {settings.EMAIL_BACKEND}')
        self.stdout.write(f'  EMAIL_HOST          = {settings.EMAIL_HOST!r}')
        self.stdout.write(f'  EMAIL_PORT          = {settings.EMAIL_PORT}')
        self.stdout.write(f'  EMAIL_HOST_USER     = {settings.EMAIL_HOST_USER!r}')
        self.stdout.write(f'  EMAIL_HOST_PASSWORD = {"(vacío)" if not settings.EMAIL_HOST_PASSWORD else "(configurado, " + str(len(settings.EMAIL_HOST_PASSWORD)) + " caracteres)"}')
        self.stdout.write(f'  EMAIL_USE_TLS       = {settings.EMAIL_USE_TLS}')
        self.stdout.write(f'  DEFAULT_FROM_EMAIL  = {settings.DEFAULT_FROM_EMAIL!r}')

        if settings.EMAIL_BACKEND == 'django.core.mail.backends.console.EmailBackend':
            self.stdout.write(self.style.WARNING(
                '\nEMAIL_HOST está vacío: Django está usando el backend de '
                'CONSOLA. Esto NUNCA envía un correo real, solo lo imprime '
                'aquí abajo. Configura EMAIL_HOST en el .env para probar el '
                'envío real.\n'
            ))

        self.stdout.write(f'\nEnviando correo de prueba a {destinatario}...')
        try:
            enviados = send_mail(
                subject='Prueba de configuración SMTP - GLT Cloud',
                message='Este es un correo de prueba del comando test_email_otp.',
                from_email=None,
                recipient_list=[destinatario],
                fail_silently=False,
            )
        except Exception as error:
            self.stdout.write(self.style.ERROR(
                f'\nFALLÓ el envío. Error real: {type(error).__module__}.{type(error).__name__}: {error}'
            ))
            raise CommandError('El envío de correo falló (ver el error real arriba).') from error

        self.stdout.write(self.style.SUCCESS(
            f'\nsend_mail() reportó {enviados} mensaje(s) enviado(s) sin excepción.'
        ))
