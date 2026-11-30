import uuid
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Min, Q, Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST, require_safe

from accounts.decorators import role_required
from company.utils import obtener_configuracion_empresa
from core.excel import exportar_a_excel
from core.modulos import requiere_modulo
from inventory.models import Category
from providers.models import Proveedor
from reports.pdf import generar_pdf_reporte

from . import anulaciones, pagos
from .models import ActivoFijoCompra, AdjuntoCompra, Compra
from .tenant_utils import obtener_empresa_actual
from .views import ROLES_COMPRAS


class AbonoForm(forms.Form):
    valor = forms.DecimalField(min_value=Decimal('0.01'), max_digits=14, decimal_places=2,
                               widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}))
    metodo = forms.ModelChoiceField(queryset=None, label='Método de pago',
                                    widget=forms.Select(attrs={'class': 'form-select'}))
    nota = forms.CharField(max_length=200, required=False, widget=forms.TextInput(attrs={'class': 'form-control'}))
    referencia = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, *args, empresa, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['metodo'].queryset = pagos.metodos(empresa, usuario)


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
@require_safe
def panel(request):
    empresa = obtener_empresa_actual(request)
    hoy = timezone.localdate()
    compras = Compra.objects.filter(empresa=empresa, estado=Compra.Estado.CONFIRMADA).annotate(
        fecha_reporte=Coalesce('fecha_documento', 'fecha_confirmacion__date', 'fecha__date'),
    )
    proveedor_id = request.GET.get('proveedor', '')
    categoria_id = request.GET.get('categoria', '')
    metodo_id = request.GET.get('metodo', '')
    producto = request.GET.get('producto', '').strip()
    estado = request.GET.get('pago', '')
    proveedores = Proveedor.objects.filter(empresa=empresa).order_by('razon_social')
    metodos = pagos.metodos(empresa, request.user)
    categorias = Category.objects.filter(empresa=empresa).order_by('nombre')
    errores = []
    try:
        inicio, fin = request.GET.get('desde'), request.GET.get('hasta')
        desde = parse_date(inicio) if inicio else hoy.replace(day=1)
        hasta = parse_date(fin) if fin else hoy
        if not inicio and request.GET.get('historial') == '1' and proveedor_id.isascii() and proveedor_id.isdigit() and len(proveedor_id) < 19:
            desde = compras.filter(proveedor_id=proveedor_id).aggregate(primera=Min('fecha_reporte'))['primera'] or desde
        if not desde or not hasta or hasta < desde:
            raise ValueError
    except ValueError:
        desde, hasta = hoy.replace(day=1), hoy
        errores.append('Revisa las fechas del período.')
    periodo = compras.filter(fecha_reporte__range=(desde, hasta))
    if proveedor_id:
        periodo = periodo.filter(proveedor_id__in=proveedores.filter(pk=proveedor_id).values('pk')) if proveedor_id.isascii() and proveedor_id.isdigit() and len(proveedor_id) < 19 else periodo.none()
    if categoria_id:
        if categoria_id.isascii() and categoria_id.isdigit() and len(categoria_id) < 19:
            periodo = periodo.filter(items__producto__categoria_id__in=categorias.filter(pk=categoria_id).values('pk'))
        else:
            periodo = periodo.none()
    if metodo_id:
        if metodo_id.isascii() and metodo_id.isdigit() and len(metodo_id) < 19:
            metodo = metodos.filter(pk=metodo_id).first()
            if metodo:
                contado = Q(metodo_pago=metodo)
                if metodo.codigo == 'efectivo':
                    contado |= Q(metodo_pago__isnull=True, forma_pago=Compra.FormaPago.CONTADO)
                periodo = periodo.filter(contado | Q(
                    cuenta_por_pagar__abonos__metodo=metodo,
                    cuenta_por_pagar__abonos__reversa_de__isnull=True,
                    cuenta_por_pagar__abonos__reversa__isnull=True,
                ))
            else:
                periodo = periodo.none()
        else:
            periodo = periodo.none()
    if producto:
        periodo = periodo.filter(Q(items__producto__nombre__icontains=producto) | Q(items__producto__codigo__icontains=producto))
    if estado == 'vencida':
        periodo = periodo.filter(cuenta_por_pagar__saldo_pendiente__gt=0, cuenta_por_pagar__fecha_vencimiento__lt=hoy)
    elif estado == 'proxima':
        periodo = periodo.filter(cuenta_por_pagar__saldo_pendiente__gt=0,
                                 cuenta_por_pagar__fecha_vencimiento__range=(hoy, hoy + timedelta(days=7)))
    elif estado == 'pendiente':
        periodo = periodo.filter(cuenta_por_pagar__saldo_pendiente__gt=0)
    elif estado == 'pagada':
        periodo = periodo.filter(estado_pago=Compra.EstadoPago.PAGADA)
    if errores:
        periodo = periodo.none()
    periodo = compras.filter(pk__in=periodo.order_by().values('pk')).select_related(
        'proveedor', 'metodo_pago', 'cuenta_por_pagar',
    ).order_by('-fecha_reporte', '-pk')
    indicadores = periodo.aggregate(total=Sum('total'), iva=Sum('iva_valor'),
                                    saldo=Sum('cuenta_por_pagar__saldo_pendiente'))
    indicadores.update({
        'pendientes': periodo.filter(cuenta_por_pagar__saldo_pendiente__gt=0).count(),
        'pagadas': periodo.filter(estado_pago=Compra.EstadoPago.PAGADA).count(),
        'vencidas': periodo.filter(cuenta_por_pagar__saldo_pendiente__gt=0,
                                   cuenta_por_pagar__fecha_vencimiento__lt=hoy).count(),
        'mes': compras.filter(fecha_reporte__range=(hoy.replace(day=1), hoy)).aggregate(total=Sum('total'))['total'],
        'proveedores': proveedores.filter(estado=Proveedor.Estado.ACTIVO).count(),
    })
    exportar = request.GET.get('exportar')
    if exportar in ('excel', 'pdf') and not errores:
        columnas = ['Fecha', 'Compra', 'Documento', 'Proveedor', 'Base', 'IVA', 'Otros imp.', 'Total', 'Saldo', 'Vence']
        filas = []
        for compra in periodo.iterator():
            cuenta = getattr(compra, 'cuenta_por_pagar', None)
            documento = compra.numero_factura_proveedor
            proveedor = str(compra.proveedor)
            if exportar == 'excel':
                documento, proveedor = [("'" + valor if valor.lstrip().startswith(('=', '+', '-', '@')) else valor)
                                       for valor in (documento, proveedor)]
            filas.append([
                compra.fecha_reporte, compra.numero, documento, proveedor, compra.base_gravable, compra.iva_valor,
                compra.otros_impuestos, compra.total, cuenta.saldo_pendiente if cuenta else 0,
                cuenta.fecha_vencimiento if cuenta else None,
            ])
        if exportar == 'excel':
            return exportar_a_excel('compras', columnas, filas)
        return generar_pdf_reporte(
            'Reporte de compras', obtener_configuracion_empresa(empresa), columnas,
            [[str(celda) if celda is not None else '—' for celda in fila] for fila in filas],
            'compras', subtitulo=f'{desde:%d/%m/%Y} al {hasta:%d/%m/%Y}', apaisado=True,
        )
    evolucion = periodo.order_by().annotate(mes=TruncMonth('fecha_reporte')).values('mes').annotate(
        total=Sum('total'),
    ).order_by('mes')
    distribucion = periodo.order_by().values('proveedor_id', 'proveedor__razon_social').annotate(
        total=Sum('total'),
    ).order_by('-total')[:10]
    return render(request, 'purchases/gestion.html', {
        'seccion_activa': 'compras', 'indicadores': indicadores, 'errores': errores,
        'proveedores': proveedores, 'metodos': metodos, 'categorias': categorias,
        'desde': desde, 'hasta': hasta, 'hoy': hoy, 'proxima': hoy + timedelta(days=7),
        'compras': Paginator(periodo, 20).get_page(request.GET.get('page')),
        'graficas': {'meses': [[fila['mes'].strftime('%m/%Y'), float(fila['total'])] for fila in evolucion],
                     'proveedores': [[fila['proveedor__razon_social'], float(fila['total'])] for fila in distribucion]},
    })


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
@require_POST
def abono(request, pk):
    empresa = obtener_empresa_actual(request)
    get_object_or_404(Compra, empresa=empresa, pk=pk)
    form = AbonoForm(request.POST, empresa=empresa, usuario=request.user)
    if form.is_valid():
        try:
            _, nuevo = pagos.registrar(empresa, request.user, pk, **form.cleaned_data)
            messages.success(request, 'Abono registrado.' if nuevo else 'El abono ya estaba registrado.')
        except ValueError as error:
            messages.error(request, str(error))
    else:
        for error in form.errors.values():
            messages.error(request, ' '.join(error))
    return redirect('purchases:purchase_detail', pk=pk)


