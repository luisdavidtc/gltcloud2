from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from inventory.models import TipoIVA


class PerfilContableInventario(models.Model):
    """Configuración de una empresa para una categoría o un producto de su catálogo."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE)
    categoria = models.ForeignKey('inventory.Category', null=True, blank=True, on_delete=models.CASCADE)
    producto = models.ForeignKey('inventory.Product', null=True, blank=True, on_delete=models.CASCADE)
    cuenta_interna = models.CharField(max_length=80, blank=True)
    ingresos = models.ForeignKey('accounting.CuentaContable', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    inventario = models.ForeignKey('accounting.CuentaContable', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    costo_venta = models.ForeignKey('accounting.CuentaContable', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    devoluciones = models.ForeignKey('accounting.CuentaContable', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    tipo_iva = models.CharField(max_length=15, choices=TipoIVA.choices, blank=True)
    tarifa_iva = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True,
                                    validators=[MinValueValidator(0), MaxValueValidator(100)])
    retefuente = models.ForeignKey('accounting.ImpuestoContable', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    reteiva = models.ForeignKey('accounting.ImpuestoContable', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    reteica = models.ForeignKey('accounting.ImpuestoContable', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    excluir_retefuente = models.BooleanField(default=False)
    excluir_reteiva = models.BooleanField(default=False)
    excluir_reteica = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(categoria__isnull=False, producto__isnull=True) | Q(categoria__isnull=True, producto__isnull=False),
                name='perfil_contable_un_objetivo',
            ),
            models.UniqueConstraint(fields=['empresa', 'categoria'], name='perfil_contable_empresa_categoria'),
            models.UniqueConstraint(fields=['empresa', 'producto'], name='perfil_contable_empresa_producto'),
        ]
