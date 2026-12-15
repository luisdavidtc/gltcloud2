from django.db.models import Avg, Exists, OuterRef, Prefetch, Sum
from django.urls import reverse
from django.utils import timezone

from sales.models import Sale

from .models import ConfiguracionGastronomica, MesaSalon, Modalidad, PedidoSalon, PlatoMenu, ZonaSalon


def contexto_tablero(empresa, usuario, administrar):
    ahora = timezone.now()
    platos_del_menu = PlatoMenu.objects.filter(
        producto_empresa__empresa=empresa, producto_empresa__producto__ventas_items__venta=OuterRef('pk'),
    )
    ventas = Sale.objects.filter(
        empresa=empresa, estado=Sale.Estado.COMPLETADA, fecha__date=timezone.localdate(ahora),
    ).filter(Exists(platos_del_menu)).aggregate(ventas=Sum('total'), promedio=Avg('total'))

    activos = list(PedidoSalon.objects.filter(
        empresa=empresa, estado__in=(PedidoSalon.Estado.ABIERTO, PedidoSalon.Estado.CUENTA),
    ).select_related('mesa', 'mesero').prefetch_related('lineas', 'comandas').order_by('-creado', '-pk'))

    pedidos_por_mesa = {}
    pedidos = []
    for pedido in activos:
        puede_abrir = administrar or pedido.mesero_id == usuario.pk
        lineas = list(pedido.lineas.all()) if puede_abrir else []
        comandas = list(pedido.comandas.all())
        estaciones = {comanda.estacion for comanda in comandas if comanda.lista is None}
        estados = []
        if 'cocina' in estaciones:
            estados.append(('En cocina', 'warning'))
        if 'bar' in estaciones:
            estados.append(('Preparando bar', 'primary'))
        if comandas and not estaciones:
            estados.append(('Listo', 'success'))
        datos = {
            'pk': pedido.pk, 'mesa': pedido.mesa, 'cuenta': pedido.estado == PedidoSalon.Estado.CUENTA,
            'minutos': max(0, int((ahora - pedido.creado).total_seconds() // 60)),
            'total': sum(linea.subtotal for linea in lineas), 'estados': estados,
            'consumiendo': bool(comandas) and not estaciones and all(linea.comanda_id for linea in lineas),
            'lineas': lineas, 'puede_abrir': puede_abrir,
            'url': reverse('gastronomia:pedido_salon', args=[pedido.pk]) if puede_abrir else '',
        }
        pedidos.append(datos)
        if pedido.mesa_id:
            pedidos_por_mesa[pedido.mesa_id] = datos

    zonas = ZonaSalon.objects.filter(empresa=empresa).prefetch_related(
        Prefetch('mesas', queryset=MesaSalon.objects.all()),
    )
    mesas_total = 0
    for zona in zonas:
        zona.tarjetas = []
        for mesa in zona.mesas.all():
            mesas_total += 1
            pedido = pedidos_por_mesa.get(mesa.pk)
            if pedido:
                estado = ('Cuenta solicitada', 'warning') if pedido['cuenta'] else (
                    ('Consumiendo', 'primary') if pedido['consumiendo'] else ('Ocupada', 'success')
                )
            else:
                estado = ('Reservada', 'warning') if mesa.reservada else ('Libre', 'secondary')
            zona.tarjetas.append({'mesa': mesa, 'pedido': pedido, 'estado': estado})

    config = ConfiguracionGastronomica.objects.filter(empresa=empresa).first()
    activas = set(config.modalidades) if config else set()
    requeridas = {Modalidad.CAFETERIA, Modalidad.AMBULANTE, Modalidad.MESA}
    modalidades = [
        ('Salón / Mesas' if codigo == Modalidad.MESA else nombre, codigo in activas)
        for codigo, nombre in Modalidad.choices if codigo in requeridas or codigo in activas
    ]
    return {
        'ventas_hoy': ventas['ventas'] or 0, 'ticket_promedio': ventas['promedio'] or 0,
        'mesas_total': mesas_total, 'mesas_ocupadas': len(pedidos_por_mesa), 'pedidos': pedidos,
        'zonas': zonas, 'modalidades': modalidades, 'config': config,
    }
