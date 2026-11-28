# Fragmento de sales/models.py — modelos NotaVenta y relacionados
# NO reemplazar models.py completo; fusionar si falta.

class NotaVenta(models.Model):
    """Nota crédito (devolución o rebaja) o nota débito (cargo adicional) de una
    venta. Documento de solo inserción: no se edita ni se borra; si hubo un
    error se corrige con otra nota. La factura original nunca se modifica."""

    class Tipo(models.TextChoices):
        CREDITO = 'credito', 'Nota crédito'
        DEBITO = 'debito', 'Nota débito'

    class Motivo(models.TextChoices):
        DEVOLUCION = 'devolucion', 'Devolución de producto'
        CAMBIO = 'cambio', 'Cambio de producto'
        AJUSTE_PRECIO = 'ajuste_precio', 'Ajuste de precio'
        ERROR_FACTURACION = 'error_facturacion', 'Error de facturación'
        INTERESES = 'intereses', 'Intereses / cargos adicionales'
        OTRO = 'otro', 'Otro'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='notas_venta')
    venta = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='notas')
    tipo = models.CharField('Tipo', max_length=8, choices=Tipo.choices)
    consecutivo = models.PositiveIntegerField('Consecutivo')
    motivo = models.CharField('Motivo', max_length=20, choices=Motivo.choices)
    detalle = models.TextField('Detalle', blank=True)
    valor = models.DecimalField('Valor', max_digits=14, decimal_places=2)
    valor_a_cartera = models.DecimalField(
        'Valor aplicado a la cartera (crédito)', max_digits=14, decimal_places=2, default=0)
    metodo_pago = models.ForeignKey(
        'company.PaymentMethod', on_delete=models.PROTECT, null=True, blank=True, related_name='notas_venta',
        verbose_name='Método de reembolso / cobro')
    reingresa_stock = models.BooleanField('Reingresa al inventario', default=False)
    sesion_caja = models.ForeignKey(
        'cashregister.CashSession', on_delete=models.PROTECT, null=True, blank=True, related_name='notas_venta')
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='notas_venta')
    token = models.CharField('Token anti-duplicado', max_length=40, blank=True, null=True)
    fecha = models.DateTimeField('Fecha', auto_now_add=True)

    class Meta:
        verbose_name = 'Nota de venta'
        verbose_name_plural = 'Notas de venta'
        ordering = ['-fecha', '-id']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'tipo', 'consecutivo'], name='unica_nota_por_empresa_tipo_consecutivo'),
            models.UniqueConstraint(fields=['empresa', 'token'], condition=models.Q(token__isnull=False),
                                    name='unica_nota_por_token'),
        ]

    @property
    def numero(self):
        return f"{'NC' if self.tipo == self.Tipo.CREDITO else 'ND'}-{self.consecutivo:06d}"

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise RegistroVentaInmutableError('Las notas de venta no se pueden modificar.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RegistroVentaInmutableError('Las notas de venta no se pueden eliminar.')

    def __str__(self):
        return f'{self.numero} · {self.venta_id}'


class NotaVentaItem(models.Model):
    """Línea devuelta de una nota crédito (cantidad y valor reconocido)."""

    nota = models.ForeignKey(NotaVenta, on_delete=models.PROTECT, related_name='items')
    item_venta = models.ForeignKey(SaleItem, on_delete=models.PROTECT, related_name='devoluciones')
    producto = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='+')
    cantidad = models.PositiveIntegerField('Cantidad')
    valor_unitario = models.DecimalField('Valor unitario', max_digits=14, decimal_places=2)
    subtotal = models.DecimalField('Subtotal', max_digits=14, decimal_places=2)

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise RegistroVentaInmutableError('Las notas de venta no se pueden modificar.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RegistroVentaInmutableError('Las notas de venta no se pueden eliminar.')

