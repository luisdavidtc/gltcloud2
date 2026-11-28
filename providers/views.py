"""
Vistas de la app providers: CRUD de proveedores, activar/inactivar,
buscador, filtros, exportar a Excel e historial de cambios.

Entrega 2 del plan multiempresa (ver /tenants/ROADMAP.md): cada vista
resuelve la empresa actual con `providers.tenant_utils.obtener_empresa_actual`,
filtra listado y exportación por esa empresa, asigna esa empresa a los
proveedores que crea, y busca el objeto a ver/editar/eliminar/activar
**ya filtrado por empresa** (`get_object_or_404(Proveedor, pk=pk, empresa=empresa)`)
— así, aunque alguien cambie el número en la URL, es imposible acceder a
un proveedor de otra empresa (404), igual que en `inventory` (Entrega 1)
y `clients` (Entrega 2).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import role_required
from core.excel import exportar_a_excel
from core.modulos import requiere_modulo
from core.permissions import permission_required_ui

from .forms import ProveedorForm, ProveedorRapidoForm
from .models import Proveedor
from .tenant_utils import obtener_empresa_actual

# Mismos roles que administran Ventas: en este ERP las compras y sus
# proveedores son gestionados por administración/vendedores; el
# técnico solo tiene los módulos de servicio.
# Mismos roles que administran Ventas más el rol 'compras' (agregado en
# la Fase B del plan multiempresa): en este ERP las compras y sus
# proveedores son gestionados por administración/vendedores/compras;
# el técnico solo tiene los módulos de servicio.
ROLES_COMPRAS = ('admin', 'vendedor', 'compras')


def _aplicar_filtros(request, queryset):
    """Filtros compartidos entre el listado y la exportación a Excel,
    para que 'exportar' siempre refleje exactamente lo que se está viendo.
    El queryset que recibe ya debe venir filtrado por empresa (lo hace
    cada vista antes de llamar a esta función)."""
    busqueda = request.GET.get('q', '').strip()
    if busqueda:
        queryset = queryset.filter(
            Q(razon_social__icontains=busqueda)
            | Q(nombre_comercial__icontains=busqueda)
            | Q(nit__icontains=busqueda)
            | Q(documento__icontains=busqueda)
            | Q(persona_contacto__icontains=busqueda)
        )

    estado = request.GET.get('estado', '').strip()
    if estado in dict(Proveedor.Estado.choices):
        queryset = queryset.filter(estado=estado)

    ciudad = request.GET.get('ciudad', '').strip()
    if ciudad:
        queryset = queryset.filter(ciudad__icontains=ciudad)

    return queryset, busqueda, estado, ciudad


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('proveedores')
def provider_list(request):
    """Listado de proveedores con búsqueda, filtros y paginación (solo de
    la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    queryset, busqueda, estado, ciudad = _aplicar_filtros(request, Proveedor.objects.filter(empresa=empresa))

    paginator = Paginator(queryset, 20)
    pagina = paginator.get_page(request.GET.get('page'))

    contexto = {
        'proveedores': pagina,
        'busqueda': busqueda,
        'estado_filtro': estado,
        'ciudad_filtro': ciudad,
        'estados': Proveedor.Estado.choices,
        'seccion_activa': 'proveedores',
    }
    return render(request, 'providers/provider_list.html', contexto)


@login_required
@role_required(*ROLES_COMPRAS)
def provider_export_excel(request):
    """Exporta a Excel el listado de proveedores (solo de la empresa
    actual) con los mismos filtros aplicados en la pantalla."""
    empresa = obtener_empresa_actual(request)
    queryset, _, _, _ = _aplicar_filtros(request, Proveedor.objects.filter(empresa=empresa))

    encabezados = [
        'Razón social', 'Nombre comercial', 'NIT/RUT', 'Documento',
        'Persona de contacto', 'Cargo', 'Teléfono', 'Celular', 'WhatsApp',
        'Correo', 'Dirección', 'Ciudad', 'Departamento', 'País',
        'Página web', 'Estado', 'Observaciones', 'Fecha de creación',
    ]
    filas = [
        [
            p.razon_social, p.nombre_comercial, p.nit, p.documento,
            p.persona_contacto, p.cargo_contacto, p.telefono, p.celular,
            p.whatsapp, p.correo, p.direccion, p.ciudad, p.departamento,
            p.pais, p.pagina_web, p.get_estado_display(), p.observaciones,
            p.fecha_creacion.strftime('%d/%m/%Y %H:%M') if p.fecha_creacion else '',
        ]
        for p in queryset
    ]
    return exportar_a_excel('proveedores', encabezados, filas, nombre_hoja='Proveedores')


@login_required
@role_required(*ROLES_COMPRAS)
def provider_detail(request, pk):
    """Detalle de un proveedor, con su historial de cambios (solo si
    pertenece a la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    proveedor = get_object_or_404(Proveedor, pk=pk, empresa=empresa)
    contexto = {
        'proveedor': proveedor,
        'enlace_whatsapp': proveedor.enlace_whatsapp(
            f'Hola {proveedor.persona_contacto or proveedor.nombre_comercial}, te escribimos desde el ERP.'
        ),
        'historial': proveedor.historial.select_related('history_user').all()[:30],
        'seccion_activa': 'proveedores',
    }
    from core.modulos import empresa_tiene_modulo
    from security.privilegios import tiene_permiso

    if empresa_tiene_modulo(empresa, 'compras') and tiene_permiso(request, 'compras.ver'):
        from purchases.models import Compra

        compras = Compra.objects.filter(empresa=empresa, proveedor=proveedor, estado=Compra.Estado.CONFIRMADA)
        importes = compras.aggregate(total=Sum('total'), saldo=Sum('cuenta_por_pagar__saldo_pendiente'))
        saldo, total = importes['saldo'] or 0, importes['total'] or 0
        contexto['resumen_compras'] = {
            'total': total, 'saldo': saldo, 'pagado': total - saldo,
            'pendientes': compras.filter(cuenta_por_pagar__saldo_pendiente__gt=0).count(),
        }
    return render(request, 'providers/provider_detail.html', contexto)


@login_required
@role_required(*ROLES_COMPRAS)
def provider_create(request):
    """Crear un nuevo proveedor (queda asignado a la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    if request.method == 'POST':
        form = ProveedorForm(request.POST, empresa=empresa)
        if form.is_valid():
            proveedor = form.save(commit=False)
            proveedor.empresa = empresa
            proveedor.creado_por = request.user
            proveedor.modificado_por = request.user
            proveedor.save()
            messages.success(request, f'Proveedor "{proveedor}" creado correctamente.')
            return redirect('providers:provider_detail', pk=proveedor.pk)
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = ProveedorForm(empresa=empresa)
    contexto = {'form': form, 'titulo': 'Nuevo proveedor', 'seccion_activa': 'proveedores'}
    return render(request, 'providers/provider_form.html', contexto)


@login_required
@role_required(*ROLES_COMPRAS)
def provider_update(request, pk):
    """Editar un proveedor existente (solo si pertenece a la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    proveedor = get_object_or_404(Proveedor, pk=pk, empresa=empresa)
    if request.method == 'POST':
        form = ProveedorForm(request.POST, instance=proveedor, empresa=empresa)
        if form.is_valid():
            proveedor = form.save(commit=False)
            proveedor.modificado_por = request.user
            proveedor.save()
            messages.success(request, f'Proveedor "{proveedor}" actualizado correctamente.')
            return redirect('providers:provider_detail', pk=proveedor.pk)
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = ProveedorForm(instance=proveedor, empresa=empresa)
    contexto = {
        'form': form,
        'titulo': f'Editar proveedor: {proveedor}',
        'proveedor': proveedor,
        'seccion_activa': 'proveedores',
    }
    return render(request, 'providers/provider_form.html', contexto)


@login_required
@role_required(*ROLES_COMPRAS)
@permission_required_ui('providers.delete_proveedor')
def provider_delete(request, pk):
    """Eliminar un proveedor (solo si pertenece a la empresa actual y no
    tiene compras asociadas)."""
    empresa = obtener_empresa_actual(request)
    proveedor = get_object_or_404(Proveedor, pk=pk, empresa=empresa)
    if request.method == 'POST':
        if not proveedor.puede_eliminarse():
            messages.error(
                request,
                f'No se puede eliminar "{proveedor}": tiene compras asociadas.',
            )
            return redirect('providers:provider_detail', pk=proveedor.pk)
        nombre = str(proveedor)
        proveedor.delete()
        messages.success(request, f'Proveedor "{nombre}" eliminado correctamente.')
        return redirect('providers:provider_list')
    contexto = {'proveedor': proveedor, 'seccion_activa': 'proveedores'}
    return render(request, 'providers/provider_confirm_delete.html', contexto)


@login_required
@role_required(*ROLES_COMPRAS)
def provider_toggle_estado(request, pk):
    """Activa/inactiva un proveedor con un clic (solo si pertenece a la
    empresa actual)."""
    empresa = obtener_empresa_actual(request)
    proveedor = get_object_or_404(Proveedor, pk=pk, empresa=empresa)
    if request.method == 'POST':
        proveedor.estado = (
            Proveedor.Estado.INACTIVO if proveedor.estado == Proveedor.Estado.ACTIVO
            else Proveedor.Estado.ACTIVO
        )
        proveedor.modificado_por = request.user
        proveedor.save(update_fields=['estado', 'modificado_por', 'fecha_actualizacion'])
        messages.success(
            request, f'Proveedor "{proveedor}" marcado como {proveedor.get_estado_display()}.',
        )
    return redirect('providers:provider_detail', pk=proveedor.pk)


@login_required
@role_required(*ROLES_COMPRAS)
def provider_create_ajax(request):
    """Crear un proveedor por AJAX desde el modal rápido (JSON). Misma
    respuesta que `clients.views.client_create_ajax`: `{'ok': True, ...}` o
    `{'ok': False, 'errores': {campo: [mensajes]}}`. Queda asignado a la
    empresa actual y con el usuario creador, igual que `provider_create`."""
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Método no permitido.'}, status=405)

    empresa = obtener_empresa_actual(request)
    form = ProveedorRapidoForm(request.POST, empresa=empresa)
    if form.is_valid():
        proveedor = form.save(commit=False)
        proveedor.empresa = empresa
        proveedor.creado_por = request.user
        proveedor.modificado_por = request.user
        proveedor.save()
        return JsonResponse({
            'ok': True,
            'proveedor': {
                'id': proveedor.pk, 'nombre': str(proveedor),
                'razon_social': proveedor.razon_social, 'nit': proveedor.nit,
            },
        })
    errores = {campo: [str(e) for e in lista] for campo, lista in form.errors.items()}
    return JsonResponse({'ok': False, 'errores': errores}, status=400)

