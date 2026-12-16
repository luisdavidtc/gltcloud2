import json
import re
import unicodedata
from datetime import timedelta
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from django.db.models import F, Sum
from django.utils import timezone

from core.modulos import empresa_tiene_modulo
from creditos.models import Credito
from gastronomia.models import ConfiguracionSalon, PedidoSalon, PlatoMenu
from inventory.models import ProductoEmpresa
from repairs.models import RepairOrder
from sales.models import Sale, SaleItem
from security.privilegios import tiene_permiso


def ventas(request, periodo, propias=False, campo='total'):
    hoy = timezone.localdate(timezone=ZoneInfo('America/Bogota'))
    inicio = hoy.replace(day=1) if periodo == 'mes' else hoy
    registros = Sale.objects.filter(empresa=request.empresa, estado=Sale.Estado.COMPLETADA,
                                    fecha__date__range=(inicio, hoy))
    if propias:
        registros = registros.filter(vendedor=request.user)
    return registros.aggregate(valor=Sum(campo))['valor'] or 0


def inventario_bajo(request):
    return ProductoEmpresa.objects.filter(
        empresa=request.empresa, activo=True, stock__lte=F('stock_minimo'),
    ).count()


def mesas_abiertas(request):
    return PedidoSalon.objects.filter(
        empresa=request.empresa, mesa__zona__empresa=request.empresa,
        estado__in=(PedidoSalon.Estado.ABIERTO, PedidoSalon.Estado.CUENTA),
    ).count()


def ordenes(request, estados):
    return RepairOrder.objects.filter(empresa=request.empresa, estado__in=estados).count()


def cartera(request):
    return Credito.objects.filter(
        empresa=request.empresa, estado=Credito.Estado.ACTIVO, tipo=Credito.Tipo.CREDITO,
    ).aggregate(valor=Sum('saldo_pendiente'))['valor'] or 0


def platos_vendidos(request):
    hoy = timezone.localdate(timezone=ZoneInfo('America/Bogota'))
    ids = PlatoMenu.objects.filter(producto_empresa__empresa=request.empresa).values('producto_empresa__producto_id')
    filas = SaleItem.objects.filter(
        venta__empresa=request.empresa, venta__estado=Sale.Estado.COMPLETADA,
        venta__fecha__date__range=(hoy - timedelta(days=6), hoy), producto_id__in=ids,
    ).values('producto__nombre', 'producto_id').annotate(total=Sum('cantidad')).order_by('-total', 'producto_id')[:3]
    return [{'nombre': fila['producto__nombre'], 'valor': format(fila['total'].normalize(), 'f')} for fila in filas]


@dataclass(frozen=True)
class Consulta:
    titulo: str
    modulo: str
    permiso: str
    ejecutar: object
    alias: tuple
    moneda: bool = False
    programa: str = ''
    propietario: bool = False
    operacion: str = 'lectura'


CONSULTAS = {
    'ventas_mes': Consulta('Ventas del mes', 'ventas', 'ventas.ver', lambda r: ventas(r, 'mes'),
                          ('ventas del mes', 'cuanto vendimos este mes'), moneda=True, propietario=True),
    'ventas_dia': Consulta('Ventas del día', 'ventas', 'ventas.ver', lambda r: ventas(r, 'dia'),
                          ('ventas del dia', 'ventas de hoy'), moneda=True, propietario=True),
    'mis_ventas': Consulta('Mis ventas de hoy', 'ventas', 'ventas.crear', lambda r: ventas(r, 'dia', propias=True),
                          ('mis ventas de hoy', 'cuanto vendi hoy'), moneda=True),
    'ganancia_mes': Consulta('Ganancia del mes', 'ventas', 'ventas.ver', lambda r: ventas(r, 'mes', campo='ganancia'),
                            ('ganancia del mes', 'utilidad del mes'), moneda=True, propietario=True),
    'inventario_bajo': Consulta('Productos por agotarse', 'inventario', 'inventario.ver', inventario_bajo,
                               ('inventario bajo', 'stock bajo', 'productos por agotarse')),
    'platos': Consulta('Platos más vendidos · últimos 7 días', 'gastronomia', 'ventas.ver', platos_vendidos,
                      ('platos mas vendidos', 'platos mas vendidos esta semana', 'cuales son los platos mas vendidos esta semana'),
                      programa='gastronomia', propietario=True),
    'cartera': Consulta('Cartera por cobrar', 'creditos', 'creditos.reportes', cartera,
                        ('cartera por cobrar', 'saldo de cartera'),
                        moneda=True, programa='mayorista', propietario=True),
    'mesas': Consulta('Mesas abiertas', 'gastronomia', 'gastronomia.panel', mesas_abiertas,
                     ('mesas abiertas', 'mesas ocupadas'), programa='gastronomia'),
    'reparaciones': Consulta('Equipos en reparación', 'reparaciones', 'servicio.ver',
        lambda r: ordenes(r, (RepairOrder.Estado.DIAGNOSTICO, RepairOrder.Estado.EN_REPARACION, RepairOrder.Estado.ESPERANDO_REPUESTOS)),
        ('equipos en reparacion', 'ordenes en reparacion'), programa='ventas_servicios'),
    'entregas': Consulta('Órdenes por entregar', 'reparaciones', 'servicio.ver',
        lambda r: ordenes(r, (RepairOrder.Estado.REPARADO,)),
        ('ordenes por entregar', 'equipos listos'), programa='ventas_servicios'),
}


def normalizar(texto):
    sin_tildes = ''.join(c for c in unicodedata.normalize('NFD', texto.lower()) if not unicodedata.combining(c))
    return ' '.join(re.findall(r'[a-z0-9]+', sin_tildes))


def dueno(request):
    return request.user.es_dueno and request.rol_en_empresa == 'admin'


def acceso_modulo(request, modulo, permiso, programa=''):
    return bool((not programa or request.empresa.programa == programa)
                and empresa_tiene_modulo(request.empresa, modulo) and tiene_permiso(request, permiso))


def autorizada(request, clave, consulta):
    return (
        consulta.operacion == 'lectura'
        and acceso_modulo(request, consulta.modulo, consulta.permiso, consulta.programa)
        and (not consulta.propietario or dueno(request))
        and (clave != 'mesas' or ConfiguracionSalon.objects.filter(empresa=request.empresa, activo=True).exists())
    )


def guias():
    archivo = Path(__file__).parent / 'ayuda' / 'asistente_glt.json'
    return {item['id']: item for item in json.loads(archivo.read_text(encoding='utf-8'))}
