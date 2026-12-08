from django.db import models


class GuiaEnvio(models.Model):
    pedido = models.ForeignKey('tienda.PedidoOnline', on_delete=models.CASCADE, related_name='guias_envio')
    datos = models.JSONField(default=dict)
    nombre_archivo = models.CharField(max_length=180, blank=True)
    contenido_archivo = models.BinaryField(null=True, editable=False)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-id',)

    def __str__(self):
        return self.datos.get('numero') or f'Guía {self.pk}'
