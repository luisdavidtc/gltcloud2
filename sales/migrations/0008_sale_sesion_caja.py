import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Agrega `sesion_caja` como FK opcional de `Sale` a `CashSession`.

    Corrige que el sistema permitía registrar ventas sin caja abierta
    (ver requisito del negocio: "Antes de crear cualquier venta,
    verificar que el usuario tenga una CashSession abierta"). No
    modifica ninguna venta existente — todas quedan con
    `sesion_caja=NULL` (no hay forma confiable de reconstruir
    retroactivamente qué sesión correspondía a cada una); de aquí en
    adelante, `sales.views.sale_create` y
    `repairs.models.RepairOrder.facturar` exigen una caja abierta y
    asignan este campo siempre, así que se queda nullable solo por
    compatibilidad con el historial, no porque vaya a quedar vacío en
    ventas nuevas.
    """

    dependencies = [
        ('sales', '0007_empresa_required'),
        ('cashregister', '0006_empresa_required'),
    ]

    operations = [
        migrations.AddField(
            model_name='sale',
            name='sesion_caja',
            field=models.ForeignKey(
                null=True, blank=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='ventas_registradas', to='cashregister.cashsession',
                verbose_name='Sesión de caja',
                help_text=(
                    'Sesión de caja abierta a la que quedó asociada esta venta al '
                    'crearse (ver sales.views.sale_create y '
                    'repairs.models.RepairOrder.facturar, que la exigen siempre). '
                    'Nula únicamente en ventas creadas antes de esta regla.'
                ),
            ),
        ),
    ]
