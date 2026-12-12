from django.core.exceptions import ValidationError
from django.db import models


class Modalidad(models.TextChoices):
    MESA = 'mesa', 'Servicio a la mesa'
    CAFETERIA = 'cafeteria', 'Cafetería'
    PANADERIA = 'panaderia', 'Panadería'
    BAR = 'bar', 'Bar'
    RAPIDAS = 'rapidas', 'Comidas rápidas'
    AUTOSERVICIO = 'autoservicio', 'Autoservicio'
    MOSTRADOR = 'mostrador', 'Venta en mostrador'
    AMBULANTE = 'ambulante', 'Venta ambulante'
    LLEVAR = 'llevar', 'Pedidos para llevar'
    DOMICILIO = 'domicilio', 'Domicilios'


def validar_modalidades(valor):
    if (not isinstance(valor, list) or not valor
            or any(not isinstance(codigo, str) or codigo not in Modalidad.values for codigo in valor)
            or len(valor) != len(set(valor))):
        raise ValidationError('Selecciona una o varias modalidades válidas, sin repetir.')


class ConfiguracionGastronomica(models.Model):
    empresa = models.OneToOneField(
        'tenants.Empresa', on_delete=models.PROTECT, related_name='configuracion_gastronomica',
    )
    modalidades = models.JSONField(validators=[validar_modalidades])
    actualizada = models.DateTimeField(auto_now=True)

    def nombres_modalidades(self):
        return [Modalidad(codigo).label for codigo in self.modalidades]


class Clasificacion(models.TextChoices):
    MATERIA = 'materia', 'Materia prima'
    INGREDIENTE = 'ingrediente', 'Ingrediente'
    EMPAQUE = 'empaque', 'Insumo o empaque'
    SEMIELABORADO = 'semielaborado', 'Semielaborado'
    TERMINADO = 'terminado', 'Producto terminado'
    RECETA = 'receta', 'Producto elaborado mediante receta'
    DIRECTO = 'directo', 'Producto de venta directa'


class FichaInsumo(models.Model):
    producto_empresa = models.OneToOneField(
        'inventory.ProductoEmpresa', on_delete=models.PROTECT, related_name='ficha_gastronomica',
    )
    clasificacion = models.CharField(max_length=20, choices=Clasificacion.choices)
    densidad_g_ml = models.DecimalField(
        'Densidad en gramos por mililitro', max_digits=12, decimal_places=6, null=True, blank=True,
        help_text='Solo se necesita para convertir entre masa y volumen de este ingrediente.',
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(densidad_g_ml__isnull=True) | models.Q(densidad_g_ml__gt=0),
                                   name='gastronomia_densidad_positiva'),
        ]


class VersionReceta(models.Model):
    producto_empresa = models.ForeignKey(
        'inventory.ProductoEmpresa', on_delete=models.PROTECT, related_name='versiones_receta',
    )
    numero = models.PositiveIntegerField()
    porciones = models.PositiveIntegerField()
    minutos = models.PositiveIntegerField(default=0)
    instrucciones = models.TextField(blank=True)
    ingredientes = models.JSONField(editable=False)
    costo_total = models.DecimalField(max_digits=18, decimal_places=2)
    costo_porcion = models.DecimalField(max_digits=18, decimal_places=2)
    creada = models.DateTimeField(auto_now_add=True)
    autor = models.ForeignKey('accounts.CustomUser', on_delete=models.PROTECT)

    class Meta:
        ordering = ['-numero']
        constraints = [
            models.UniqueConstraint(fields=['producto_empresa', 'numero'], name='gastronomia_version_receta_unica'),
            models.CheckConstraint(condition=models.Q(numero__gte=1, porciones__gte=1),
                                   name='gastronomia_version_y_porciones_positivas'),
        ]
