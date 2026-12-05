"""Vistas de Ingresos (cobros a clientes) y Egresos (gastos).

Todas filtran por la empresa actual y exigen el módulo `ingresos` / `egresos`
activo. Los privilegios (`ingresos.*`, `egresos.*`, ver `security/privilegios.py`)
los aplica `PrivilegiosMiddleware` por nombre de URL; los roles de abajo son la
regla por defecto. Ningún registro se elimina: solo se anula con motivo.
"""

import datetime
import uuid
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import role_required
from cashregister.daily import fecha_operacion
from core.modulos import requiere_modulo
from core.templatetags.core_extras import importe_cop
from sales.tenant_utils import obtener_empresa_actual

from . import services
from .models import Estado, Gasto, IngresoCliente, MovimientoSaldoFavor

ROLES_VER_INGRESOS = ('admin', 'vendedor', 'cajero', 'gerente', 'contador')
ROLES_CREAR_INGRESOS = ('admin', 'vendedor', 'cajero')
ROLES_VER_EGRESOS = ('admin', 'cajero', 'gerente', 'contador')
ROLES_CREAR_EGRESOS = ('admin', 'cajero')
ROLES_ANULAR = ('admin',)

EXTENSIONES_COMPROBANTE = ('.pdf', '.jpg', '.jpeg', '.png', '.webp')
TAMANO_MAXIMO_COMPROBANTE = 5 * 1024 * 1024


def _fecha(texto):
    try:
        return datetime.date.fromisoformat((texto or '').strip())
    except ValueError:
        return None


def _filtrar_fechas(qs, request, campo='fecha'):
    desde, hasta = _fecha(request.GET.get('desde')), _fecha(request.GET.get('hasta'))
    if desde:
        qs = qs.filter(**{f'{campo}__gte': desde})
    if hasta:
        qs = qs.filter(**{f'{campo}__lte': hasta})
    return qs


def _validar_comprobante(archivo):
    if not archivo:
        return None
    nombre = archivo.name.lower()
    if not nombre.endswith(EXTENSIONES_COMPROBANTE):
        raise ValueError('El comprobante debe ser PDF, JPG, PNG o WEBP.')
    if archivo.size > TAMANO_MAXIMO_COMPROBANTE:
        raise ValueError('El comprobante no puede superar 5 MB.')
    return archivo


def _pagina(request, qs, por_pagina=25):
    return Paginator(qs, por_pagina).get_page(request.GET.get('page'))


# ============================================================== INGRESOS

@login_required
@role_required(*ROLES_VER_INGRESOS)
@requiere_modulo('ingresos')
def ingreso_list(request):
    empresa = obtener_empresa_actual(request)
    qs = IngresoCliente.objects.filter(empresa=empresa).select_related('cliente', 'metodo_pago', 'registrado_por')
    qs = _filtrar_fechas(qs, request)
    q = request.GET.get('q', '').strip()
    metodo = request.GET.get('metodo', '')
    estado = request.GET.get('estado', '')
    if q:
        qs = qs.filter(
            Q(cliente__nombre__icontains=q) | Q(cliente__apellido__icontains=q) | Q(cliente__documento__icontains=q)
            | Q(numero__icontains=q) | Q(concepto__icontains=q))
    if metodo.isdigit():
        qs = qs.filter(metodo_pago_id=metodo)
    if estado in dict(Estado.choices):
        qs = qs.filter(estado=estado)
    confirmados = qs.filter(estado=Estado.CONFIRMADO)
    totales = confirmados.aggregate(total=Sum('valor'), aplicado=Sum('valor_aplicado'), favor=Sum('valor_saldo_favor'))
    return render(request, 'ingresos_egresos/ingreso_list.html', {
        'titulo': 'Historial de ingresos', 'seccion_activa': 'ingresos',
        'ingresos': _pagina(request, qs), 'metodos': services.metodos_disponibles(empresa),
        'q': q, 'metodo': metodo, 'estado': estado, 'desde': request.GET.get('desde', ''),
        'hasta': request.GET.get('hasta', ''), 'estados': Estado.choices,
        'total': totales['total'] or 0, 'total_aplicado': totales['aplicado'] or 0,
        'total_favor': totales['favor'] or 0, 'cantidad': confirmados.count(),
    })


