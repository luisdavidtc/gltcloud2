"""
Vistas de Órdenes de compra y Recepción de mercancía.

Mismo patrón multiempresa que `purchases.views`: la empresa (o sucursal) activa
la resuelve `EmpresaMiddleware` en `request.empresa` y TODA consulta se filtra
por ella (`get_object_or_404(..., empresa=empresa)`), así que un usuario nunca
ve ni modifica documentos de otra empresa o sucursal. Los permisos finos viven
en el catálogo `security/privilegios.py` (módulo "Compras"); aquí se aplican
además los decoradores de rol y de módulo activo de siempre.
"""

import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from cashregister import services as cashregister_services
from company.utils import generar_qr_data_uri, obtener_configuracion_empresa
from core.modulos import requiere_modulo
from inventory.cantidades import cantidad_decimal, cantidad_json
from inventory.models import Product, ProductoEmpresa
from providers.models import Proveedor

from . import ordenes as ordenes_services
from .forms import FacturaCompraForm, OrdenCompraForm, RecepcionForm
from .models import Compra, OrdenCompra, RecepcionMercancia
from .tenant_utils import obtener_empresa_actual

ROLES_ORDENES = ('admin', 'vendedor', 'compras')
ROLES_APROBAR = ('admin', 'compras')
ROLES_RECEPCION = ('admin', 'vendedor', 'compras', 'inventario')
ROLES_RECEPCION_GESTION = ('admin', 'compras', 'inventario')
ROLES_FACTURAR = ('admin', 'compras')

SECCION = 'compras'


def _dec(valor, por_defecto='0'):
    try:
        return Decimal(str(valor).strip().replace(',', '.') if valor not in (None, '') else por_defecto)
    except (InvalidOperation, ValueError):
        return Decimal(por_defecto)


def _int(valor, por_defecto=0):
    try:
        return int(str(valor).strip() or por_defecto)
    except ValueError:
        return por_defecto


def _usuario_nombre(u):
    return (u.get_full_name() or u.username) if u else '—'


# ============================================================ ÓRDENES

def _lineas_orden_desde_post(request, empresa):
    """Arma las líneas de la orden desde los arreglos paralelos del POST.
    Cada producto se busca filtrado por empresa: manipular el id enviado no
    permite usar productos de otra empresa."""
    ids = request.POST.getlist('producto_id')
    cantidades = request.POST.getlist('cantidad')
    costos = request.POST.getlist('costo_unitario')
    descuentos = request.POST.getlist('descuento_item')
    lineas = []
    for i, pid in enumerate(ids):
        if not pid:
            continue
        producto = Product.objects.filter(pk=_int(pid, -1), empresa=empresa).first()
        if producto is None:
            raise ValueError('Uno de los productos no existe en tu empresa.')
        if i < len(costos):
            costo = _dec(costos[i])
        else:
            costo = ProductoEmpresa.objects.filter(
                empresa=empresa, producto=producto,
            ).values_list('precio_compra', flat=True).first() or Decimal('0')
        lineas.append({
            'producto': producto,
            'cantidad': cantidad_decimal(cantidades[i] if i < len(cantidades) else 0, producto.unidad_medida),
            'costo': costo,
            'descuento': _dec(descuentos[i]) if i < len(descuentos) else Decimal('0'),
        })
    return lineas


def _items_json(lineas):
    return json.dumps([
        {
            'id': ln['producto'].pk, 'nombre': ln['producto'].nombre, 'codigo': ln['producto'].codigo,
            'cantidad': cantidad_json(ln['cantidad']), 'unidad_medida': ln['producto'].unidad_medida, 'costo_unitario': str(ln['costo']), 'descuento': str(ln['descuento']),
            'inventariable': ln['producto'].inventariable,
            'imagen': ln['producto'].imagen.url if ln['producto'].imagen else None,
        }
        for ln in lineas
    ])


