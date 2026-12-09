from django.db import models


class GuiaEnvio(models.Model):
    pedido = models.ForeignKey('tienda.PedidoOnline', on_delete=models.CASCADE, related_name='guias_envio')
    interna = models.BooleanField(default=False, editable=False)
    codigo_interno = models.CharField(max_length=12, null=True, blank=True, unique=True, editable=False)
    datos = models.JSONField(default=dict)
    nombre_archivo = models.CharField(max_length=180, blank=True)
    contenido_archivo = models.BinaryField(null=True, editable=False)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-id',)
        constraints = [
            models.UniqueConstraint(fields=['pedido'], condition=models.Q(interna=True), name='tienda_guia_interna_unica'),
        ]

    @property
    def numero(self):
        if self.interna:
            return self.codigo_interno or f'GUIA-{self.pk:08d}'
        return self.datos.get('numero', '')

    def __str__(self):
        return self.numero or f'Guía {self.pk}'
