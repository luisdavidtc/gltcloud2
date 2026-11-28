# Merge de ramas de migraciones en accounting.
#
# Había dos hojas en el grafo:
#   - 0002_asientos_comprobantes_conciliacion  (asientos, comprobantes, conciliación)
#   - 0002_historicalcuentacontable_and_more  (tablas de historial de simple_history)
#
# Esta migración solo unifica el grafo; no altera el esquema.

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0002_asientos_comprobantes_conciliacion"),
        ("accounting", "0002_historicalcuentacontable_and_more"),
    ]

    operations = []