@login_required
@role_required('admin')
@requiere_modulo('compras')
@require_POST
def reversa(request, pk, abono_pk):
    empresa = obtener_empresa_actual(request)
    get_object_or_404(Compra, empresa=empresa, pk=pk)
    try:
        pagos.registrar(empresa, request.user, pk, valor=None, metodo=None, reversa_id=abono_pk,
                        nota=request.POST.get('motivo', ''), referencia=uuid.uuid4())
        messages.success(request, 'Abono anulado. Se registró la reversa y se actualizó el saldo.')
    except ValueError as error:
        messages.error(request, str(error))
    return redirect('purchases:purchase_detail', pk=pk)


@login_required
@role_required('admin')
@requiere_modulo('compras')
@require_POST
def anular_confirmada(request, pk):
    empresa = obtener_empresa_actual(request)
    get_object_or_404(Compra, empresa=empresa, pk=pk)
    try:
        anulaciones.anular(empresa, request.user, pk, request.POST.get('motivo', ''))
        messages.success(request, 'Compra anulada. Se registraron los movimientos de reversa.')
    except ValueError as error:
        messages.error(request, str(error))
    return redirect('purchases:purchase_detail', pk=pk)


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
@require_safe
def activos(request):
    empresa = obtener_empresa_actual(request)
    registros = ActivoFijoCompra.objects.filter(empresa=empresa).select_related('item__producto', 'item__compra__proveedor')
    busqueda = request.GET.get('q', '').strip()
    if busqueda:
        registros = registros.filter(Q(item__producto__nombre__icontains=busqueda) | Q(item__producto__codigo__icontains=busqueda))
    return render(request, 'purchases/activos.html', {
        'seccion_activa': 'compras', 'activos': Paginator(registros, 25).get_page(request.GET.get('page')),
    })


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
@require_safe
def adjunto(request, pk):
    documento = get_object_or_404(
        AdjuntoCompra.objects.select_related('compra__escaneo_factura'),
        pk=pk, compra__empresa=obtener_empresa_actual(request),
    )
    escaneo = getattr(documento.compra, 'escaneo_factura', None)
    nombre_original = escaneo.nombre_archivo if escaneo and escaneo.archivo.name == documento.archivo.name else ''
    if nombre_original and escaneo.contenido_archivo is not None:
        return FileResponse(BytesIO(escaneo.contenido_archivo), as_attachment=True, filename=nombre_original)
    try:
        archivo = documento.archivo.open('rb')
    except (FileNotFoundError, ValueError) as error:
        raise Http404 from error
    return FileResponse(archivo, as_attachment=True, filename=nombre_original)
