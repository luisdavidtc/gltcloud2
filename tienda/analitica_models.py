"""Datos de navegación y carritos, separados de ventas e inventario."""

from django.db import models
from django.db.models import Q


class VisitaTienda(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='+')
    visitante = models.UUIDField()
    dia = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'dia', 'visitante'], name='tienda_visita_unica_dia'),
        ]


class CarritoMedido(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='+')
    visitante = models.UUIDField()
    importe = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    actualizado = models.DateTimeField(auto_now=True)
    pedido = models.OneToOneField('tienda.PedidoOnline', on_delete=models.CASCADE, null=True, related_name='carrito_medido')

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'visitante'], condition=Q(pedido__isnull=True), name='tienda_carrito_abierto_unico',
            ),
        ]
        indexes = [models.Index(fields=['empresa', 'actualizado'], name='tienda_carrito_fecha_idx')]
