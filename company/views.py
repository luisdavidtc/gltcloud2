"""
Vistas de la app company.

Se expone una única vista `company_config` con varias pestañas (una por
sección de configuración). Cada pestaña es un formulario independiente
que se guarda por separado: al enviar un formulario, solo se valida y
guarda la sección correspondiente, sin afectar las demás.

Acceso restringido a administradores.
"""

import os
from decimal import Decimal
from uuid import uuid4

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Sum
from django.utils import timezone
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.decorators import admin_required
from inventory.ia.almacenamiento import ErrorAlmacenamientoIA
from security.privilegios import es_dueno

from .forms import (
    BrandingSettingsForm,
    CompanyForm,
    EmailSettingsForm,
    InvoiceSettingsForm,
    PaymentMethodForm,
    PrintSettingsForm,
    SalesSettingsForm,
    WhatsAppSettingsForm,
)
from . import tesoreria
from .models import Company, PaymentMethod
from .tenant_utils import obtener_empresa_actual
from .utils import obtener_configuracion_empresa

SECCIONES_VALIDAS = (
    'empresa', 'identidad', 'facturacion', 'ventas',
    'impresion', 'whatsapp', 'correo', 'metodos_pago',
)


@admin_required
def company_config(request):
    """Vista de configuración de empresa (pestañas por sección, solo de
    la empresa actual)."""
    empresa_actual = obtener_empresa_actual(request)
    config = obtener_configuracion_empresa(empresa_actual)
    company = config['empresa']
    branding = config['branding']
    facturacion = config['facturacion']
    ventas_cfg = config['ventas_cfg']
    impresion_cfg = config['impresion']
    whatsapp_cfg = config['whatsapp_cfg']
    correo_cfg = config['correo_cfg']

    # Mapa: nombre de sección -> (clase de formulario, instancia del modelo)
    definicion_secciones = {
        'empresa': (CompanyForm, company),
        'identidad': (BrandingSettingsForm, branding),
        'facturacion': (InvoiceSettingsForm, facturacion),
        'ventas': (SalesSettingsForm, ventas_cfg),
        'impresion': (PrintSettingsForm, impresion_cfg),
        'whatsapp': (WhatsAppSettingsForm, whatsapp_cfg),
        'correo': (EmailSettingsForm, correo_cfg),
    }

    tab_activa = request.GET.get('tab', 'empresa')
    if tab_activa not in SECCIONES_VALIDAS:
        tab_activa = 'empresa'

    if request.method == 'POST':
        seccion = request.POST.get('seccion')
        if tab_activa == 'metodos_pago' and seccion == 'desactivar_catalogo_pagos':
            if not es_dueno(request):
                raise PermissionDenied
            cantidad = company.metodos_pago.filter(activo=True).update(activo=False)
            messages.success(request, f'Se desactivaron {cantidad} métodos de pago.')
            return redirect(f"{reverse('company:config')}?tab=metodos_pago")
        if seccion in definicion_secciones:
            form_class, instancia = definicion_secciones[seccion]
            form = form_class(request.POST, request.FILES, instance=instancia)
            if form.is_valid():
                if seccion == 'identidad' and os.getenv('VERCEL') == '1':
                    for campo in ('logo_principal', 'logo_impresion', 'favicon'):
                        archivo = request.FILES.get(campo)
                        if archivo:
                            extension = archivo.name.rpartition('.')[2].lower()
                            extension = extension if extension.isascii() and extension.isalnum() and len(extension) <= 10 else 'img'
                            form.cleaned_data[campo].name = f'r2-{uuid4().hex}.{extension}'
                            getattr(form.instance, campo).name = form.cleaned_data[campo].name
                try:
                    form.save()
                except ErrorAlmacenamientoIA as error:
                    messages.error(request, str(error))
                    return redirect(f"{reverse('company:config')}?tab={seccion}")
                messages.success(request, 'Configuración actualizada correctamente.')
                return redirect(f"{reverse('company:config')}?tab={seccion}")
            messages.error(request, 'Corrige los errores del formulario.')
            # Reemplaza el formulario con errores para mostrarlo en la pestaña correspondiente
            definicion_secciones[seccion] = (form_class, instancia)
            tab_activa = seccion
            forms_finales = {
                nombre: (form if nombre == seccion else clase(instance=inst))
                for nombre, (clase, inst) in definicion_secciones.items()
            }
        else:
            forms_finales = {
                nombre: clase(instance=inst)
                for nombre, (clase, inst) in definicion_secciones.items()
            }
    else:
        forms_finales = {
            nombre: clase(instance=inst)
            for nombre, (clase, inst) in definicion_secciones.items()
        }

    contexto = {
        'onboarding_disponible': es_dueno(request),
        'forms': forms_finales,
        'tab_activa': tab_activa,
        'seccion_activa': 'configuracion_empresa',
    }
    if tab_activa == 'metodos_pago':
        ver_inactivos = request.GET.get('estado') == 'inactivos'
        metodos = list(company.metodos_pago.filter(activo=not ver_inactivos).order_by('orden', 'nombre'))
        for metodo in metodos:
            metodo.saldo_actual = tesoreria.saldo(metodo)
            metodo.form_convenio = PaymentMethodForm(instance=metodo, auto_id=f'metodo_{metodo.pk}_%s')
        contexto['metodos_pago'] = metodos
        contexto['ver_metodos_inactivos'] = ver_inactivos
        contexto['puede_desactivar_catalogo'] = es_dueno(request) and not ver_inactivos and bool(metodos)
        contexto['metodo_pago_form'] = PaymentMethodForm(company=company)
        from sales.forms_cupones import CuponDescuentoForm
        from sales.models import CuponDescuento

        cupones = CuponDescuento.objects.filter(empresa=company.empresa).order_by('codigo')
        contexto['cupones'] = cupones
        seleccion = request.GET.get('cupon', '')
        cupon = None
        if seleccion.isascii() and seleccion.isdecimal() and len(seleccion) < 19:
            cupon = cupones.filter(pk=seleccion).first()
        contexto['cupon_form'] = CuponDescuentoForm(empresa=company.empresa, instance=cupon, auto_id='cupon_%s')
    return render(request, 'company/config.html', contexto)