def _proveedor_json(prov):
    if prov is None:
        return 'null'
    return json.dumps({
        'id': prov.id, 'nombre': prov.nombre_comercial or prov.razon_social, 'documento': prov.nit,
        'condicion_pago_dias': prov.condicion_pago_dias, 'cupo_credito': str(prov.cupo_credito),
    })


@login_required
@role_required(*ROLES_ORDENES)
@requiere_modulo('compras')
def orden_list(request):
    empresa = obtener_empresa_actual(request)
    ordenes = OrdenCompra.objects.filter(empresa=empresa).select_related('proveedor', 'creado_por').prefetch_related('items')

    q = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', '').strip()
    desde = request.GET.get('fecha_desde', '').strip()
    hasta = request.GET.get('fecha_hasta', '').strip()
    proveedor = request.GET.get('proveedor', '').strip()

    if q:
        ordenes = ordenes.filter(
            Q(numero__icontains=q) | Q(proveedor__razon_social__icontains=q)
            | Q(proveedor__nombre_comercial__icontains=q) | Q(proveedor__nit__icontains=q)
            | Q(recepciones__numero_factura_proveedor__icontains=q)
        ).distinct()
    if estado:
        ordenes = ordenes.filter(estado=estado)
    if proveedor.isdigit():
        ordenes = ordenes.filter(proveedor_id=int(proveedor))
    if desde:
        ordenes = ordenes.filter(fecha__date__gte=desde)
    if hasta:
        ordenes = ordenes.filter(fecha__date__lte=hasta)

    pagina = Paginator(ordenes.order_by('-fecha', '-id'), 20).get_page(request.GET.get('page'))
    return render(request, 'purchases/orden_list.html', {
        'ordenes': pagina, 'q': q, 'estado_filtro': estado, 'fecha_desde': desde, 'fecha_hasta': hasta,
        'proveedor_filtro': proveedor,
        'proveedores': Proveedor.objects.filter(empresa=empresa).order_by('razon_social'),
        'estados': OrdenCompra.Estado.choices,
        'titulo': 'Órdenes de compra', 'seccion_activa': SECCION,
    })


@login_required
@role_required(*ROLES_ORDENES)
@requiere_modulo('compras')
def orden_create(request, pk=None):
    """Crea una orden o edita una en BORRADOR / PENDIENTE (misma vista).
    Guardar nunca toca inventario."""
    empresa = obtener_empresa_actual(request)
    existente = None
    if pk is not None:
        existente = get_object_or_404(
            OrdenCompra, pk=pk, empresa=empresa,
            estado__in=(OrdenCompra.Estado.BORRADOR, OrdenCompra.Estado.PENDIENTE),
        )

    items_json, proveedor_json = '[]', 'null'
    if request.method == 'POST':
        form = OrdenCompraForm(request.POST, instance=existente, empresa=empresa)
        accion = request.POST.get('accion', 'borrador')
        try:
            lineas = _lineas_orden_desde_post(request, empresa)
        except ValueError as e:
            lineas = []
            messages.error(request, str(e))
        else:
            items_json = _items_json(lineas)
            if form.is_valid():
                try:
                    with transaction.atomic():
                        orden = form.save(commit=False)
                        orden.empresa = empresa
                        ordenes_services.guardar_orden(orden, lineas, request.user)
                        enviada = accion == 'enviar' and orden.estado == OrdenCompra.Estado.BORRADOR
                        if enviada:
                            ordenes_services.enviar_a_aprobacion(orden, request.user)
                    messages.success(
                        request, f'Orden {orden.numero} enviada a aprobación.' if enviada
                        else f'Orden {orden.numero} guardada.')
                    return redirect('purchases:orden_detail', pk=orden.pk)
                except ValueError as e:
                    messages.error(request, str(e))
            else:
                messages.error(request, 'Corrige los errores del formulario.')
        if form.instance.proveedor_id:
            proveedor_json = _proveedor_json(form.instance.proveedor)
        elif form.data.get('proveedor', '').isdigit():
            proveedor_json = _proveedor_json(Proveedor.objects.filter(pk=form.data['proveedor'], empresa=empresa).first())
    else:
        form = OrdenCompraForm(instance=existente, empresa=empresa)
        if existente is not None:
            items_json = _items_json([
                {'producto': it.producto, 'cantidad': it.cantidad, 'costo': it.costo_unitario, 'descuento': it.descuento}
                for it in existente.items.select_related('producto')
            ])
            proveedor_json = _proveedor_json(existente.proveedor)

    return render(request, 'purchases/orden_form.html', {
        'form': form, 'orden_existente': existente,
        'items_iniciales_json': items_json, 'proveedor_inicial_json': proveedor_json,
        'titulo': f'Editar orden {existente.numero}' if existente else 'Nueva orden de compra',
        'seccion_activa': SECCION,
    })


