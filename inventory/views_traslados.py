"""
Vistas de traslados de inventario con confirmación (Fases 2 y 4 de
sucursales). La lógica de negocio vive en `inventory.services`; aquí solo
se valida quién puede hacer qué y se muestran las pantallas.

Permisos (siempre en backend):
- Enviar / cancelar: rol admin o inventario de la EMPRESA ORIGEN (la
  empresa activa). Destinos posibles: cualquier otra empresa activa del
  mismo grupo (matriz → sucursal, sucursal → matriz, sucursal → sucursal).
- Confirmar / rechazar: empresa activa == destino, con rol admin,
  inventario, compras o gerente. El dueño de la matriz puede hacerlo
  entrando a la sucursal (rol admin allí).
- Cada traslado es visible solo para las dos empresas involucradas.
Todas las acciones que cambian datos son POST.
"""

from security.privilegios import tiene_permiso
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from core.modulos import requiere_modulo
from tenants.models import Empresa

from . import services
from .cantidades import cantidad_json
from .models import ProductoEmpresa, TransferenciaInventario

# `role_required` solo deja pasar al admin si figura explícitamente en la lista.
ROLES_RECEPCION = ('admin', 'inventario', 'compras', 'gerente')
ROLES_ENVIO = ('admin', 'inventario')


def _empresas_del_grupo(empresa):
    """Las OTRAS empresas activas del grupo de `empresa` (su matriz y las
    demás sucursales, o sus sucursales si es la matriz)."""
    grupo = services.grupo_de(empresa)
    candidatas = Empresa.objects.filter(Q(pk=grupo) | Q(empresa_principal_id=grupo)).exclude(pk=empresa.pk)
    return [e for e in candidatas.order_by('nombre_comercial') if e.esta_activa]


def _fecha(valor):
    try:
        return date.fromisoformat(valor) if valor else None
    except ValueError:
        return None


@login_required
@requiere_modulo('inventario')
def traslado_list(request):
    """Bandeja de traslados de la empresa activa. Pestañas: por recibir
    (pendientes dirigidos a ella), enviados (los que ella originó) e
    historial; filtros por producto, empresa, estado y fechas."""
    empresa = request.empresa
    vista = request.GET.get('vista', 'recibir')
    pendiente = TransferenciaInventario.Estado.PENDIENTE
    base = TransferenciaInventario.objects.select_related(
        'producto', 'empresa_origen', 'empresa_destino', 'usuario', 'resuelta_por',
    )
    recibidos = base.filter(empresa_destino=empresa)
    enviados = base.filter(empresa_origen=empresa)
    if vista == 'enviados':
        qs = enviados
    elif vista == 'todos':
        qs = base.filter(Q(empresa_origen=empresa) | Q(empresa_destino=empresa))
    else:
        vista = 'recibir'
        qs = recibidos.filter(estado=pendiente)

    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(producto__nombre__icontains=q) | Q(producto__codigo__icontains=q))
    contraparte = request.GET.get('empresa', '').strip()
    if contraparte.isdigit():
        qs = qs.filter(Q(empresa_origen_id=int(contraparte)) | Q(empresa_destino_id=int(contraparte)))
    estado = request.GET.get('estado', '')
    if estado in dict(TransferenciaInventario.Estado.choices) and vista != 'recibir':
        qs = qs.filter(estado=estado)
    desde, hasta = _fecha(request.GET.get('desde')), _fecha(request.GET.get('hasta'))
    if desde:
        qs = qs.filter(fecha__date__gte=desde)
    if hasta:
        qs = qs.filter(fecha__date__lte=hasta)

    # Lotes con varias líneas pendientes: permiten actuar sobre todo el envío.
    lotes = []
    if vista in ('recibir', 'enviados'):
        lado = 'empresa_destino' if vista == 'recibir' else 'empresa_origen'
        contra = 'empresa_origen__nombre_comercial' if vista == 'recibir' else 'empresa_destino__nombre_comercial'
        lotes = list(
            TransferenciaInventario.objects.filter(**{lado: empresa}, estado=pendiente, lote__isnull=False)
            .values('lote', contra).annotate(lineas=Count('id'), unidades=Sum('cantidad'))
            .filter(lineas__gt=1).order_by('-lote')
        )
        for lt in lotes:
            lt['contraparte'] = lt.pop(contra)
            lt['corto'] = lt['lote'].hex[:8].upper()

    pagina = Paginator(qs.order_by('-fecha', '-id'), 25).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    rol = getattr(request, 'rol_en_empresa', None)
    puede_enviar = (request.user.is_superuser or rol in ROLES_ENVIO
                    or tiene_permiso(request, 'inventario.traslados_enviar'))
    return render(request, 'inventory/traslado_list.html', {
        'titulo': 'Traslados entre sucursales',
        'seccion_activa': 'inventario',
        'pagina': pagina,
        'vista': vista,
        'filtros': {'q': q, 'empresa': contraparte, 'estado': estado,
                    'desde': request.GET.get('desde', ''), 'hasta': request.GET.get('hasta', '')},
        'querystring': params.urlencode(),
        'estados': TransferenciaInventario.Estado.choices,
        'empresas_grupo': _empresas_del_grupo(empresa),
        'lotes': lotes,
        'n_por_recibir': recibidos.filter(estado=pendiente).count(),
        'puede_crear': puede_enviar and bool(_empresas_del_grupo(empresa)),
        'puede_recibir': (request.user.is_superuser or rol in ROLES_RECEPCION
                          or tiene_permiso(request, 'inventario.traslados_recibir')),
        'puede_cancelar': puede_enviar,
        'empresa': empresa,
    })


