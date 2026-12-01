from uuid import uuid4

from django.conf import settings
from django.db import models


class BorradorProductoIA(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    fecha = models.DateTimeField(auto_now_add=True)
    contexto = models.CharField(max_length=600, blank=True)
    titulo = models.CharField(max_length=150, blank=True)
    descripcion_corta = models.CharField(max_length=260, blank=True)
    descripcion_larga = models.TextField(blank=True)
    categoria = models.ForeignKey('inventory.Category', on_delete=models.SET_NULL, null=True, blank=True)
    guardado = models.BooleanField(default=False)

    class Meta:
        app_label = 'inventory'
        indexes = [models.Index(fields=['empresa', 'usuario', '-fecha'])]


class FotoProductoIA(models.Model):
    borrador = models.ForeignKey(BorradorProductoIA, on_delete=models.CASCADE, related_name='fotos')
    clave = models.CharField(max_length=12)
    mime = models.CharField(max_length=24, blank=True)
    datos = models.BinaryField(default=bytes)
    tamano = models.PositiveIntegerField(default=0)
    lista = models.BooleanField(default=False)

    class Meta:
        app_label = 'inventory'
        constraints = [models.UniqueConstraint(fields=['borrador', 'clave'], name='inventory_ia_foto_clave')]


class UsoProductoIA(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    tipo = models.CharField(max_length=12)
    fecha = models.DateTimeField(auto_now_add=True)
    estado = models.CharField(max_length=12, default='pendiente')

    class Meta:
        app_label = 'inventory'
        indexes = [models.Index(fields=['empresa', 'fecha'])]