def _orden_para(request, pk):
    return get_object_or_404(
        OrdenCompra.objects.select_related('proveedor', 'creado_por', 'aprobado_por', 'cancelado_por', 'bodega'),
        pk=pk, empresa=obtener_empresa_actual(request),
    )


@login_required
@role_required(*ROLES_ORDENES)
@requiere_modulo('compras')
def orden_detail(request, pk):
    orden = _orden_para(request, pk)
    return render(request, 'purchases/orden_detail.html', {
        'orden': orden,
        'items': orden.items.select_related('producto'),
        'recepciones': orden.recepciones.select_related('compra').order_by('-id'),
        'eventos': orden.eventos.select_related('usuario', 'recepcion')[:50],
        'titulo': f'Orden {orden.numero}', 'seccion_activa': SECCION,
    })


def _transicion(request, pk, funcion, ok):
    orden = _orden_para(request, pk)
    try:
        funcion(orden)
        messages.success(request, ok.format(numero=orden.numero))
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('purchases:orden_detail', pk=orden.pk)


@login_required
@role_required(*ROLES_ORDENES)
@requiere_modulo('compras')
@require_POST
def orden_enviar(request, pk):
    return _transicion(request, pk, lambda o: ordenes_services.enviar_a_aprobacion(o, request.user),
                       'Orden {numero} enviada a aprobación.')


@login_required
@role_required(*ROLES_APROBAR)
@requiere_modulo('compras')
@require_POST
def orden_aprobar(request, pk):
    return _transicion(request, pk, lambda o: ordenes_services.aprobar_orden(o, request.user),
                       'Orden {numero} aprobada. Ya se puede recibir mercancía (el inventario no cambia hasta confirmar la recepción).')


@login_required
@role_required(*ROLES_APROBAR)
@requiere_modulo('compras')
@require_POST
def orden_cancelar(request, pk):
    motivo = request.POST.get('motivo', '')
    return _transicion(request, pk, lambda o: ordenes_services.cancelar_orden(o, request.user, motivo),
                       'Orden {numero} cancelada.')


def _contexto_impresion(request, empresa):
    config = obtener_configuracion_empresa(empresa)
    return {
        'empresa': config['empresa'], 'branding': config['branding'], 'impresion': config['impresion'],
    }


@login_required
@role_required(*ROLES_ORDENES)
@requiere_modulo('compras')
def orden_print(request, pk):
    orden = _orden_para(request, pk)
    contexto = _contexto_impresion(request, orden.empresa)
    contexto.update({
        'tipo': 'orden', 'doc': orden, 'items': orden.items.select_related('producto'),
        'qr_data_uri': generar_qr_data_uri(f'{orden.numero} | {orden.proveedor} | Total: {orden.total}'),
    })
    return render(request, 'purchases/documento_print.html', contexto)


# ======================================================== RECEPCIONES