@login_required
@role_required(*ROLES_ENVIO)
@requiere_modulo('inventario')
def traslado_create(request):
    """Envía un traslado manual de VARIAS líneas desde la empresa activa
    hacia otra empresa de su grupo. Queda PENDIENTE (todo o nada) hasta que
    el destino confirme."""
    empresa = request.empresa
    destinos = _empresas_del_grupo(empresa)
    if not destinos:
        messages.error(request, 'Tu empresa no tiene otras empresas en su grupo a las que trasladar.')
        return redirect('inventory:traslado_list')

    inventario = (
        ProductoEmpresa.objects.filter(empresa=empresa, activo=True, stock__gt=0)
        .select_related('producto').order_by('producto__nombre')
    )
    productos = {pe.producto_id: pe.producto for pe in inventario}
    destino_sel = request.POST.get('destino', '')
    observaciones = request.POST.get('observaciones', '').strip()
    lineas_post = [
        {'producto_id': p, 'cantidad': c}
        for p, c in zip(request.POST.getlist('linea_producto'), request.POST.getlist('linea_cantidad'))
        if p.strip() or c.strip()
    ]

    if request.method == 'POST':
        try:
            destino = next((d for d in destinos if str(d.pk) == destino_sel), None)
            if destino is None:
                raise ValueError('Elige la empresa de destino.')
            lineas = []
            for fila in lineas_post:
                try:
                    pid = int(fila['producto_id'])
                except ValueError:
                    raise ValueError('Cada línea necesita un producto y una cantidad válidos.')
                producto = productos.get(pid)
                if producto is None:
                    raise ValueError('Uno de los productos no está disponible en tu inventario (o no tiene stock).')
                lineas.append((producto, fila['cantidad']))
            creados = services.solicitar_traslado_multiple(
                empresa, destino, lineas, request.user, observaciones=observaciones,
            )
        except ValueError as e:
            messages.error(request, str(e))
        else:
            messages.success(
                request,
                f'Traslado enviado a {destino}: {len(creados)} producto(s). '
                'Queda pendiente hasta que la empresa de destino confirme la recepción.',
            )
            return redirect(reverse('inventory:traslado_list') + '?vista=enviados')

    return render(request, 'inventory/traslado_form.html', {
        'titulo': 'Nuevo traslado', 'seccion_activa': 'inventario',
        'destinos': destinos, 'destino_sel': destino_sel, 'observaciones': observaciones,
        'datos_js': {
            'productos': [
                {'id': pe.producto_id, 'nombre': pe.producto.nombre, 'stock': cantidad_json(pe.stock), 'unidad_medida': pe.producto.unidad_medida} for pe in inventario
            ],
            'lineas': lineas_post,
        },
    })


def _traslado_visible(request, pk):
    """El traslado `pk` solo si involucra a la empresa activa (404 si no:
    nunca se revela que existe uno ajeno)."""
    empresa = request.empresa
    return get_object_or_404(
        TransferenciaInventario.objects.filter(Q(empresa_origen=empresa) | Q(empresa_destino=empresa)),
        pk=pk,
    )


def _volver(request):
    return redirect('inventory:traslado_list')


@login_required
@role_required(*ROLES_RECEPCION)
@requiere_modulo('inventario')
@require_POST
def traslado_confirmar(request, pk):
    t = _traslado_visible(request, pk)
    try:
        services.confirmar_recepcion(t, request.user, request.empresa)
    except ValueError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, f'Recibido: {t.cantidad} × {t.producto} ya está en tu inventario.')
    return _volver(request)


@login_required
@role_required(*ROLES_RECEPCION)
@requiere_modulo('inventario')
@require_POST
def traslado_rechazar(request, pk):
    t = _traslado_visible(request, pk)
    try:
        services.rechazar_recepcion(t, request.user, request.empresa, request.POST.get('motivo', ''))
    except ValueError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, 'Traslado rechazado; el stock volvió a la empresa de origen.')
    return _volver(request)


@login_required
@role_required(*ROLES_ENVIO)
@requiere_modulo('inventario')
@require_POST
def traslado_cancelar(request, pk):
    t = _traslado_visible(request, pk)
    try:
        services.cancelar_traslado(t, request.user, request.empresa, request.POST.get('motivo', ''))
    except ValueError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, 'Traslado cancelado; el stock volvió a tu inventario.')
    return _volver(request)


@login_required
@role_required(*ROLES_RECEPCION)
@requiere_modulo('inventario')
@require_POST
def lote_confirmar(request, lote):
    try:
        recibidos = services.confirmar_lote(lote, request.user, request.empresa)
    except ValueError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, f'Lote recibido: {len(recibidos)} producto(s) ya están en tu inventario.')
    return _volver(request)


@login_required
@role_required(*ROLES_RECEPCION)
@requiere_modulo('inventario')
@require_POST
def lote_rechazar(request, lote):
    try:
        rechazados = services.rechazar_lote(lote, request.user, request.empresa, request.POST.get('motivo', ''))
    except ValueError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, f'Lote rechazado ({len(rechazados)} producto(s)); el stock volvió al origen.')
    return _volver(request)


@login_required
@role_required(*ROLES_ENVIO)
@requiere_modulo('inventario')
@require_POST
def lote_cancelar(request, lote):
    try:
        cancelados = services.cancelar_lote(lote, request.user, request.empresa, request.POST.get('motivo', ''))
    except ValueError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, f'Lote cancelado ({len(cancelados)} producto(s)); el stock volvió a tu inventario.')
    return _volver(request)
