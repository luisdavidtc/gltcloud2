"""Destinos del ERP que pueden fijarse en la barra superior."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from core.modulos import modulos_activos_codigos
from security.privilegios import URL_A_PERMISO, tiene_permiso


PREDETERMINADOS = ('pos', 'compras', 'reparaciones', 'reportes')
DESTINOS = (
    ('pos', 'ventas', 'POS', 'shop', ('sales:sale_create',)),
    ('compras', 'compras', 'Compras', 'cart-plus', (
        'purchases:gestion', 'purchases:purchase_create', 'purchases:orden_list', 'purchases:recepcion_list',
    )),
    ('reparaciones', 'reparaciones', 'Servicio Técnico', 'tools', ('repairs:order_list', 'repairs:order_create')),
    ('reportes', 'reportes', 'Reportes', 'graph-up', ('reports:index',)),
    ('inicio', None, 'Inicio', 'speedometer2', ('dashboard:index',)),
    ('ventas', 'ventas', 'Historial de ventas', 'clock-history', ('sales:sale_list',)),
    ('inventario', 'inventario', 'Inventario', 'box-seam', ('inventory:product_list',)),
    ('cotizaciones', 'cotizaciones', 'Cotizaciones', 'file-earmark-text', ('cotizaciones:listado',)),
    ('clientes', 'clientes', 'Clientes', 'people', ('clients:client_list',)),
    ('proveedores', 'proveedores', 'Proveedores', 'truck', ('providers:provider_list',)),
    ('creditos', 'creditos', 'Créditos', 'credit-card', ('creditos:credito_list',)),
    ('caja', 'caja', 'Apertura de caja', 'cash-coin', ('cashregister:cash_status',)),
    ('ingresos', 'ingresos', 'Ingresos', 'box-arrow-in-down', (
        'ingresos_egresos:ingreso_list', 'ingresos_egresos:ingreso_create',
    )),
    ('egresos', 'egresos', 'Egresos', 'box-arrow-up', (
        'ingresos_egresos:gasto_list', 'ingresos_egresos:gasto_create',
    )),
    ('contabilidad', 'contabilidad', 'Contabilidad', 'calculator', ('accounting:dashboard',)),
    ('nomina', 'nomina', 'Nómina', 'people-fill', ('nomina:dashboard',)),
    ('tienda_online', 'tienda_online', 'Tienda Online', 'shop-window', ('tienda:resumen',)),
    ('domicilios_glt', 'domicilios_glt', 'Domicilios GLT', 'truck', ('tienda:domicilios_panel',)),
    ('gestion_municipal', 'gestion_municipal', 'Gestión Municipal', 'bank2', ('municipal:inicio',)),
    ('usuarios', None, 'Usuarios', 'person-gear', ('accounts:user_list',)),
    ('configuracion', None, 'Configuración', 'gear', ('company:config',)),
    ('seguridad', None, 'Seguridad', 'shield-lock', ('security:config',)),
)


def catalogo(request, activos):
    if not request.user.is_authenticated or not getattr(request, 'empresa', None):
        return {}
    disponibles = {}
    for codigo, modulo, nombre, icono, rutas in DESTINOS:
        if modulo and modulo not in activos:
            continue
        if codigo == 'domicilios_glt' and not (
            request.user.is_superuser or getattr(request, 'rol_en_empresa', None) == 'admin'
        ):
            continue
        for ruta in rutas:
            permiso = 'tienda.ajustes' if codigo == 'domicilios_glt' else URL_A_PERMISO.get(ruta)
            if permiso and not tiene_permiso(request, permiso):
                continue
            disponibles[codigo] = {
                'codigo': codigo, 'nombre': nombre, 'icono': icono, 'url': reverse(ruta),
                'abre_caja': codigo == 'caja',
            }
            break
    return disponibles


def seleccion(usuario):
    return usuario.accesos_rapidos if usuario.accesos_rapidos is not None else PREDETERMINADOS


@login_required
@require_http_methods(['GET', 'POST'])
def personalizar(request):
    if not getattr(request, 'empresa', None):
        raise PermissionDenied
    disponibles = catalogo(request, modulos_activos_codigos(request))
    actual = seleccion(request.user)
    volver = request.POST.get('volver') if request.method == 'POST' else request.GET.get('volver')
    if not volver or not volver.startswith('/') or not url_has_allowed_host_and_scheme(
        volver, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        volver = reverse('dashboard:index')
    if request.method == 'POST':
        codigos = request.POST.getlist('acceso')
        if len(codigos) != len(set(codigos)) or any(codigo not in disponibles for codigo in codigos):
            messages.error(request, 'Revisa la selección. Uno de los accesos ya no está disponible o está repetido.')
        else:
            # Conserva preferencias de módulos disponibles en otras empresas.
            request.user.accesos_rapidos = codigos + [codigo for codigo in actual if codigo not in disponibles]
            request.user.save(update_fields=['accesos_rapidos'])
            messages.success(request, 'Accesos rápidos guardados.')
            return redirect(volver)
    return render(request, 'accounts/accesos_rapidos.html', {
        'seleccionados': [disponibles[codigo] for codigo in actual if codigo in disponibles],
        'opciones': disponibles.values(),
        'volver': volver,
    })