def _recepciones_filtradas(request, empresa):
    recs = RecepcionMercancia.objects.filter(empresa=empresa).select_related('proveedor', 'orden', 'compra').prefetch_related('items')
    q = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', '').strip()
    desde = request.GET.get('fecha_desde', '').strip()
    hasta = request.GET.get('fecha_hasta', '').strip()
    proveedor = request.GET.get('proveedor', '').strip()
    if q:
        recs = recs.filter(
            Q(numero__icontains=q) | Q(numero_factura_proveedor__icontains=q) | Q(orden__numero__icontains=q)
            | Q(proveedor__razon_social__icontains=q) | Q(proveedor__nombre_comercial__icontains=q)
        )
    if estado:
        recs = recs.filter(estado=estado)
    if proveedor.isdigit():
        recs = recs.filter(proveedor_id=int(proveedor))
    if desde:
        recs = recs.filter(fecha_recepcion__gte=desde)
    if hasta:
        recs = recs.filter(fecha_recepcion__lte=hasta)
    return recs.order_by('-fecha_recepcion', '-id'), q, estado, desde, hasta, proveedor


@login_required
@role_required(*ROLES_RECEPCION)
@requiere_modulo('compras')
def recepcion_list(request):
    """Historial de recepciones (filtros: fecha, proveedor, documento) y, arriba,
    las órdenes aprobadas que todavía esperan mercancía."""
    empresa = obtener_empresa_actual(request)
    recs, q, estado, desde, hasta, proveedor = _recepciones_filtradas(request, empresa)
    pagina = Paginator(recs, 20).get_page(request.GET.get('page'))
    por_recibir = OrdenCompra.objects.filter(
        empresa=empresa, estado__in=(OrdenCompra.Estado.APROBADA, OrdenCompra.Estado.PARCIAL),
    ).select_related('proveedor').prefetch_related('items').order_by('fecha_esperada', 'id')[:10]
    return render(request, 'purchases/recepcion_list.html', {
        'recepciones': pagina, 'por_recibir': por_recibir,
        'q': q, 'estado_filtro': estado, 'fecha_desde': desde, 'fecha_hasta': hasta, 'proveedor_filtro': proveedor,
        'proveedores': Proveedor.objects.filter(empresa=empresa).order_by('razon_social'),
        'estados': RecepcionMercancia.Estado.choices,
        'titulo': 'Recepción de mercancía', 'seccion_activa': SECCION,
    })


def _lineas_recepcion_desde_post(request, orden):
    items = {str(i.pk): i for i in orden.items.select_related('producto')}
    ids = request.POST.getlist('item_id')
    lineas = []
    for n, iid in enumerate(ids):
        item = items.get(iid)
        if item is None:
            raise ValueError('Una línea no pertenece a la orden de compra.')

        def col(nombre, convertir):
            valores = request.POST.getlist(nombre)
            return convertir(valores[n]) if n < len(valores) else convertir('')

        def convertir_cantidad(valor):
            return cantidad_decimal(valor, item.producto.unidad_medida)

        recibida = col('recibida', convertir_cantidad)
        danada, devuelta, faltante = (col(campo, convertir_cantidad) for campo in ('danada', 'devuelta', 'faltante'))
        costo_txt = request.POST.getlist('costo')[n] if n < len(request.POST.getlist('costo')) else ''
        precio_txt = request.POST.getlist('precio_venta')[n] if n < len(request.POST.getlist('precio_venta')) else ''
        lineas.append({
            'item_orden': item, 'recibida': recibida, 'danada': danada, 'devuelta': devuelta, 'faltante': faltante,
            'costo': _dec(costo_txt, str(item.costo_unitario)) if costo_txt != '' else item.costo_unitario,
            'precio_venta': _dec(precio_txt) if precio_txt != '' else None,
            'observacion': (request.POST.getlist('observacion')[n] if n < len(request.POST.getlist('observacion')) else '').strip(),
        })
    return [ln for ln in lineas if ln['recibida'] or ln['danada'] or ln['devuelta'] or ln['faltante']]