@login_required
@role_required(*ROLES_CREAR_INGRESOS)
@requiere_modulo('ingresos')
def ingreso_create(request):
    empresa = obtener_empresa_actual(request)
    corrige = None
    if request.GET.get('corregir', '').isdigit():
        corrige = IngresoCliente.objects.filter(
            pk=request.GET['corregir'], empresa=empresa, estado=Estado.ANULADO, correcciones__isnull=True,
        ).select_related('cliente').first()
    datos = {}
    if corrige:
        datos = {
            'cliente': str(corrige.cliente_id), 'metodo_pago': str(corrige.metodo_pago_id), 'valor': str(corrige.valor),
            'concepto': corrige.concepto, 'observaciones': corrige.observaciones,
        }
    if request.method == 'POST':
        datos = request.POST
        try:
            fecha = _fecha(request.POST.get('fecha'))
            ingreso, creado = services.registrar_ingreso(
                empresa, request.user,
                cliente_id=request.POST.get('cliente'), metodo_id=request.POST.get('metodo_pago'),
                valor=request.POST.get('valor'), fecha=fecha, concepto=request.POST.get('concepto'),
                observaciones=request.POST.get('observaciones', ''),
                destino=request.POST.get('destino', ''), credito_id=request.POST.get('credito') or None,
                excedente_a_saldo=request.POST.get('excedente_a_saldo') == '1',
                referencia=request.POST.get('referencia', ''), corrige_id=request.POST.get('corrige') or None,
            )
            if creado:
                from company.notificaciones_operativas import programar_aviso

                programar_aviso(empresa, 'ingreso', f'Nuevo ingreso {ingreso.numero}',
                                f'${importe_cop(ingreso.valor)} · {ingreso.metodo_pago.nombre} · {ingreso.concepto}')
                if request.POST.get('abrir_comprobante') == '1':
                    return redirect(f"{reverse('ingresos_egresos:ingreso_detail', args=[ingreso.pk])}?comprobante=1")
                messages.success(
                    request,
                    f'Ingreso {ingreso.numero} registrado: ${importe_cop(ingreso.valor)} '
                    f'(aplicado a deudas ${importe_cop(ingreso.valor_aplicado)}, '
                    f'saldo a favor ${importe_cop(ingreso.valor_saldo_favor)}).')
            else:
                messages.info(request, f'Este ingreso ya estaba registrado ({ingreso.numero}); no se duplicó.')
            return redirect('ingresos_egresos:ingreso_detail', pk=ingreso.pk)
        except ValueError as e:
            messages.error(request, str(e))
    cliente_inicial = None
    cid = datos.get('cliente') or request.GET.get('cliente') or (corrige.cliente_id if corrige else '')
    if str(cid).isdigit():
        from clients.models import Client
        cliente_inicial = Client.objects.filter(
            pk=cid, disponibilidad__empresa=empresa, disponibilidad__activo=True).first()
    return render(request, 'ingresos_egresos/ingreso_form.html', {
        'titulo': 'Registrar ingreso', 'seccion_activa': 'ingresos', 'datos': datos, 'corrige': corrige,
        'metodos': services.metodos_disponibles(empresa), 'hoy': fecha_operacion(empresa),
        'referencia': datos.get('referencia') or uuid.uuid4().hex, 'cliente_inicial': cliente_inicial,
        'creditos_activo': services.empresa_tiene_modulo(empresa, 'creditos'),
    })


@login_required
@role_required(*ROLES_VER_INGRESOS)
@requiere_modulo('ingresos')
def ingreso_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    ingreso = get_object_or_404(
        IngresoCliente.objects.select_related(
            'cliente', 'metodo_pago', 'registrado_por', 'anulado_por', 'corrige', 'sesion_caja',
            'movimiento_caja', 'movimiento_metodo', 'reverso_caja', 'reverso_metodo'),
        pk=pk, empresa=empresa)
    if request.GET.get('comprobante') == '1':
        from company.comprobantes_tesoreria import comprobante_ingreso

        return comprobante_ingreso(request, ingreso)
    return render(request, 'ingresos_egresos/ingreso_detail.html', {
        'titulo': f'Ingreso {ingreso.numero}', 'seccion_activa': 'ingresos', 'ingreso': ingreso,
        'aplicaciones': ingreso.aplicaciones.select_related('credito__venta'),
        'correccion': ingreso.correcciones.first(),
        'saldo_actual': services.saldo_favor(empresa, ingreso.cliente),
    })


