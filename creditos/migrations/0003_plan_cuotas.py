"""Plan de cuotas, mora y bitácora de movimientos del crédito.

Migración 100 % aditiva: todos los campos nuevos de `Credito` y
`AbonoCredito` tienen valor por defecto, así que los créditos y abonos
existentes quedan intactos (0 cuotas = crédito simple de un solo
vencimiento, exactamente como funcionaba hasta hoy). Las dos tablas nuevas
nacen vacías.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("creditos", "0002_abono_trazabilidad"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="credito",
            name="numero_cuotas",
            field=models.PositiveSmallIntegerField(default=0, verbose_name="Número de cuotas"),
        ),
        migrations.AddField(
            model_name="credito",
            name="periodicidad",
            field=models.CharField(
                blank=True,
                choices=[("semanal", "Semanal"), ("quincenal", "Quincenal"), ("mensual", "Mensual")],
                max_length=10,
                verbose_name="Periodicidad",
            ),
        ),
        migrations.AddField(
            model_name="credito",
            name="monto_financiado",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Capital sobre el que se armó el plan de cuotas (saldo al momento de financiar).",
                max_digits=14,
                null=True,
                verbose_name="Monto financiado",
            ),
        ),
        migrations.AddField(
            model_name="credito",
            name="tasa_interes",
            field=models.DecimalField(decimal_places=3, default=0, max_digits=6, verbose_name="Interés (% mensual)"),
        ),
        migrations.AddField(
            model_name="credito",
            name="tasa_mora",
            field=models.DecimalField(decimal_places=3, default=0, max_digits=6, verbose_name="Mora (% mensual)"),
        ),
        migrations.AddField(
            model_name="credito",
            name="dias_gracia",
            field=models.PositiveSmallIntegerField(default=0, verbose_name="Días de gracia"),
        ),
        migrations.AddField(
            model_name="credito",
            name="fecha_primera_cuota",
            field=models.DateField(blank=True, null=True, verbose_name="Primera cuota"),
        ),
        migrations.AddField(
            model_name="credito",
            name="abonado_previo_plan",
            field=models.DecimalField(
                decimal_places=2,
                default=0,
                help_text="Lo ya pagado (abono inicial + abonos) cuando se armó el plan; lo pagado de las cuotas es "
                "el total abonado menos esto.",
                max_digits=14,
                verbose_name="Abonado antes del plan",
            ),
        ),
        migrations.AddField(
            model_name="credito",
            name="interes_total",
            field=models.DecimalField(
                decimal_places=2,
                default=0,
                help_text="Interés de financiación + mora liquidada. Se suma al saldo pendiente.",
                max_digits=14,
                verbose_name="Intereses y mora cargados",
            ),
        ),
        migrations.AddField(
            model_name="abonocredito",
            name="tipo",
            field=models.CharField(
                choices=[("abono", "Abono"), ("cuota", "Pago de cuota")],
                default="abono",
                max_length=10,
                verbose_name="Tipo de pago",
            ),
        ),
        migrations.CreateModel(
            name="CuotaCredito",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("numero", models.PositiveSmallIntegerField(verbose_name="N.º")),
                ("fecha_vencimiento", models.DateField(db_index=True, verbose_name="Vence")),
                ("capital", models.DecimalField(decimal_places=2, max_digits=14, verbose_name="Capital")),
                ("interes", models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name="Interés")),
                (
                    "valor_cuota",
                    models.DecimalField(decimal_places=2, max_digits=14, verbose_name="Valor de la cuota"),
                ),
                (
                    "saldo_capital",
                    models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name="Capital restante"),
                ),
                (
                    "mora_cobrada",
                    models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name="Mora liquidada"),
                ),
                (
                    "mora_liquidada_hasta",
                    models.DateField(blank=True, null=True, verbose_name="Mora liquidada hasta"),
                ),
                ("valor_pagado", models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name="Pagado")),
                ("fecha_pago", models.DateField(blank=True, null=True, verbose_name="Fecha de pago completo")),
                (
                    "credito",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="cuotas", to="creditos.credito"
                    ),
                ),
            ],
            options={
                "verbose_name": "Cuota de crédito",
                "verbose_name_plural": "Cuotas de crédito",
                "ordering": ["credito_id", "numero"],
            },
        ),
        migrations.AddConstraint(
            model_name="cuotacredito",
            constraint=models.UniqueConstraint(fields=("credito", "numero"), name="unica_cuota_por_credito_numero"),
        ),
        migrations.CreateModel(
            name="MovimientoCredito",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "tipo",
                    models.CharField(
                        choices=[
                            ("creacion", "Crédito registrado"),
                            ("plan", "Plan de cuotas"),
                            ("mora", "Mora liquidada"),
                            ("anulacion", "Crédito anulado"),
                        ],
                        max_length=12,
                        verbose_name="Tipo",
                    ),
                ),
                ("valor", models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name="Valor")),
                (
                    "saldo_posterior",
                    models.DecimalField(
                        blank=True, decimal_places=2, max_digits=14, null=True, verbose_name="Saldo posterior"
                    ),
                ),
                ("detalle", models.CharField(blank=True, max_length=255, verbose_name="Detalle")),
                ("fecha", models.DateTimeField(auto_now_add=True, verbose_name="Fecha")),
                (
                    "credito",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="movimientos", to="creditos.credito"
                    ),
                ),
                (
                    "usuario",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movimientos_credito",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Movimiento de crédito",
                "verbose_name_plural": "Movimientos de crédito",
                "ordering": ["fecha", "id"],
            },
        ),
    ]