@login_required
@role_required(*ROLES_RECEPCION_GESTION)
@requiere_modulo('compras')
def recepcion_create(request, orden_pk=None, pk=None):
    """Registra una recepción (total o parcial) contra una orden aprobada, o
    edita una recepción en borrador. 'Guardar' no toca inventario; 'Confirmar'
    sí (una sola vez)."""
    empresa = obtener_empresa_actual(request)
    existente = None
    if pk is not None:
        existente = get_object_or_404(
            RecepcionMercancia, pk=pk, empresa=empresa, estado=RecepcionMercancia.Estado.BORRADOR)
        orden = existente.orden
    else:
        orden = get_object_or_404(OrdenCompra, pk=orden_pk, empresa=empresa)
    if not orden.puede_recibir:
        messages.error(request, 'La orden debe estar aprobada (o parcialmente recibida) para recibir mercancía.')
        return redirect('purchases:orden_detail', pk=orden.pk)

    previas = {}
    if existente is not None:
        previas = {it.item_orden_id: it for it in existente.items.all()}

    if request.method == 'POST':
        form = RecepcionForm(request.POST, instance=existente, empresa=empresa)
        accion = request.POST.get('accion', 'borrador')
        lineas = []
        try:
            lineas = _lineas_recepcion_desde_post(request, orden)
            if form.is_valid():
                with transaction.atomic():
                    # Guardar y confirmar van juntos: si la confirmación falla,
                    # no queda un borrador duplicado ni un consecutivo gastado.
                    recepcion = form.save(commit=False)
                    recepcion.empresa = empresa
                    recepcion.orden = orden
                    recepcion.proveedor = orden.proveedor
                    ordenes_services.guardar_recepcion(recepcion, lineas, request.user)
                    if accion == 'confirmar':
                        ordenes_services.confirmar_recepcion(recepcion, request.user)
                if accion == 'confirmar':
                    messages.success(
                        request, f'Recepción {recepcion.numero} confirmada: el inventario y el Kardex ya se actualizaron.')
                else:
                    messages.success(request, f'Recepción {recepcion.numero} guardada como borrador (no afecta inventario).')
                return redirect('purchases:recepcion_detail', pk=recepcion.pk)
            messages.error(request, 'Corrige los errores del formulario.')
        except ValueError as e:
            messages.error(request, str(e))
        previas = {}
        for ln in lineas:
            previas[ln['item_orden'].pk] = type('L', (), {
                'cantidad_recibida': ln['recibida'], 'cantidad_danada': ln['danada'],
                'cantidad_devuelta': ln['devuelta'], 'cantidad_faltante': ln['faltante'],
                'costo_unitario': ln['costo'], 'precio_venta': ln['precio_venta'], 'observacion': ln['observacion'],
            })
    else:
        form = RecepcionForm(instance=existente, empresa=empresa, initial={
            'bodega': orden.bodega_id,
        } if existente is None else None)

    filas = []
    for it in orden.items.select_related('producto'):
        previa = previas.get(it.pk)
        pe = ProductoEmpresa.objects.filter(producto=it.producto, empresa=empresa).first()
        filas.append({'item': it, 'previa': previa, 'stock': pe.stock if pe else 0})
    return render(request, 'purchases/recepcion_form.html', {
        'form': form, 'orden': orden, 'recepcion': existente, 'filas': filas,
        'titulo': f'Editar recepción {existente.numero}' if existente else f'Recibir mercancía · {orden.numero}',
        'seccion_activa': SECCION,
    })


def _recepcion_para(request, pk):
    return get_object_or_404(
        RecepcionMercancia.objects.select_related(
            'orden', 'proveedor', 'bodega', 'creado_por', 'confirmado_por', 'compra'),
        pk=pk, empresa=obtener_empresa_actual(request),
    )


@login_required
@role_required(*ROLES_RECEPCION)
@requiere_modulo('compras')
def recepcion_detail(request, pk):
    recepcion = _recepcion_para(request, pk)
    return render(request, 'purchases/recepcion_detail.html', {
        'recepcion': recepcion, 'orden': recepcion.orden,
        'items': recepcion.items.select_related('producto', 'item_orden'),
        'eventos': recepcion.eventos.select_related('usuario'),
        'titulo': f'Recepción {recepcion.numero}', 'seccion_activa': SECCION,
    })