@login_required
@role_required(*ROLES_ANULAR)
@requiere_modulo('ingresos')
@require_POST
def ingreso_anular(request, pk):
    empresa = obtener_empresa_actual(request)
    ingreso = get_object_or_404(IngresoCliente, pk=pk, empresa=empresa)
    try:
        services.anular_ingreso(empresa, request.user, ingreso.pk, request.POST.get('motivo'))
        messages.success(request, f'Ingreso {ingreso.numero} anulado. Se registraron los contraasientos correspondientes.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('ingresos_egresos:ingreso_detail', pk=ingreso.pk)


@login_required
@role_required(*ROLES_VER_INGRESOS)
@requiere_modulo('ingresos')
@require_GET
def cliente_buscar(request):
    from clients.models import Client

    empresa = obtener_empresa_actual(request)
    q = request.GET.get('q', '').strip()
    if len(q) < 2:
        return JsonResponse({'resultados': []})
    clientes = Client.objects.filter(
        disponibilidad__empresa=empresa, disponibilidad__activo=True,
    ).filter(
        Q(nombre__icontains=q) | Q(apellido__icontains=q) | Q(documento__icontains=q) | Q(telefono__icontains=q)
    ).exclude(documento='CF-000000').distinct()[:15]
    return JsonResponse({'resultados': [
        {'id': c.pk, 'nombre': c.nombre_completo, 'documento': c.documento} for c in clientes]})


@login_required
@role_required(*ROLES_VER_INGRESOS)
@requiere_modulo('ingresos')
@require_GET
def cliente_info(request, pk):
    empresa = obtener_empresa_actual(request)
    try:
        cliente = services._cliente(empresa, pk)
    except ValueError as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=404)
    creditos = services.creditos_pendientes(empresa, cliente)
    return JsonResponse({
        'ok': True, 'id': cliente.pk, 'nombre': cliente.nombre_completo, 'documento': cliente.documento,
        'saldo_favor': str(services.saldo_favor(empresa, cliente)),
        'deuda': str(sum((c.saldo_pendiente for c in creditos), Decimal('0'))),
        'creditos': [{
            'id': c.pk, 'factura': c.numero_factura_display, 'saldo': str(c.saldo_pendiente),
            'vence': c.fecha_vencimiento.strftime('%d/%m/%Y') if c.fecha_vencimiento else '',
        } for c in creditos],
    })


@login_required
@role_required(*ROLES_VER_INGRESOS)
@requiere_modulo('ingresos')
def estado_cuenta_index(request):
    return render(request, 'ingresos_egresos/estado_cuenta_index.html', {
        'titulo': 'Estado de cuenta de clientes', 'seccion_activa': 'ingresos'})


@login_required
@role_required(*ROLES_VER_INGRESOS)
@requiere_modulo('ingresos')
def estado_cuenta(request, pk):
    empresa = obtener_empresa_actual(request)
    try:
        cliente = services._cliente(empresa, pk)
    except ValueError:
        messages.error(request, 'Cliente no encontrado.')
        return redirect('ingresos_egresos:estado_cuenta_index')
    datos = services.estado_cuenta(empresa, cliente)
    return render(request, 'ingresos_egresos/estado_cuenta.html', {
        'titulo': f'Estado de cuenta · {cliente.nombre_completo}', 'seccion_activa': 'ingresos',
        'cliente': cliente, **datos, 'referencia': uuid.uuid4().hex,
    })


