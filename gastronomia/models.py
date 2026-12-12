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
