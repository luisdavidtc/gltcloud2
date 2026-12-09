"""
Vistas de la app cashregister.

`cash_status` y `cash_open` están pensadas para consumirse por AJAX
desde el modal de Bootstrap del sidebar (ver static/js/cash_register.js);
`session_detail` es una página normal (destino del botón "Ver Caja Abierta").

Auditoría de arquitectura multiempresa: cada vista resuelve la empresa
actual con `cashregister.tenant_utils.obtener_empresa_actual`, filtra
las consultas por esa empresa, asigna esa empresa a las sesiones que
abre, y busca la sesión a ver/cerrar/exportar **ya filtrada por
empresa** (`get_object_or_404(CashSession, pk=pk, empresa=empresa)`) —
mismo patrón que `sales`/`inventory`/`clients`/`providers`.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import role_required
from company.models import PaymentMethod
from company.utils import obtener_configuracion_empresa
from core.modulos import requiere_modulo

from . import services
from .arqueos import cajas_disponibles, grupo_pago_por_codigo_nombre, sesiones_visibles
from .forms import CashMovementForm, CashSessionOpenForm, CashSessionCloseForm
from .daily import expirar_sesiones, validar_sesion_actual
from .models import CajaConfigurada, CashMovement, CashSession
from .tenant_utils import obtener_empresa_actual

# Roles que pueden abrir caja (igual que Ventas).
# Roles que pueden abrir caja. Se agregó 'cajero' en la Fase B del plan
# multiempresa (antes solo existían 'admin'/'vendedor' como roles del
# ERP); es una ampliación de acceso, no una restricción, así que no
# afecta a ningún usuario que ya podía entrar.
ROLES_CAJA = ('admin', 'vendedor', 'cajero')


def _puede_cerrar_caja(usuario, sesion):
    """Solo el responsable de la caja o un administrador pueden cerrarla
    (mismo criterio que ya usa `movement_create` para registrar
    movimientos: nunca en la caja de otro usuario, salvo administrador)."""
    return usuario.is_superuser or usuario.rol_en(sesion.empresa) == 'admin' or sesion.usuario_id == usuario.id


def _serializar_sesion(sesion):
    return {
        'numero': sesion.numero,
        'caja_nombre': sesion.caja.nombre if sesion.caja_id else 'Caja sin asignar',
        'business_date': sesion.business_date.isoformat(),
        'usuario': sesion.usuario.get_full_name() or sesion.usuario.username,
        'fecha_apertura': sesion.fecha_apertura.strftime('%d/%m/%Y %H:%M'),
        'saldo_inicial': str(sesion.saldo_inicial),
        'estado': sesion.get_estado_display(),
        'observaciones': sesion.observaciones,
        'detalle_url': reverse('cashregister:session_detail', args=[sesion.pk]),
        'cierre_url': reverse('cashregister:session_close', args=[sesion.pk]),
    }


@login_required
@role_required(*ROLES_CAJA)
@requiere_modulo('caja')
def cash_status(request):
    """Estado de caja del usuario actual, en JSON (para el modal)."""
    empresa = obtener_empresa_actual(request)
    sesion = services.caja_abierta_de(request.user, empresa)
    return JsonResponse({
        'abierta': sesion is not None,
        'sesion': _serializar_sesion(sesion) if sesion else None,
        'cajas': list(cajas_disponibles(empresa, request.user).values('id', 'nombre')) if not sesion else [],
        'caja_requerida': CajaConfigurada.objects.filter(empresa=empresa).exists(),
    })


@login_required
@role_required(*ROLES_CAJA)
@requiere_modulo('caja')
@require_GET
def resumen_pos(request, pk):
    empresa = obtener_empresa_actual(request)
    sesion = services.caja_abierta_de(request.user, empresa)
    if sesion is None or sesion.pk != pk:
        return JsonResponse({'error': 'La sesión de caja cambió. Actualiza el POS.'}, status=409)

    totales = {'efectivo': 0, 'transferencias': 0, 'datafono_bold': 0}
    ventas, _ = services.calcular_ventas_por_metodo(sesion)
    if request.GET.get('detalle') == '1':
        por_metodo = {pago['metodo_pago']: pago['total'] for pago in ventas}
        metodos = list(sesion.filtrar_metodos(PaymentMethod.activos_de(empresa, incluir_convenios=True)))
        ids = {metodo.pk for metodo in metodos}
        resumen, _ = services.calcular_resumen_movimientos(sesion)
        return JsonResponse({
            'efectivo_esperado': str(resumen['saldo_actual']),
            'metodos': [
                {'nombre': metodo.nombre, 'total': f'{por_metodo.get(metodo.pk, 0):.2f}'}
                for metodo in metodos
            ] + [
                {'nombre': fila['metodo_pago_display'], 'total': f"{fila['total']:.2f}"}
                for fila in ventas if fila['es_convenio'] and fila['metodo_pago'] not in ids
            ],
        })
    for pago in ventas:
        if pago['es_convenio']:
            continue
        codigo, nombre = pago['metodo_pago_codigo'], pago['metodo_pago_display']
        nombres = set(slugify(nombre).split('-')) | set(slugify(codigo).split('-'))
        if 'addi' in nombres:
            continue
        if nombres & {'bold', 'datafono'}:
            grupo = 'datafono_bold'
        else:
            grupo = 'transferencias' if codigo == 'transferencia' else grupo_pago_por_codigo_nombre(codigo, nombre)
        if grupo:
            totales[grupo] += pago['total']
    return JsonResponse({grupo: f'{total:.2f}' for grupo, total in totales.items()})


@login_required
@role_required(*ROLES_CAJA)
@require_POST
@requiere_modulo('caja')
def cash_open(request):
    """Abre una sesión de caja para el usuario actual (AJAX), asignada a
    la empresa actual.

    Si ya tiene una caja abierta, NO se trata como error: se informa
    con `ya_abierta: true` para que el frontend muestre el modal
    informativo en vez de un mensaje de error.
    """
    empresa = obtener_empresa_actual(request)
    sesion_existente = services.caja_abierta_de(request.user, empresa)
    if sesion_existente:
        return JsonResponse({'ok': False, 'ya_abierta': True, 'sesion': _serializar_sesion(sesion_existente)})

    form = CashSessionOpenForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'ok': False, 'errors': form.errors}, status=400)

    try:
        with transaction.atomic():
            sesion = form.save(commit=False)
            sesion.empresa = empresa
            sesion.usuario = request.user
            caja_id = request.POST.get('caja', '')
            if caja_id:
                if not caja_id.isdecimal():
                    raise ValueError('Selecciona una caja válida.')
                sesion.caja = CajaConfigurada.objects.select_for_update().filter(pk=caja_id, empresa=empresa).first()
                if sesion.caja is None:
                    raise ValueError('Selecciona una caja de esta sucursal.')
            sesion.save()
            from .notificaciones import notificar_apertura

            transaction.on_commit(lambda: notificar_apertura(sesion.pk), robust=True)
    except ValueError as error:
        return JsonResponse({'ok': False, 'error': str(error)}, status=400)
    except IntegrityError:
        # Carrera: se abrió otra caja para este usuario justo entre la
        # verificación de arriba y el guardado (ej. doble clic muy
        # rápido, o dos pestañas). El constraint de BD lo impide;
        # respondemos igual que si ya existiera, sin mostrar error.
        sesion_existente = services.caja_abierta_de(request.user, empresa)
        if sesion_existente is None:
            return JsonResponse({'ok': False, 'error': 'No se pudo abrir la caja. Intenta nuevamente.'}, status=409)
        return JsonResponse({'ok': False, 'ya_abierta': True, 'sesion': _serializar_sesion(sesion_existente)})

    return JsonResponse({
        'ok': True,
        'sesion': _serializar_sesion(sesion),
        'mensaje': f'Caja {sesion.numero} abierta correctamente.',
    })


def _serializar_movimiento(movimiento):
    return {
        'id': movimiento.pk,
        'fecha_hora': movimiento.fecha_hora.strftime('%d/%m/%Y %H:%M'),
        'tipo': movimiento.tipo,
        'tipo_display': movimiento.get_tipo_display(),
        'concepto': movimiento.concepto,
        'descripcion': movimiento.descripcion,
        'valor': str(movimiento.valor),
        'observaciones': movimiento.observaciones,
        'usuario': movimiento.usuario.get_full_name() or movimiento.usuario.username,
        'suma': movimiento.tipo in CashMovement.TIPOS_QUE_SUMAN,
    }


def _calcular_resumen(sesion):
    """Envoltorio JSON-friendly de `services.calcular_resumen_movimientos`
    (mismo cálculo, valores convertidos a str para las respuestas AJAX
    de este módulo). Única fuente de verdad del cálculo: `services.py`,
    reutilizada también por el cierre de caja."""
    resumen, movimientos = services.calcular_resumen_movimientos(sesion)
    return {clave: str(valor) for clave, valor in resumen.items()}, movimientos


@login_required
@role_required(*ROLES_CAJA)
@requiere_modulo('caja')
def session_detail(request, pk):
    """Detalle de una sesión de caja (estado, fecha, saldo, responsable).
    Solo si la sesión pertenece a la empresa actual.

    Si la sesión ya está cerrada, además arma el reporte completo del
    cierre (ventas por método de pago, gastos, otros ingresos) para
    mostrarlo en pantalla junto a los botones de exportación.
    """
    empresa = obtener_empresa_actual(request)
    expirar_sesiones(empresa)
    sesion = get_object_or_404(sesiones_visibles(request, empresa), pk=pk)
    resumen, movimientos = _calcular_resumen(sesion)
    puede_registrar_movimientos = (
        sesion.estado == CashSession.Estado.ABIERTA and sesion.usuario_id == request.user.id
    )
    datos_cierre = services.generar_datos_cierre(sesion) if sesion.estado == CashSession.Estado.CERRADA else None
    return render(request, 'cashregister/session_detail.html', {
        'sesion': sesion,
        'seccion_activa': 'caja',
        'resumen_caja': resumen,
        'movimientos': movimientos,
        'puede_registrar_movimientos': puede_registrar_movimientos,
        'puede_cerrar_caja': _puede_cerrar_caja(request.user, sesion),
        'datos_cierre': datos_cierre,
        'movimientos_tesoreria': services.movimientos_tesoreria(sesion),
        'form_movimiento': CashMovementForm(),
    })


@login_required
@role_required(*ROLES_CAJA)
@require_GET
@requiere_modulo('caja')
def movement_list(request, pk):
    """Lista de movimientos + resumen de una sesión de caja, en JSON
    (para refrescar la tabla y las tarjetas de resumen sin recargar).
    Solo si la sesión pertenece a la empresa actual."""
    empresa = obtener_empresa_actual(request)
    expirar_sesiones(empresa)
    sesion = get_object_or_404(sesiones_visibles(request, empresa), pk=pk)
    resumen, movimientos = _calcular_resumen(sesion)
    return JsonResponse({
        'resumen': resumen,
        'movimientos': [_serializar_movimiento(m) for m in movimientos],
    })


@login_required
@role_required(*ROLES_CAJA)
@require_POST
@requiere_modulo('caja')
def movement_create(request, pk):
    """Registra un movimiento de caja (AJAX, desde el modal).

    Reglas de negocio (obligatorias):
    - La sesión debe pertenecer a la empresa actual.
    - Solo se puede registrar si la sesión está abierta.
    - El movimiento se asocia automáticamente a la caja abierta del
      usuario autenticado (no se puede registrar en la caja de otro
      usuario, ni siquiera pasando su `pk` por la URL).
    """
    empresa = obtener_empresa_actual(request)
    expirar_sesiones(empresa)
    sesion = get_object_or_404(sesiones_visibles(request, empresa), pk=pk)

    if sesion.estado != CashSession.Estado.ABIERTA:
        return JsonResponse(
            {'ok': False, 'error': 'Esta sesión de caja ya está cerrada. No se pueden registrar movimientos.'},
            status=400,
        )
    if sesion.usuario_id != request.user.id:
        return JsonResponse(
            {'ok': False, 'error': 'Solo puedes registrar movimientos en tu propia caja abierta.'},
            status=403,
        )

    form = CashMovementForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'ok': False, 'errors': form.errors}, status=400)

    try:
        with transaction.atomic():
            sesion = validar_sesion_actual(sesion, request.user, empresa, roles=ROLES_CAJA)
            movimiento = form.save(commit=False)
            movimiento.sesion = sesion
            movimiento.usuario = request.user
            movimiento.save()
    except ValueError as error:
        expirar_sesiones(empresa)
        return JsonResponse({'ok': False, 'error': str(error)}, status=409)

    resumen, movimientos = _calcular_resumen(sesion)
    return JsonResponse({
        'ok': True,
        'mensaje': 'Movimiento registrado correctamente.',
        'movimiento': _serializar_movimiento(movimiento),
        'resumen': resumen,
        'movimientos': [_serializar_movimiento(m) for m in movimientos],
    })


# ===================== Cierre de caja =====================

@login_required
@role_required(*ROLES_CAJA)
@requiere_modulo('caja')
def session_close(request, pk):
    """Confirmación (GET) y ejecución (POST) del cierre de una sesión
    de caja. Solo si la sesión pertenece a la empresa actual. Igual
    patrón que `sales.views.sale_void`: una pantalla de confirmación
    antes de una acción irreversible.

    Al cerrar (ver `services.cerrar_caja`): se registra la fecha/hora
    de cierre, se calcula el saldo final, el estado pasa a 'Cerrada' y
    la sesión deja de admitir nuevos movimientos o ventas en efectivo.
    """
    empresa = obtener_empresa_actual(request)
    expirar_sesiones(empresa)
    sesion = get_object_or_404(sesiones_visibles(request, empresa), pk=pk)

    if not _puede_cerrar_caja(request.user, sesion):
        messages.error(request, 'Solo el responsable de la caja o un administrador pueden cerrarla.')
        return redirect('cashregister:session_detail', pk=sesion.pk)

    if sesion.estado == CashSession.Estado.CERRADA and not sesion.arqueo_pendiente:
        messages.warning(request, 'Esta caja ya está cerrada.')
        return redirect('cashregister:session_detail', pk=sesion.pk)

    form_cierre = CashSessionCloseForm(
        request.POST if request.method == 'POST' else None,
    )
    if request.method == 'POST' and form_cierre.is_valid():
        try:
            services.cerrar_caja(
                sesion, form_cierre.cantidades, usuario=request.user,
                total_directo=form_cierre.total if form_cierre.es_directo else None,
            )
        except ValueError as error:
            messages.error(request, str(error))
            return redirect('cashregister:session_detail', pk=sesion.pk)
        messages.success(request, f'Caja {sesion.numero} cerrada correctamente.')
        return redirect('cashregister:session_detail', pk=sesion.pk)

    resumen, _movimientos = _calcular_resumen(sesion)
    ventas, _ = services.calcular_ventas_por_metodo(sesion)
    por_metodo = {fila['metodo_pago']: fila for fila in ventas}
    metodos = list(sesion.filtrar_metodos(PaymentMethod.activos_de(empresa, incluir_convenios=True)))
    ids = {metodo.pk for metodo in metodos}
    ventas_por_metodo = [
        por_metodo.get(metodo.pk, {'metodo_pago_display': metodo.nombre, 'cantidad': 0, 'total': 0})
        for metodo in metodos
    ] + [fila for fila in ventas if fila['es_convenio'] and fila['metodo_pago'] not in ids]
    total_ventas = sum(fila['total'] for fila in ventas_por_metodo)
    return render(request, 'cashregister/session_confirm_close.html', {
        'sesion': sesion,
        'resumen_caja': resumen,
        'ventas_por_metodo': ventas_por_metodo,
        'total_ventas': total_ventas,
        'seccion_activa': 'caja',
        'form_cierre': form_cierre,
    })


@login_required
@role_required(*ROLES_CAJA)
@requiere_modulo('caja')
def session_close_pdf(request, pk):
    """Reporte de cierre de caja en PDF, con logo y datos de la
    empresa (reutiliza `core.pdf` y la configuración de empresa, igual
    que el resto de exportaciones/impresiones del ERP). Solo si la
    sesión pertenece a la empresa actual."""
    from .pdf import generar_pdf_cierre

    empresa = obtener_empresa_actual(request)
    expirar_sesiones(empresa)
    sesion = get_object_or_404(sesiones_visibles(request, empresa), pk=pk)
    datos = services.generar_datos_cierre(sesion)
    config = obtener_configuracion_empresa(empresa)
    return generar_pdf_cierre(datos, config)


@login_required
@role_required(*ROLES_CAJA)
@requiere_modulo('caja')
def session_close_ticket(request, pk):
    """Cierre de caja en formato ticket térmico (58/80 mm), para
    impresión POS. Solo si la sesión pertenece a la empresa actual.
    Reutiliza el mismo layout/CSS que los comprobantes de venta
    (`templates/sales/sale_print.html` y `static/css/print.css`) para
    mantener una sola identidad visual de impresión en todo el ERP.
    """
    empresa = obtener_empresa_actual(request)
    expirar_sesiones(empresa)
    sesion = get_object_or_404(sesiones_visibles(request, empresa), pk=pk)
    datos = services.generar_datos_cierre(sesion)
    config = obtener_configuracion_empresa(empresa)
    return render(request, 'cashregister/session_close_ticket.html', {
        'datos': datos,
        'sesion': sesion,
        'empresa': config['empresa'],
        'branding': config['branding'],
        'impresion': config['impresion'],
    })