# ===================== Métodos de pago (CRUD) =====================
#
# A diferencia del resto de secciones (un solo ModelForm 1 a 1 por
# empresa), Métodos de pago administra varias filas (una tabla
# `PaymentMethod` por empresa), así que necesita sus propias vistas de
# crear/editar/activar-desactivar/eliminar/reordenar en vez de encajar
# en `definicion_secciones` de `company_config`.

@admin_required
def payment_method_create(request):
    """Crea un método de pago nuevo para la empresa actual."""
    empresa_actual = obtener_empresa_actual(request)
    company = Company.para_empresa(empresa_actual)
    if request.method == 'POST':
        form = PaymentMethodForm(request.POST, company=company)
        if form.is_valid():
            metodo = form.save(commit=False)
            metodo.company = company
            metodo.orden = company.metodos_pago.count()
            try:
                with transaction.atomic():
                    metodo.save()
            except IntegrityError:
                messages.error(request, 'Ese código ya existe. Revisa los métodos activos e inactivos.')
            else:
                messages.success(request, f'Método de pago "{metodo.nombre}" creado correctamente.')
        else:
            for errores in form.errors.values():
                for error in errores:
                    messages.error(request, error)
    return redirect(f"{reverse('company:config')}?tab=metodos_pago")


@admin_required
@require_POST
def cupon_guardar(request):
    from sales.forms_cupones import CuponDescuentoForm
    from sales.models import CuponDescuento

    empresa = obtener_empresa_actual(request)
    pk = request.POST.get('cupon_id', '')
    destino = f"{reverse('company:config')}?tab=metodos_pago"
    if pk and (not pk.isascii() or not pk.isdecimal() or len(pk) >= 19):
        raise PermissionDenied
    with transaction.atomic():
        cupon = get_object_or_404(CuponDescuento.objects.select_for_update(), empresa=empresa, pk=pk) if pk else None
        form = CuponDescuentoForm(request.POST, empresa=empresa, instance=cupon)
        if form.is_valid():
            try:
                with transaction.atomic():
                    form.save()
            except IntegrityError:
                messages.error(request, 'Ese código ya existe en esta empresa.')
            else:
                messages.success(request, 'Cupón guardado.')
        else:
            for errores in form.errors.values():
                for error in errores:
                    messages.error(request, error)
    return redirect(f'{destino}&cupon={pk}#cupones' if pk else f'{destino}#cupones')


@admin_required
def payment_method_edit(request, pk):
    """Edita un método de pago existente (solo si pertenece a la
    empresa actual)."""
    empresa_actual = obtener_empresa_actual(request)
    metodo = get_object_or_404(PaymentMethod, pk=pk, company__empresa=empresa_actual)
    if request.method == 'POST':
        form = PaymentMethodForm(request.POST, instance=metodo)
        if form.is_valid():
            try:
                with transaction.atomic():
                    form.save()
            except IntegrityError:
                messages.error(request, 'Ese código ya existe. Revisa los métodos activos e inactivos.')
            else:
                messages.success(request, f'Método de pago "{metodo.nombre}" actualizado correctamente.')
        else:
            for errores in form.errors.values():
                for error in errores:
                    messages.error(request, error)
    return redirect(f"{reverse('company:config')}?tab=metodos_pago")


@admin_required
@require_POST
def payment_method_toggle(request, pk):
    """Activa/desactiva un método de pago de la empresa actual. Uno
    inactivo desaparece del modal de pago del POS, pero las facturas ya
    emitidas con él conservan su información."""
    empresa_actual = obtener_empresa_actual(request)
    metodo = get_object_or_404(PaymentMethod, pk=pk, company__empresa=empresa_actual)
    metodo.activo = not metodo.activo
    metodo.save(update_fields=['activo'])
    estado = 'activado' if metodo.activo else 'desactivado'
    messages.success(request, f'Método de pago "{metodo.nombre}" {estado}.')
    return redirect(f"{reverse('company:config')}?tab=metodos_pago")


