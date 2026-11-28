# Generated manually for Fase 2FA/TOTP (RFC 6238) — ver CAMBIOS_2FA_TOTP.md

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('accounts', '0004_backfill_empresa'),
    ]

    operations = [
        migrations.AddField(
            model_name='customuser',
            name='two_factor_enabled',
            field=models.BooleanField(default=False, verbose_name='Autenticación en dos pasos activa'),
        ),
        migrations.AddField(
            model_name='customuser',
            name='two_factor_secret',
            field=models.CharField(blank=True, max_length=255, verbose_name='Secreto TOTP (cifrado)'),
        ),
        migrations.AddField(
            model_name='customuser',
            name='two_factor_confirmed_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Confirmado el'),
        ),
        migrations.AddField(
            model_name='customuser',
            name='two_factor_recovery_codes',
            field=models.JSONField(blank=True, default=list, verbose_name='Códigos de recuperación'),
        ),
        migrations.AddField(
            model_name='customuser',
            name='last_totp_login',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Último inicio de sesión con 2FA'),
        ),
        migrations.AddField(
            model_name='customuser',
            name='failed_totp_attempts',
            field=models.PositiveSmallIntegerField(default=0, verbose_name='Intentos fallidos de 2FA'),
        ),
        migrations.AddField(
            model_name='customuser',
            name='locked_until',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Bloqueado hasta'),
        ),
        migrations.CreateModel(
            name='TwoFactorAuditLog',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('usuario_username', models.CharField(blank=True, max_length=150, verbose_name='Usuario (snapshot)')),
                ('evento', models.CharField(choices=[
                    ('activado', '2FA activado'),
                    ('desactivado', '2FA desactivado'),
                    ('secreto_regenerado', 'Secreto regenerado'),
                    ('login_exitoso', 'Inicio de sesión validado'),
                    ('login_fallido', 'Código incorrecto'),
                    ('recuperacion_usada', 'Código de recuperación usado'),
                    ('bloqueado', 'Bloqueado por intentos fallidos'),
                ], max_length=25, verbose_name='Evento')),
                ('ip', models.GenericIPAddressField(blank=True, null=True, verbose_name='IP')),
                ('navegador', models.CharField(blank=True, max_length=255, verbose_name='Navegador')),
                ('creado_en', models.DateTimeField(auto_now_add=True, verbose_name='Fecha y hora')),
                ('usuario', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='totp_logs', to=settings.AUTH_USER_MODEL, verbose_name='Usuario',
                )),
            ],
            options={
                'verbose_name': 'Registro de auditoría 2FA',
                'verbose_name_plural': 'Auditoría 2FA',
                'ordering': ['-creado_en'],
            },
        ),
    ]
