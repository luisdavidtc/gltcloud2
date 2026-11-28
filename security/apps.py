import logging

from django.apps import AppConfig

logger = logging.getLogger('security.otp_email')


class SecurityConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'security'
    verbose_name = 'Seguridad'

    def ready(self):
        """Avisa fuerte y claro en los logs del servidor, al arrancar,
        si el envío de OTP por correo va a usar el backend de consola
        en vez de SMTP real — para que "el correo nunca llega" nunca
        más sea un misterio silencioso (ver security/services.py y
        CAMBIOS_OTP_EMAIL.md). No cambia nada del comportamiento, solo
        hace visible una condición que antes no dejaba ningún rastro.
        """
        from django.conf import settings

        if settings.EMAIL_BACKEND == 'django.core.mail.backends.console.EmailBackend':
            logger.warning(
                'security: EMAIL_HOST no está configurado (o .env no existe) — '
                'el sistema está usando el backend de CONSOLA para el correo. '
                'Los códigos OTP se seguirán generando y "enviando" en la base '
                'de datos, pero NINGÚN correo real sale del servidor: solo se '
                'imprime en la consola/log del proceso. Configura EMAIL_HOST, '
                'EMAIL_PORT, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD y '
                'DEFAULT_FROM_EMAIL en el .env (ver .env.example) para que los '
                'usuarios reciban el código de verdad.'
            )