@admin_required
@require_POST
def payment_method_delete(request, pk):
    """Elimina un método de pago (solo si pertenece a la empresa actual
    y nunca se usó en ninguna venta). Si ya tiene facturas asociadas se
    rechaza y se sugiere desactivarlo, para no romper el historial (ver
    `PaymentMethod.en_uso` y el `on_delete=PROTECT` desde `SalePayment`)."""
    empresa_actual = obtener_empresa_actual(request)
    metodo = get_object_or_404(PaymentMethod, pk=pk, company__empresa=empresa_actual)
    if metodo.en_uso:
        messages.error(
            request,
            f'"{metodo.nombre}" ya se usó en facturas y no se puede eliminar. Desactívalo en su lugar.',
        )
        return redirect(f"{reverse('company:config')}?tab=metodos_pago")
    try:
        nombre = metodo.nombre
        metodo.delete()
        messages.success(request, f'Método de pago "{nombre}" eliminado.')
    except IntegrityError:
        messages.error(request, f'"{metodo.nombre}" no se puede eliminar porque está en uso.')
    return redirect(f"{reverse('company:config')}?tab=metodos_pago")


@admin_required
@require_POST
def payment_method_reorder(request, pk, direccion):
    """Sube o baja un método de pago un puesto en el orden de
    despliegue (solo de la empresa actual)."""
    empresa_actual = obtener_empresa_actual(request)
    metodo = get_object_or_404(PaymentMethod, pk=pk, company__empresa=empresa_actual)
    hermanos = list(metodo.company.metodos_pago.filter(activo=metodo.activo).order_by('orden', 'nombre'))
    posicion = hermanos.index(metodo)

    if direccion == 'subir' and posicion > 0:
        vecino = hermanos[posicion - 1]
    elif direccion == 'bajar' and posicion < len(hermanos) - 1:
        vecino = hermanos[posicion + 1]
    else:
        vecino = None

    if vecino is not None:
        metodo.orden, vecino.orden = vecino.orden, metodo.orden
        metodo.save(update_fields=['orden'])
        vecino.save(update_fields=['orden'])

    estado = '' if metodo.activo else '&estado=inactivos'
    return redirect(f"{reverse('company:config')}?tab=metodos_pago{estado}")


def _resumen_sucursal(empresa):
    """Cifras rápidas de una sucursal para su tarjeta: ventas completadas
    de hoy, referencias activas con stock, y compras confirmadas del mes.
    Solo lectura — nunca modifica nada de la sucursal."""
    from inventory.models import ProductoEmpresa
    from purchases.models import Compra
    from sales.models import Sale

    hoy = timezone.localdate()
    ventas = Sale.objects.filter(
        empresa=empresa, estado=Sale.Estado.COMPLETADA, fecha__date=hoy,
    ).aggregate(total=Sum('total'), n=Count('id'))
    inventario = ProductoEmpresa.objects.filter(
        empresa=empresa, activo=True, stock__gt=0,
    ).aggregate(refs=Count('id'), unidades=Sum('stock'))
    compras = Compra.objects.filter(
        empresa=empresa, estado=Compra.Estado.CONFIRMADA,
        fecha_confirmacion__year=hoy.year, fecha_confirmacion__month=hoy.month,
    ).aggregate(total=Sum('total'), n=Count('id'))
    from inventory.models import TransferenciaInventario
    por_recibir = TransferenciaInventario.objects.filter(
        empresa_destino=empresa, estado=TransferenciaInventario.Estado.PENDIENTE,
    ).count()
    return {
        'por_recibir': por_recibir,
        'ventas_hoy_total': ventas['total'] or Decimal('0'),
        'ventas_hoy_n': ventas['n'] or 0,
        'refs_con_stock': inventario['refs'] or 0,
        'unidades_stock': inventario['unidades'] or 0,
        'compras_mes_total': compras['total'] or Decimal('0'),
        'compras_mes_n': compras['n'] or 0,
    }


@admin_required
def sucursales_lista(request):
    """Configuración → Sucursales: las sucursales de la empresa matriz
    del usuario, cada una con su resumen y el botón "Entrar" (que usa
    `tenants:cambiar_empresa_activa`, validado en backend).

    Se arma a partir de la empresa PROPIA del usuario (`user.empresa`),
    no de `request.empresa`: así la pantalla sigue siendo la misma
    estando dentro de una sucursal (para poder cambiar a otra o volver
    a la principal). Solo un administrador que pertenece a una matriz
    llega aquí — cualquier otro rol/empresa recibe 403.
    """
    usuario = request.user
    matriz = usuario.empresa
    if matriz is None or usuario.role != usuario.Roles.ADMIN:
        raise PermissionDenied
    sucursales = list(usuario.sucursales_gestionadas.order_by('nombre_comercial'))
    tarjetas = [{'empresa': suc, **_resumen_sucursal(suc)} for suc in sucursales]
    return render(request, 'company/sucursales.html', {
        'titulo': 'Sucursales',
        'seccion_activa': 'configuracion_empresa',
        'matriz': matriz,
        'tarjetas': tarjetas,
        'empresa_activa': request.empresa,
    })
