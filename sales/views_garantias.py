"""Registro y consulta de garantías de venta. La lógica vive en `sales.garantias`."""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from company.utils import obtener_configuracion_empresa

from . import documentos, garantias, whatsapp
from .models import EnvioVenta, GarantiaVenta
from .tenant_utils import obtener_empresa_actual
from .views_acciones import ROLES_VENTAS, _venta

ESTADOS = [('vigente', 'Vigente'), ('por_vencer', 'Por vencer (30 días)'), ('vencida', 'Vencida'),
           ('reclamada', 'Reclamada'), ('anulada', 'Anulada')]


@login_required
@role_required(*ROLES_VENTAS)
def garantia_nueva(request, pk):
    venta = _venta(request, pk)
    items = [(it, getattr(it, 'garantia', None)) for it in venta.items.select_related('producto')]
    ctx = {'venta': venta, 'items': items, 'meses': garantias.MESES_PERMITIDOS, 'seccion_activa': 'ventas'}
    if request.method == 'POST':
        try:
            espec = {it.pk: request.POST.get(f'meses_{it.pk}') for it, g in items if g is None}
            garantias.crear_garantias(venta, request.user, espec, request.POST.get('condiciones', ''),
                                      request.POST.get('observaciones', ''))
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, 'Garantía registrada.')
            return redirect('sales:garantia_list')
    return render(request, 'sales/garantia_form.html', ctx)


@login_required
@role_required(*ROLES_VENTAS)
def garantia_list(request):
    empresa = obtener_empresa_actual(request)
    qs = GarantiaVenta.objects.filter(empresa=empresa).select_related('producto', 'cliente', 'venta')
    q = request.GET.get('q', '').strip()
    if q:
        filtro = (Q(producto__nombre__icontains=q) | Q(cliente__nombre__icontains=q) | Q(cliente__apellido__icontains=q)
                  | Q(cliente__documento__icontains=q))
        digitos = ''.join(c for c in q if c.isdigit())
        if digitos and len(digitos) < 10:                       # nº de venta (V-00012) o de factura
            filtro |= Q(venta__pk=int(digitos)) | Q(venta__invoice_number=int(digitos))
        qs = qs.filter(filtro)
    estado = request.GET.get('estado', '')
    hoy = timezone.localdate()
    if estado == 'vigente':
        qs = qs.filter(estado='activa', fecha_vencimiento__gt=hoy + timedelta(days=30))
    elif estado == 'por_vencer':
        qs = qs.filter(estado='activa', fecha_vencimiento__gte=hoy, fecha_vencimiento__lte=hoy + timedelta(days=30))
    elif estado == 'vencida':
        qs = qs.filter(estado='activa', fecha_vencimiento__lt=hoy)
    elif estado in ('reclamada', 'anulada'):
        qs = qs.filter(estado=estado)
    params = request.GET.copy()
    params.pop('page', None)
    return render(request, 'sales/garantia_list.html', {
        'pagina': Paginator(qs, 30).get_page(request.GET.get('page')), 'estados': ESTADOS, 'q': q, 'estado': estado,
        'querystring': params.urlencode(), 'seccion_activa': 'ventas'})


def _garantia(request, pk):
    return get_object_or_404(GarantiaVenta.objects.select_related('producto', 'cliente', 'venta'),
                             pk=pk, empresa=obtener_empresa_actual(request))


@login_required
@role_required(*ROLES_VENTAS)
def garantia_detail(request, pk):
    return render(request, 'sales/garantia_detail.html', {'g': _garantia(request, pk), 'seccion_activa': 'ventas'})


@login_required
@role_required(*ROLES_VENTAS)
@require_POST
def garantia_reclamo(request, pk):
    g = _garantia(request, pk)
    try:
        garantias.registrar_reclamo(g, request.user, request.POST.get('observacion', ''))
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, 'Reclamo de garantía registrado.')
    return redirect('sales:garantia_detail', pk=g.pk)


@login_required
@role_required(*ROLES_VENTAS)
@require_POST
def garantia_whatsapp(request, pk):
    """Comparte por WhatsApp (wa.me) la información de la garantía; no bloquea nada."""
    g = _garantia(request, pk)
    cli = g.cliente
    telefono = documentos.normalizar_telefono(request.POST.get('telefono') or cli.celular or cli.telefono)
    if not telefono:
        messages.error(request, 'El cliente no tiene un número de WhatsApp válido.')
        return redirect('sales:garantia_detail', pk=g.pk)
    wa = obtener_configuracion_empresa(g.empresa)['whatsapp_cfg']
    datos = {'cliente': cli.nombre_completo, 'producto': g.producto.nombre,
             'fecha_vencimiento': g.fecha_vencimiento.strftime('%d/%m/%Y')}
    try:
        texto = wa.mensaje_garantia.format(**datos)
    except (KeyError, IndexError, ValueError):
        texto = 'Hola {cliente}, tu garantía para {producto} vence el {fecha_vencimiento}.'.format(**datos)
    if g.condiciones:
        texto += f'\nCondiciones: {g.condiciones}'
    if whatsapp.disponible():
        from .views_acciones import _enviar_whatsapp
        envio = _enviar_whatsapp(EnvioVenta(
            empresa=g.empresa, venta=g.venta, canal=EnvioVenta.Canal.WHATSAPP, contenido=EnvioVenta.Contenido.GARANTIA,
            destinatario=telefono, estado=EnvioVenta.Estado.FALLIDO, usuario=request.user), texto)
        if envio.estado == EnvioVenta.Estado.ENVIADO:
            messages.success(request, f'Garantía enviada por WhatsApp a {telefono}.')
        else:
            messages.error(request, 'No se pudo enviar por WhatsApp. Puedes reintentar desde la venta.')
        return redirect('sales:garantia_detail', pk=g.pk)
    EnvioVenta.objects.create(empresa=g.empresa, venta=g.venta, canal=EnvioVenta.Canal.WHATSAPP,
                              contenido=EnvioVenta.Contenido.GARANTIA, destinatario=telefono,
                              estado=EnvioVenta.Estado.COMPARTIDO, usuario=request.user)
    return redirect(documentos.enlace_whatsapp(telefono, texto))
