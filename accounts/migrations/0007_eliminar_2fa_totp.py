from django.db import migrations


class Migration(migrations.Migration):
    """Elimina el segundo factor de autenticación (2FA) por TOTP.

    Quita los campos `two_factor_*` / `last_totp_login` /
    `failed_totp_attempts` / `locked_until` de `CustomUser` (agregados en
    `0005_two_factor_auth`) y borra el modelo `TwoFactorAuditLog`
    completo. El login vuelve a ser un solo paso (usuario + contraseña),
    ver `accounts/views.py`.
    """

    dependencies = [
        ('accounts', '0006_customuser_debe_cambiar_password_and_more'),
    ]

    operations = [
        migrations.RemoveField(model_name='customuser', name='two_factor_enabled'),
        migrations.RemoveField(model_name='customuser', name='two_factor_secret'),
        migrations.RemoveField(model_name='customuser', name='two_factor_confirmed_at'),
        migrations.RemoveField(model_name='customuser', name='two_factor_recovery_codes'),
        migrations.RemoveField(model_name='customuser', name='last_totp_login'),
        migrations.RemoveField(model_name='customuser', name='failed_totp_attempts'),
        migrations.RemoveField(model_name='customuser', name='locked_until'),
        migrations.DeleteModel(name='TwoFactorAuditLog'),
    ]
