from xml.sax.saxutils import escape

from django import forms
from django.contrib import messages
from django.db import IntegrityError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import admin_required
from accounting.models import CuentaContable
from company.utils import obtener_configuracion_empresa
from core.modulos import requiere_modulo
from reports.pdf import generar_pdf_reporte

from .comisiones import anulada, comisiones_con_estado, estado_comision, liquidar, metodos_comision, nombre_origen
from .forms import TecnicoServicioForm
from .models import LiquidacionComision, TecnicoServicio
from .tenant_utils import obtener_empresa_actual


@admin_required
@requiere_modulo('reparaciones')
def tecnicos(request):
    empresa = obtener_empresa_actual(request)
    lista = TecnicoServicio.objects.filter(empresa=empresa)
    identificador = request.POST.get('tecnico') if request.method == 'POST' else request.GET.get('editar')
    instancia = get_object_or_404(lista, pk=identificador) if identificador else None
    form = TecnicoServicioForm(
        request.POST if request.method == 'POST' else None, empresa=empresa, instance=instancia,
    )
    if request.method == 'POST' and form.is_valid():
        tecnico = form.save(commit=False)
        tecnico.empresa = empresa
        try:
            tecnico.save()
        except IntegrityError:
            form.add_error('nombre', 'Ya existe un técnico con este nombre.')
        else:
            messages.success(request, 'Técnico guardado.')
            return redirect(reverse('accounts:user_list') + '?tab=tecnicos')
    return render(request, 'accounts/user_list.html', {
        'tab_tecnicos': True, 'tecnicos': lista.select_related('categoria'),
        'tecnico_form': form, 'tecnico_editado': instancia,
    })


class FiltroComisiones(forms.Form):
    tecnico = forms.ModelChoiceField(queryset=TecnicoServicio.objects.none(), required=False)
    desde = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tecnico'].queryset = TecnicoServicio.objects.filter(empresa=empresa)
        self.fields['tecnico'].widget.attrs['class'] = 'form-select'
        for nombre in ('desde', 'hasta'):
            self.fields[nombre].widget.attrs['class'] = 'form-control'


@admin_required
@requiere_modulo('reparaciones')
def comisiones(request):
    empresa = obtener_empresa_actual(request)
    filtro = FiltroComisiones(request.GET or None, empresa=empresa)
    tecnico = filtro.cleaned_data.get('tecnico') if filtro.is_valid() else None
    filas, pagos, saldo_ajustes = [], [], 0
    if tecnico:
        qs = comisiones_con_estado(tecnico).prefetch_related('descuentos').order_by('-pk')
        for comision in qs:
            estado = estado_comision(comision)
            if comision.liquidacion_id and anulada(comision):
                saldo_ajustes += comision.valor - sum(d.valor for d in comision.descuentos.all())
            fecha = timezone.localdate(comision.orden.venta.fecha)
            desde, hasta = filtro.cleaned_data['desde'], filtro.cleaned_data['hasta']
            if (not desde or fecha >= desde) and (not hasta or fecha <= hasta):
                filas.append((comision, estado))
        pagos = tecnico.liquidaciones.select_related('asiento').order_by('-pk')
    cuentas = CuentaContable.objects.filter(empresa=empresa, activa=True, acepta_movimiento=True)
    return render(request, 'repairs/comisiones.html', {
        'filtro': filtro, 'tecnico': tecnico, 'filas': filas,
        'pagos': pagos, 'saldo_ajustes': saldo_ajustes,
        'puede_liquidar': any(estado == 'Disponible' for _, estado in filas),
        'metodos': [(metodo.pk, nombre_origen(metodo)) for metodo in metodos_comision(empresa)],
        'cuentas_pago': cuentas.filter(Q(codigo__startswith='1105') | Q(codigo__startswith='1110')),
        'cuentas_gasto': cuentas.filter(clase='5'),
        'seccion_activa': 'servicio',
    })


@admin_required
@requiere_modulo('reparaciones')
@require_POST
def pagar_comisiones(request, pk):
    empresa = obtener_empresa_actual(request)
    tecnico = get_object_or_404(TecnicoServicio, empresa=empresa, pk=pk)
    ids = request.POST.getlist('comision')
    opciones = [request.POST.get(nombre, '') for nombre in ('metodo', 'cuenta', 'gasto')]
    try:
        if not all(x.isascii() and x.isdigit() and len(x) <= 18 for x in ids):
            raise ValueError('Selecciona comisiones válidas.')
        if any(x and not (x.isascii() and x.isdigit() and len(x) <= 18) for x in opciones):
            raise ValueError('Selecciona un origen y cuentas contables válidos.')
        pago = liquidar(empresa, request.user, tecnico.pk, {int(x) for x in ids}, *opciones)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(reverse('repairs:comisiones') + f'?tecnico={tecnico.pk}')
    return redirect('repairs:comprobante_comision', pk=pago.pk)


@admin_required
@requiere_modulo('reparaciones')
def comprobante_comision(request, pk):
    empresa = obtener_empresa_actual(request)
    pago = get_object_or_404(LiquidacionComision, pk=pk, tecnico__empresa=empresa)
    config = obtener_configuracion_empresa(empresa)
    simbolo = config['empresa'].simbolo_moneda or '$'

    def moneda(valor):
        return f'{simbolo} {valor:,.2f}'

    filas = [
        [comision.orden.numero_orden, 'Comisión', moneda(comision.base),
         f'{comision.porcentaje:.2f} %', moneda(comision.valor)]
        for comision in pago.comisiones.select_related('orden').order_by('pk')
    ]
    filas.extend(
        [descuento.comision.orden.numero_orden, 'Descuento por anulación', '—', '—', moneda(-descuento.valor)]
        for descuento in pago.descuentos.select_related('comision__orden').order_by('pk')
    )
    respuesta = generar_pdf_reporte(
        'Comprobante de liquidación de comisiones', config,
        ['Orden', 'Concepto', 'Ganancia', 'Comisión', 'Importe'], filas, pago.numero,
        ancho_columnas=[85, 150, 90, 65, 90],
        subtitulo=f'{pago.numero} · {pago.fecha:%d/%m/%Y}',
        filtros_aplicados=[f'Técnico: {escape(pago.nombre_tecnico)}', f'Origen: {escape(pago.nombre_metodo)}'],
        resumen=[['Comisiones', moneda(pago.bruto)], ['Descuentos', moneda(pago.descuento)],
                 ['Neto pagado', moneda(pago.neto)]],
        alinear_derecha=[2, 3, 4],
        nota='<br/><br/> ___________________________________<br/>Firma del técnico',
    )
    respuesta['Content-Disposition'] = f'inline; filename="{pago.numero}.pdf"'
    return respuesta
