from decimal import Decimal
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from clients.models import ClienteEmpresa
from inventory.models import ProductoEmpresa, TipoIVA
from core.modulos import empresa_tiene_modulo
from .access import exigir
from .calculos import calcular, dinero
from .models import Cotizacion, DetalleCotizacion, ConsecutivoCotizacion

def documento(request, pk, bloquear=False):
    empresa = exigir(request, 'view_cotizacion')
    qs = Cotizacion.objects.filter(empresa=empresa)
    if bloquear: qs = qs.select_for_update()
    return get_object_or_404(qs, pk=pk)

def validar_convertible(cotizacion):
    if cotizacion.estado not in (Cotizacion.Estado.PENDIENTE, Cotizacion.Estado.APROBADA):
        raise ValidationError('La cotización fue rechazada o ya se convirtió.')
    if cotizacion.fecha_validez < timezone.localdate():
        raise ValidationError('La cotización está vencida. Renueva su validez antes de vender.')

@transaction.atomic
def guardar(request, form, formset, pk=None):
    empresa = exigir(request, 'change_cotizacion' if pk else 'add_cotizacion')
    if not form.is_valid() or not formset.is_valid():
        raise ValidationError('Corrige los errores del formulario.')
    if pk:
        cot = documento(request, pk, bloquear=True)
        if cot.estado != Cotizacion.Estado.PENDIENTE:
            raise ValidationError('Solo se pueden editar cotizaciones pendientes.')
    else:
        contador, _ = ConsecutivoCotizacion.objects.get_or_create(empresa=empresa)
        # UPDATE/F evita read-modify-write; no usar MAX(numero)+1.
        ConsecutivoCotizacion.objects.filter(pk=contador.pk).update(ultimo=F('ultimo') + 1)
        contador.refresh_from_db()
        cot = Cotizacion(empresa=empresa, numero=contador.ultimo, vendedor=request.user)
    cliente = form.cleaned_data['cliente']
    if not ClienteEmpresa.objects.filter(empresa=empresa, cliente=cliente, activo=True).exists():
        raise ValidationError('El cliente no está disponible para esta empresa.')
    for campo in ['cliente', 'fecha_validez', 'descuento_porcentaje', 'observaciones']:
        setattr(cot, campo, form.cleaned_data[campo])
    cot._history_user = request.user
    cot.save()
    # Solo este servicio sustituye líneas de una cotización pendiente; historial preservado.
    cot.detalles.all().delete()
    calculos = []
    for f in formset.forms:
        d = f.cleaned_data
        if not d or d.get('DELETE'): continue
        producto = d['producto']
        if not ProductoEmpresa.objects.filter(empresa=empresa, producto=producto, activo=True).exists():
            raise ValidationError('El producto no está disponible para esta empresa.')
        tasa = producto.impuesto_venta_porcentaje if producto.tipo_iva_venta == TipoIVA.GRAVADO else Decimal('0')
        detalle = DetalleCotizacion(cotizacion=cot, producto=producto, descripcion=producto.nombre,
            cantidad=d['cantidad'], precio_unitario=d['precio_unitario'], iva_porcentaje=tasa,
            subtotal=dinero(d['cantidad'] * d['precio_unitario']))
        detalle.full_clean()
        detalle._history_user = request.user
        detalle.save()
        calculos.append((detalle.cantidad, detalle.precio_unitario, tasa))
    for campo, valor in calcular(calculos, cot.descuento_porcentaje).items(): setattr(cot, campo, valor)
    cot.full_clean()
    cot.save()
    return cot

@transaction.atomic
def cambiar_estado(request, pk, estado):
    exigir(request, 'aprobar_cotizacion')
    cot = documento(request, pk, bloquear=True)
    if cot.estado != Cotizacion.Estado.PENDIENTE or estado not in ('aprobada', 'rechazada'):
        raise ValidationError('Transición de estado no permitida.')
    if estado == 'aprobada': validar_convertible(cot)
    cot.estado = estado
    cot._history_user = request.user
    cot.save(update_fields=['estado'])
    return cot

# HOOKS: ejecutar dentro del transaction.atomic EXISTENTE de sale_create.
# Bloquear ANTES de crear Sale y confirmar DESPUÉS de caja/pagos, antes de COMMIT.
def preparar_venta(request, pk):
    empresa = exigir(request, 'convertir_cotizacion')
    if not empresa_tiene_modulo(empresa, 'ventas'):
        raise PermissionDenied('Ventas no está activo para esta empresa.')
    cot = documento(request, pk, bloquear=True)
    validar_convertible(cot)
    if not ClienteEmpresa.objects.filter(empresa=empresa, cliente=cot.cliente, activo=True).exists():
        raise ValidationError('Cliente no disponible.')
    lineas = list(cot.detalles.select_related('producto'))
    if not lineas: raise ValidationError('Cotización sin productos.')
    for linea in lineas:
        p = linea.producto
        tasa = p.impuesto_venta_porcentaje if p.tipo_iva_venta == TipoIVA.GRAVADO else Decimal('0')
        if tasa != linea.iva_porcentaje:
            raise ValidationError('Cambió el impuesto de un producto. Debes revisar la cotización.')
        pe = ProductoEmpresa.objects.select_for_update().filter(empresa=empresa, producto=p, activo=True).first()
        if not pe or pe.stock < linea.cantidad:
            raise ValidationError(f'Stock insuficiente: {linea.descripcion}.')
    # Los valores históricos se toman del servidor, nunca del navegador.
    post = request.POST.copy()
    post['cliente'] = str(cot.cliente_id)
    post['descuento_porcentaje'] = str(cot.descuento_porcentaje)
    post['observaciones'] = cot.observaciones
    post.setlist('producto_id', [str(l.producto_id) for l in lineas])
    post.setlist('cantidad', [str(l.cantidad) for l in lineas])
    post.setlist('precio_unitario', [str(l.precio_unitario) for l in lineas])
    post.setlist('descuento_item', ['0'] * len(lineas))
    return cot, post

def confirmar_venta(request, cot, venta):
    exigir(request, 'convertir_cotizacion')
    if venta.empresa_id != cot.empresa_id or venta.cliente_id != cot.cliente_id:
        raise ValidationError('La venta no corresponde a la cotización.')
    esperado = sorted((l.producto_id,l.cantidad,l.precio_unitario,l.iva_porcentaje) for l in cot.detalles.all())
    real = sorted((l.producto_id,l.cantidad,l.precio_unitario,l.iva_porcentaje) for l in venta.items.all())
    if real != esperado or venta.total != cot.total or venta.iva_valor != cot.iva:
        raise ValidationError('Los importes de la venta no coinciden con la cotización.')
    cot.estado = Cotizacion.Estado.CONVERTIDA
    cot.venta = venta
    cot._history_user = request.user
    cot.full_clean()
    cot.save(update_fields=['estado', 'venta'])
