from datetime import timedelta

from django.db.models import Avg, Count, F, Q
from django.utils import timezone

from core.modulos import empresa_tiene_modulo
from inventory.models import ProductoEmpresa
from security.privilegios import es_dueno, tiene_permiso

from .models import (
    AvisoMesaQR, ComandaSalon, ConfiguracionGastronomica, ConfiguracionMenuDigital,
    ConfiguracionSalon, EstacionPreparacion, LineaSalon, LoteGastronomico, MesaSalon,
    Modalidad, PedidoSalon,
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
        'personal': es_dueno(request),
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
        usuario = request.user
        rol = getattr(request, 'rol_en_empresa', None) or usuario.role
        config_gastro = ConfiguracionMenuDigital.objects.filter(empresa=empresa, activo=True).first()
        qr_pendientes = LineaSalon.objects.filter(
            pedido__empresa=empresa, pedido__estado__in=activos,
            estado_qr=LineaSalon.EstadoQR.PENDIENTE, anulada__isnull=True,
        ).select_related('pedido__mesa', 'cliente_qr')
        if not nav['configurar'] and rol != usuario.Roles.CAJERO:
            qr_pendientes = qr_pendientes.filter(
                Q(pedido__mesa__mesero_asignado=usuario)
                | Q(pedido__mesa__mesero_asignado__isnull=True, pedido__mesero=usuario),
            )
        datos['pedidos_qr_pendientes'] = list(qr_pendientes.order_by('pedido__creado', 'pk')[:8])
        avisos = AvisoMesaQR.objects.filter(mesa__zona__empresa=empresa, atendida__isnull=True).select_related(
            'mesa', 'mesa__mesero_asignado', 'cliente', 'pedido',
        )
        if not nav['configurar']:
            consulta = Q(tipo=AvisoMesaQR.Tipo.MESERO) & (
                Q(mesa__mesero_asignado=usuario) | Q(mesa__mesero_asignado__isnull=True)
            )
            from .cobro_salon import puede_cobrar_cuenta
            if puede_cobrar_cuenta(request, empresa):
                consulta |= Q(tipo=AvisoMesaQR.Tipo.CUENTA)
            avisos = avisos.filter(consulta)
        datos['avisos_qr'] = avisos.order_by('creada')[:8]
        datos['avisos_qr_vencidos'] = {
            linea.pk for linea in datos['pedidos_qr_pendientes']
            if config_gastro and (ahora - linea.pedido.creado).total_seconds() >= config_gastro.alerta_confirmacion_segundos
        }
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
