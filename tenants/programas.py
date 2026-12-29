from django.db import models


class Programa(models.TextChoices):
    GASTRONOMIA = 'gastronomia', 'Restaurantes y Gastronomía'
    TIENDA = 'tienda_sencilla', 'Tienda sencilla'
    SERVICIOS = 'ventas_servicios', 'Tienda de ventas y servicios'
    MAYORISTA = 'mayorista', 'Tienda mayorista'
    FARMACIA = 'farmacia', 'Farmacia'
    MUNICIPAL = 'municipal', 'Gestión municipal'
    CLINICA = 'clinica', 'Clínica'
    VETERINARIA = 'veterinaria', 'Consultorio veterinario'
    SALUD = 'especialista_salud', 'Especialista de la salud'


MODULOS_POR_PROGRAMA = {
    Programa.GASTRONOMIA: frozenset({'gastronomia', 'ventas', 'inventario', 'caja', 'clientes'}),
}


def destino_programa(empresa):
    from core.modulos import empresa_tiene_modulo

    if empresa and empresa.programa == Programa.GASTRONOMIA and empresa_tiene_modulo(empresa, 'gastronomia'):
        return 'gastronomia:inicio'
    return None


COMERCIAL = 'comercial'
MODALIDADES = (Programa.TIENDA, Programa.SERVICIOS, Programa.MAYORISTA)
PRODUCTOS = {
    COMERCIAL: 'GLT Comercial',
    Programa.GASTRONOMIA: 'GLT Gastro',
    Programa.FARMACIA: 'GLT Farmacia',
    Programa.MUNICIPAL: 'GLT Municipal',
    Programa.CLINICA: 'GLT Clínica',
    Programa.VETERINARIA: 'GLT Veterinaria',
    Programa.SALUD: 'GLT Salud',
}
