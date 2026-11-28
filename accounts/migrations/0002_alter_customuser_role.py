from django.db import migrations, models


class Migration(migrations.Migration):
    """Fase B del plan GLT ERP Cloud: agrega 5 roles nuevos
    (gerente, compras, cajero, inventario, contador) a los choices de
    `CustomUser.role`. Cambiar los `choices` de un CharField es una
    migración de solo metadatos (no altera la columna en la base de
    datos, que ya era `varchar`): no requiere backfill y no puede
    perder ni invalidar ningún dato existente — los usuarios con rol
    `admin`/`vendedor`/`tecnico` siguen exactamente igual."""

    dependencies = [
        ('accounts', '0001_initial'),
    ]

    operations = [
        migrations.AlterField(
            model_name='customuser',
            name='role',
            field=models.CharField(
                choices=[
                    ('admin', 'Administrador'), ('vendedor', 'Vendedor'), ('tecnico', 'Técnico'),
                    ('gerente', 'Gerente'), ('compras', 'Compras'), ('cajero', 'Cajero'),
                    ('inventario', 'Inventario'), ('contador', 'Contador'),
                ],
                default='vendedor', max_length=20, verbose_name='Rol',
            ),
        ),
    ]