@login_required
@role_required(*ROLES_CREAR_INGRESOS)
@requiere_modulo('ingresos')
@require_POST
def saldo_usar(request, pk):
    empresa = obtener_empresa_actual(request)
    try:
        services.usar_saldo_favor(
            empresa, request.user, cliente_id=pk, credito_id=request.POST.get('credito'),
            valor=request.POST.get('valor'), referencia=request.POST.get('referencia', ''))
        messages.success(request, 'Saldo a favor aplicado a la deuda.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('ingresos_egresos:estado_cuenta', pk=pk)


@login_required
@role_required(*ROLES_ANULAR)
@requiere_modulo('ingresos')
@require_POST
def saldo_uso_revertir(request, pk):
    empresa = obtener_empresa_actual(request)
    mov = get_object_or_404(MovimientoSaldoFavor, pk=pk, empresa=empresa)
    try:
        services.revertir_uso_saldo_favor(empresa, request.user, mov.pk, request.POST.get('motivo'))
        messages.success(request, 'Aplicación revertida: el saldo a favor y la deuda volvieron a su estado anterior.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('ingresos_egresos:estado_cuenta', pk=mov.cliente_id)


# ============================================================== EGRESOS

@login_required
@role_required(*ROLES_VER_EGRESOS)
@requiere_modulo('egresos')
def gasto_list(request):
    empresa = obtener_empresa_actual(request)
    qs = Gasto.objects.filter(empresa=empresa).select_related('categoria', 'metodo_pago', 'proveedor', 'registrado_por')
    qs = _filtrar_fechas(qs, request)
    q = request.GET.get('q', '').strip()
    categoria, metodo, estado = request.GET.get('categoria', ''), request.GET.get('metodo', ''), request.GET.get('estado', '')
    if q:
        qs = qs.filter(
            Q(descripcion__icontains=q) | Q(numero__icontains=q) | Q(numero_comprobante__icontains=q)
            | Q(proveedor__razon_social__icontains=q) | Q(proveedor__nombre_comercial__icontains=q))
    if categoria.isdigit():
        qs = qs.filter(categoria_id=categoria)
    if metodo.isdigit():
        qs = qs.filter(metodo_pago_id=metodo)
    if estado in dict(Estado.choices):
        qs = qs.filter(estado=estado)
    confirmados = qs.filter(estado=Estado.CONFIRMADO)
    por_categoria = list(confirmados.values('categoria__nombre').annotate(t=Sum('valor')).order_by('-t')[:5])
    return render(request, 'ingresos_egresos/gasto_list.html', {
        'titulo': 'Historial de gastos', 'seccion_activa': 'egresos', 'gastos': _pagina(request, qs),
        'categorias': services.categorias_de(empresa), 'metodos': services.metodos_disponibles(empresa),
        'q': q, 'categoria': categoria, 'metodo': metodo, 'estado': estado, 'estados': Estado.choices,
        'desde': request.GET.get('desde', ''), 'hasta': request.GET.get('hasta', ''),
        'total': confirmados.aggregate(t=Sum('valor'))['t'] or 0, 'cantidad': confirmados.count(),
        'por_categoria': por_categoria,
    })


@login_required
@role_required(*ROLES_CREAR_EGRESOS)
@requiere_modulo('egresos')
def gasto_create(request):
    empresa = obtener_empresa_actual(request)
    corrige = None
    if request.GET.get('corregir', '').isdigit():
        corrige = Gasto.objects.filter(
            pk=request.GET['corregir'], empresa=empresa, estado=Estado.ANULADO, correcciones__isnull=True).first()
    datos = {}
    if corrige:
        datos = {
            'categoria': str(corrige.categoria_id), 'descripcion': corrige.descripcion, 'valor': str(corrige.valor),
            'metodo_pago': str(corrige.metodo_pago_id), 'proveedor': str(corrige.proveedor_id or ''),
            'numero_comprobante': corrige.numero_comprobante, 'observaciones': corrige.observaciones,
        }
    if request.method == 'POST':
        datos = request.POST
        try:
            gasto, creado = services.registrar_gasto(
                empresa, request.user, categoria_id=request.POST.get('categoria'),
                nueva_categoria=request.POST.get('nueva_categoria', ''),
                descripcion=request.POST.get('descripcion'), valor=request.POST.get('valor'),
                fecha=_fecha(request.POST.get('fecha')), metodo_id=request.POST.get('metodo_pago'),
                proveedor_id=request.POST.get('proveedor'),
                numero_comprobante=request.POST.get('numero_comprobante', ''),
                comprobante=_validar_comprobante(request.FILES.get('comprobante')),
                observaciones=request.POST.get('observaciones', ''),
                referencia=request.POST.get('referencia', ''), corrige_id=request.POST.get('corrige') or None,
                empleado_id=request.POST.get('empleado') or None,
                tipo_gasto_nomina=request.POST.get('tipo_gasto_nomina', ''),
            )
            if creado:
                from company.notificaciones_operativas import programar_aviso

                programar_aviso(empresa, 'egreso', f'Nuevo egreso {gasto.numero}',
                                f'${importe_cop(gasto.valor)} · {gasto.metodo_pago.nombre} · {gasto.descripcion}')
                msg = f'Gasto {gasto.numero} registrado por ${importe_cop(gasto.valor)}.'
                if getattr(gasto, 'empleado_id', None):
                    msg += f' Vinculado a {gasto.empleado.nombre_completo}.'
                messages.success(request, msg)
                return redirect(f"{reverse('ingresos_egresos:gasto_detail', args=[gasto.pk])}?nuevo=1")
            else:
                messages.info(request, f'Este gasto ya estaba registrado ({gasto.numero}); no se duplicó.')
            return redirect('ingresos_egresos:gasto_detail', pk=gasto.pk)
        except ValueError as e:
            messages.error(request, str(e))
    proveedor_inicial = None
    if str(datos.get('proveedor') or '').isdigit():
        proveedor_inicial = services.proveedores_de(empresa).filter(pk=datos.get('proveedor')).first()
    empleado_inicial = None
    if str(datos.get('empleado') or '').isdigit():
        try:
            from nomina.models import Empleado
            empleado_inicial = Empleado.objects.filter(
                pk=datos.get('empleado'), empresa=empresa, estado='activo',
            ).first()
        except Exception:
            pass
    return render(request, 'ingresos_egresos/gasto_form.html', {
        'titulo': 'Nuevo gasto', 'seccion_activa': 'egresos', 'datos': datos, 'corrige': corrige,
        'categorias': services.categorias_de(empresa), 'metodos': services.metodos_para_gasto(empresa, request.user),
        'proveedor_inicial': proveedor_inicial, 'empleado_inicial': empleado_inicial,
        'hoy': fecha_operacion(empresa),
        'referencia': datos.get('referencia') or uuid.uuid4().hex,
        'nomina_activa': services.empresa_tiene_modulo(empresa, 'nomina'),
    })


@login_required
@role_required(*ROLES_VER_EGRESOS)
@requiere_modulo('egresos')
def gasto_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    gasto = get_object_or_404(
        Gasto.objects.select_related(
            'categoria', 'metodo_pago', 'proveedor', 'registrado_por', 'anulado_por', 'corrige',
            'sesion_caja', 'movimiento_caja', 'movimiento_metodo', 'reverso_caja', 'reverso_metodo'),
        pk=pk, empresa=empresa)
    if request.GET.get('comprobante') == '1':
        from company.comprobantes_tesoreria import comprobante_gasto

        return comprobante_gasto(request, gasto)
    return render(request, 'ingresos_egresos/gasto_detail.html', {
        'abrir_comprobante': request.GET.get('nuevo') == '1',
        'titulo': f'Gasto {gasto.numero}', 'seccion_activa': 'egresos', 'gasto': gasto,
        'correccion': gasto.correcciones.first(),
    })


@login_required
@role_required(*ROLES_ANULAR)
@requiere_modulo('egresos')
@require_POST
def gasto_anular(request, pk):
    empresa = obtener_empresa_actual(request)
    gasto = get_object_or_404(Gasto, pk=pk, empresa=empresa)
    try:
        services.anular_gasto(empresa, request.user, gasto.pk, request.POST.get('motivo'))
        messages.success(request, f'Gasto {gasto.numero} anulado. El dinero se devolvió con un contraasiento.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('ingresos_egresos:gasto_detail', pk=gasto.pk)


@login_required
@role_required(*ROLES_CREAR_EGRESOS)
@requiere_modulo('egresos')
@require_POST
def categoria_crear(request):
    """Crea una categoría de gasto de la empresa actual y la devuelve para
    mostrarla al instante en el selector (JSON)."""
    empresa = obtener_empresa_actual(request)
    try:
        categoria, creada = services.crear_categoria(empresa, request.POST.get('nombre'))
    except ValueError as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)
    return JsonResponse({'ok': True, 'id': categoria.pk, 'nombre': categoria.nombre, 'creada': creada})


@login_required
@role_required(*ROLES_CREAR_EGRESOS)
@requiere_modulo('egresos')
@require_GET
def proveedor_buscar(request):
    """Búsqueda dinámica de proveedores (nombre, razón social o NIT)."""
    empresa = obtener_empresa_actual(request)
    return JsonResponse({'resultados': [
        {'id': p.pk, 'nombre': str(p), 'razon_social': p.razon_social, 'nit': p.nit or p.documento or ''}
        for p in services.buscar_proveedores(empresa, request.GET.get('q'))
    ]})
