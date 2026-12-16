from datetime import timedelta

from django.db.models import Avg, Count, F, Q
from django.utils import timezone

from core.modulos import empresa_tiene_modulo
from inventory.models import ProductoEmpresa
from security.privilegios import es_dueno, tiene_permiso

from .models import (
    ComandaSalon, ConfiguracionGastronomica, ConfiguracionSalon, EstacionPreparacion,
    LoteGastronomico, MesaSalon, Modalidad, PedidoSalon,
)


def navegacion(request, empresa):
    config = ConfiguracionGastronomica.objects.filter(empresa=empresa).first()
    modalidades = set(config.modalidades) if config else set()
    ambulante = modalidades == {Modalidad.AMBULANTE}
    configurar = tiene_permiso(request, 'gastronomia.configurar')
    admite_salon = not modalidades or bool(modalidades.intersection({
        Modalidad.MESA, Modalidad.CAFETERIA, Modalidad.BAR,
    }))
    salon = admite_salon and ConfiguracionSalon.objects.filter(empresa=empresa, activo=True).exists()
    ventas = empresa_tiene_modulo(empresa, 'ventas') and tiene_permiso(request, 'ventas.crear')
    return {
        'modalidades': config.nombres_modalidades() if config else [],
        'ambulante': ambulante,
        'configurar': configurar,
        'salon': salon,
        'estaciones': EstacionPreparacion.choices if salon else [],
        'venta_rapida': ventas and bool(modalidades.intersection({
            Modalidad.AMBULANTE, Modalidad.CAFETERIA, Modalidad.MOSTRADOR, Modalidad.PANADERIA,
            Modalidad.RAPIDAS, Modalidad.AUTOSERVICIO,
        })),
        'recetas': not ambulante and tiene_permiso(request, 'gastronomia.recetas'),
        'lotes': not ambulante and tiene_permiso(request, 'gastronomia.lotes'),
        'stock': (not ambulante and empresa_tiene_modulo(empresa, 'inventario')
                  and tiene_permiso(request, 'inventario.ver')),
        'personal': tiene_permiso(request, 'usuarios.ver'),
        'roles': es_dueno(request),
    }


def resumen(request, empresa, nav):
    ahora = timezone.now()
    datos = {'ahora': ahora, 'tiene_alertas': nav['stock'] or nav['lotes']}
    if nav['salon']:
        activos = (PedidoSalon.Estado.ABIERTO, PedidoSalon.Estado.CUENTA)
        mesas = MesaSalon.objects.filter(zona__empresa=empresa, zona__activa=True, activa=True)
        datos['mesas'] = mesas.aggregate(
            total=Count('pk', distinct=True),
            ocupadas=Count('pk', distinct=True, filter=Q(pedidos__empresa=empresa, pedidos__estado__in=activos)),
            cuentas=Count('pk', distinct=True, filter=Q(pedidos__empresa=empresa, pedidos__estado=PedidoSalon.Estado.CUENTA)),
        )
        pedidos = PedidoSalon.objects.filter(empresa=empresa, estado__in=activos, mesa__in=mesas)
        if not nav['configurar']:
            pedidos = pedidos.filter(mesero=request.user)
        datos['pedidos'] = pedidos.select_related('mesa', 'mesero').annotate(
            platos=Count('lineas', filter=Q(lineas__anulada__isnull=True)),
        ).order_by('creado', 'pk')[:20]
        comandas = ComandaSalon.objects.filter(pedido__in=pedidos, estacion=EstacionPreparacion.COCINA)
        datos['comandas'] = comandas.aggregate(cantidad=Count('pk'), tiempo=Avg(ahora - F('creada')))
    if nav['stock']:
        datos['stock_bajo'] = ProductoEmpresa.objects.filter(
            empresa=empresa, producto__empresa=empresa, activo=True, stock__lte=F('stock_minimo'),
        ).select_related('producto').order_by('stock', 'pk')[:5]
    if nav['lotes']:
        hoy = timezone.localdate()
        datos['lotes_proximos'] = LoteGastronomico.objects.filter(
            existencia__empresa=empresa, existencia__producto__empresa=empresa,
            cantidad__gt=0, vencimiento__range=(hoy, hoy + timedelta(days=7)),
        ).select_related('existencia__producto')[:5]
    return datos
