"""Pantallas de notas crédito / débito de una venta. La lógica vive en `sales.notas`."""

import uuid
from decimal import Decimal, InvalidOperation

from inventory.cantidades import cantidad_decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import role_required
from company.models import PaymentMethod

from . import documentos, notas
from .models import NotaVenta, Sale
from .tenant_utils import obtener_empresa_actual
from .views_acciones import ROLES_VENTAS, _venta

MOTIVOS_CREDITO = [(v, n) for v, n in NotaVenta.Motivo.choices if v != 'intereses']
MOTIVOS_DEBITO = [(v, n) for v, n in NotaVenta.Motivo.choices if v in ('ajuste_precio', 'intereses', 'error_facturacion', 'otro')]


def _metodos(venta):
    return [m for m in PaymentMethod.activos_de(venta.empresa) if m.codigo not in notas.FORMAS_NO_REEMBOLSO]


def _metodo(venta, valor):
    return next((m for m in _metodos(venta) if str(m.pk) == str(valor)), None)


@login_required
@role_required(*ROLES_VENTAS)
def nota_credito_nueva(request, pk):
    from gastronomia.models import ConsumoRecetaPOS

    venta = _venta(request, pk)
    contexto = {'venta': venta, 'filas': notas.pendientes_de_devolver(venta), 'metodos': _metodos(venta),
                'motivos': MOTIVOS_CREDITO, 'seccion_activa': 'ventas', 'token': uuid.uuid4().hex,
                'credito': getattr(venta, 'credito', None), 'detalle': '', 'datos': request.POST}
    contexto['puede_reintegrar_receta'] = ConsumoRecetaPOS.objects.filter(item__venta=venta).exists()
    if request.method == 'POST':
        try:
            if request.POST.get('confirmar') != 'on':
                raise ValueError('Confirma la operación para continuar.')
            devoluciones = {}
            for it, _vend, _dev, _disp in contexto['filas']:
                devoluciones[it.pk] = cantidad_decimal(request.POST.get(f'cant_{it.pk}'), it.producto.unidad_medida)
            nota = notas.crear_nota_credito(
                venta, request.user, devoluciones, request.POST.get('motivo', ''), request.POST.get('detalle', ''),
                metodo=_metodo(venta, request.POST.get('metodo')), reingresa_stock=request.POST.get('reingresa') == 'on',
                token=request.POST.get('token', '')[:40],
                reingresa_receta=request.POST.get('reingresa_receta') == 'on')
        except ValueError as exc:
            messages.error(request, str(exc))
            contexto['token'] = request.POST.get('token') or contexto['token']
        else:
            messages.success(request, f'{nota.numero} emitida por $ {nota.valor:,.0f}. Para un cambio de producto, registra la nueva venta en el POS.')
            return redirect('sales:nota_detail', pk=venta.pk, nota_pk=nota.pk)
    return render(request, 'sales/nota_credito_form.html', contexto)


@login_required
@role_required(*ROLES_VENTAS)
def nota_debito_nueva(request, pk):
    venta = _venta(request, pk)
    contexto = {'venta': venta, 'metodos': _metodos(venta), 'motivos': MOTIVOS_DEBITO, 'seccion_activa': 'ventas',
                'token': uuid.uuid4().hex, 'credito': getattr(venta, 'credito', None), 'datos': request.POST}
    if request.method == 'POST':
        try:
            if request.POST.get('confirmar') != 'on':
                raise ValueError('Confirma la operación para continuar.')
            try:
                valor = Decimal(request.POST.get('valor', '').replace(',', '.'))
            except InvalidOperation:
                raise ValueError('Indica el valor de la nota débito.')
            nota = notas.crear_nota_debito(
                venta, request.user, valor, request.POST.get('motivo', ''), request.POST.get('detalle', ''),
                metodo=_metodo(venta, request.POST.get('metodo')), token=request.POST.get('token', '')[:40])
        except ValueError as exc:
            messages.error(request, str(exc))
            contexto['token'] = request.POST.get('token') or contexto['token']
        else:
            messages.success(request, f'{nota.numero} emitida por $ {nota.valor:,.0f}.')
            return redirect('sales:nota_detail', pk=venta.pk, nota_pk=nota.pk)
    return render(request, 'sales/nota_debito_form.html', contexto)


def _nota(request, pk, nota_pk):
    venta = _venta(request, pk)
    return venta, get_object_or_404(NotaVenta.objects.select_related('metodo_pago', 'usuario'), pk=nota_pk, venta=venta)


@login_required
@role_required(*ROLES_VENTAS)
def nota_detail(request, pk, nota_pk):
    venta, nota = _nota(request, pk, nota_pk)
    return render(request, 'sales/nota_detail.html', {
        'venta': venta, 'nota': nota, 'items': nota.items.select_related('producto'), 'seccion_activa': 'ventas'})


@login_required
@role_required(*ROLES_VENTAS)
def nota_pdf(request, pk, nota_pk):
    venta, nota = _nota(request, pk, nota_pk)
    r = HttpResponse(documentos.pdf_nota(nota), content_type='application/pdf')
    r['Content-Disposition'] = f'attachment; filename="{nota.numero}.pdf"'
    return r
