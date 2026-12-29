"""Agrupación visual del catálogo. Cada código sigue siendo un permiso independiente."""
from django.core.exceptions import ValidationError
from core.modulos import DEPENDENCIAS_GASTRONOMIA

GRUPOS = (
    ('POS y ventas', ('ventas',), ''),
    ('Compras e inventarios', ('compras', 'inventario'), ''),
    ('Clientes y proveedores', ('clientes', 'proveedores'), ''),
    ('Contabilidad y tesorería', ('contabilidad', 'ingresos', 'egresos'),
     'Contabilidad también requiere habilitar las cuentas contables en la empresa.'),
    ('Caja y arqueos', ('caja',), ''),
    ('Facturación electrónica', ('facturacion',), 'Integración DIAN en desarrollo.'),
    ('Nómina electrónica', ('nomina',), 'Activa el módulo de nómina existente.'),
    ('Servicio técnico y garantías', ('reparaciones',), ''),
    ('Precios mayoristas y descuentos por volumen', ('mayorista',),
     'Habilita el precio mayorista de la lista. No calcula descuentos automáticos por cantidad.'),
    ('Pedidos, distribución y domicilios', ('domicilios_glt',), ''),
    ('Tienda online', ('tienda_online',), ''),
    ('Reportes y estadísticas', ('reportes',), ''),
)
CODIGOS = {codigo for _, codigos, _ in GRUPOS for codigo in codigos}


def grupos(catalogo):
    por_codigo = {m.codigo: m for m in catalogo}
    for titulo, codigos, nota in GRUPOS:
        yield titulo, [por_codigo[c] for c in codigos if c in por_codigo], nota
    otros = [m for m in catalogo if m.codigo not in CODIGOS]
    if otros:
        yield 'Otros módulos', otros, ''


def seleccion(post, catalogo, conservados=()):
    ids = post.getlist('modulos')
    elegidos = [m for m in catalogo if str(m.pk) in ids]
    if len(elegidos) != len(ids):
        raise ValidationError('La selección contiene módulos no disponibles o repetidos.')
    codigos = {m.codigo for m in elegidos}.union(conservados)
    if 'gastronomia' in codigos and not DEPENDENCIAS_GASTRONOMIA.issubset(codigos):
        raise ValidationError('Para activar Gastronomía, selecciona también Inventario, Ventas y Caja.')
    return elegidos