@login_required
@role_required(*ROLES_RECEPCION_GESTION)
@requiere_modulo('compras')
@require_POST
def recepcion_confirmar(request, pk):
    recepcion = _recepcion_para(request, pk)
    try:
        ordenes_services.confirmar_recepcion(recepcion, request.user)
        messages.success(request, f'Recepción {recepcion.numero} confirmada: el inventario y el Kardex ya se actualizaron.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('purchases:recepcion_detail', pk=recepcion.pk)


@login_required
@role_required(*ROLES_RECEPCION_GESTION)
@requiere_modulo('compras')
@require_POST
def recepcion_anular(request, pk):
    recepcion = _recepcion_para(request, pk)
    try:
        ordenes_services.anular_recepcion_borrador(recepcion, request.user)
        messages.success(request, f'Recepción {recepcion.numero} anulada.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('purchases:recepcion_detail', pk=recepcion.pk)


@login_required
@role_required(*ROLES_FACTURAR)
@requiere_modulo('compras')
def recepcion_facturar(request, pk):
    """Genera la factura de compra (contado o crédito) de una recepción
    confirmada. Contado en efectivo exige caja abierta; crédito crea la Cuenta
    por pagar; el inventario NO se vuelve a mover."""
    empresa = obtener_empresa_actual(request)
    recepcion = _recepcion_para(request, pk)
    if not recepcion.puede_facturarse:
        messages.error(request, 'Esta recepción no se puede facturar (no está confirmada, ya tiene factura o no hay mercancía aceptada).')
        return redirect('purchases:recepcion_detail', pk=recepcion.pk)

    if request.method == 'POST':
        form = FacturaCompraForm(request.POST, empresa=empresa)
        if form.is_valid():
            datos = form.cleaned_data
            metodo = datos['metodo_pago'] if datos['forma_pago'] == Compra.FormaPago.CONTADO else None
            try:
                sesion = None
                if datos['forma_pago'] == Compra.FormaPago.CONTADO and (metodo is None or metodo.afecta_caja):
                    sesion = cashregister_services.caja_abierta_de(request.user, empresa)
                    if sesion is None:
                        raise ValueError('Debes abrir una caja antes de facturar una compra de contado en efectivo.')
                compra = ordenes_services.generar_factura(
                    recepcion, request.user, forma_pago=datos['forma_pago'], metodo_pago=metodo,
                    numero_factura_proveedor=datos['numero_factura_proveedor'], sesion_caja=sesion,
                )
                messages.success(request, f'Factura de compra {compra.numero} generada.')
                return redirect('purchases:purchase_detail', pk=compra.pk)
            except ValueError as e:
                messages.error(request, str(e))
    else:
        form = FacturaCompraForm(empresa=empresa, initial={
            'forma_pago': recepcion.orden.forma_pago,
            'numero_factura_proveedor': recepcion.numero_factura_proveedor,
        })
    return render(request, 'purchases/recepcion_facturar.html', {
        'form': form, 'recepcion': recepcion, 'orden': recepcion.orden,
        'items': recepcion.items.select_related('producto'),
        'plazo': recepcion.proveedor.condicion_pago_dias,
        'titulo': f'Facturar {recepcion.numero}', 'seccion_activa': SECCION,
    })


@login_required
@role_required(*ROLES_RECEPCION)
@requiere_modulo('compras')
def recepcion_print(request, pk):
    recepcion = _recepcion_para(request, pk)
    contexto = _contexto_impresion(request, recepcion.empresa)
    contexto.update({
        'tipo': 'recepcion', 'doc': recepcion, 'orden': recepcion.orden,
        'items': recepcion.items.select_related('producto'),
        'qr_data_uri': generar_qr_data_uri(f'{recepcion.numero} | {recepcion.orden.numero} | {recepcion.proveedor}'),
    })
    return render(request, 'purchases/documento_print.html', contexto)
