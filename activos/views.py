from calendar import monthrange
from datetime import date, timedelta
from io import BytesIO

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import role_required
from accounting.models import AsientoContable, CuentaContable, EstadoAsiento
from cashregister.daily import fecha_operacion
from company.migraciones_archivos import MAX_ARCHIVO
from core.modulos import requiere_modulo
from security.decorators import requiere_acceso_seguro

from . import services
from .models import Activo, Categoria, Evento, Metodo


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ('codigo', 'nombre', 'vida_meses', 'metodo', 'porcentaje_residual',
                  'cuenta_activo', 'cuenta_acumulada', 'cuenta_depreciacion', 'cuenta_apertura', 'cuenta_baja',
                  'contabilizar_automaticamente')

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.empresa = empresa
        cuentas = CuentaContable.objects.filter(empresa=empresa, activa=True, acepta_movimiento=True)
        for nombre in self.fields:
            if nombre.startswith('cuenta_'):
                self.fields[nombre].queryset = cuentas

    def clean(self):
        datos = super().clean()
        porcentaje = datos.get('porcentaje_residual')
        if porcentaje is not None and not 0 <= porcentaje <= 100:
            self.add_error('porcentaje_residual', 'Indica un porcentaje entre 0 y 100.')
        if datos.get('vida_meses', 0) > 1200:
            self.add_error('vida_meses', 'La vida útil no puede superar 1200 meses.')
        cuentas = [datos[nombre].pk for nombre in datos if nombre.startswith('cuenta_')]
        if len(cuentas) != len(set(cuentas)):
            raise forms.ValidationError('Asigna cuentas distintas para las operaciones de la categoría.')
        return datos


class ArchivoForm(forms.Form):
    archivo = forms.FileField(widget=forms.ClearableFileInput(attrs={'accept': '.csv,.xlsx'}))


class EventoForm(forms.Form):
    tipo = forms.ChoiceField(choices=Evento.Tipo.choices[:3])
    fecha = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))
    ubicacion = forms.CharField(max_length=150, required=False)
    responsable = forms.CharField(max_length=150, required=False, help_text='Nombre de usuario.')
    detalle = forms.CharField(max_length=2000, widget=forms.Textarea(attrs={'rows': 3}))


def _filtro(request):
    empresa = request.empresa
    qs = Activo.objects.filter(empresa=empresa).select_related(
        'categoria', 'responsable', 'compra_origen__item__compra',
    ).prefetch_related('depreciaciones')
    f = request.GET
    if f.get('categoria', '').isdigit():
        qs = qs.filter(categoria_id=f['categoria'])
    if f.get('responsable'):
        qs = qs.filter(responsable__username__icontains=f['responsable'].strip())
    if f.get('ubicacion'):
        qs = qs.filter(ubicacion__icontains=f['ubicacion'].strip())
    for filtro, operador in (('desde', 'gte'), ('hasta', 'lte')):
        try:
            fecha = parse_date(f.get(filtro, ''))
        except ValueError:
            fecha = None
        if fecha:
            qs = qs.filter(**{f'fecha_adquisicion__{operador}': fecha})
    hoy = fecha_operacion(empresa)
    try:
        mes = date.fromisoformat(f.get('mes', '') + '-01')
    except ValueError:
        mes = hoy.replace(day=1)
    filas = []
    for activo in qs:
        fin = services.sumar_meses(activo.fecha_adquisicion, activo.vida_meses) if activo.metodo != Metodo.NO_DEPRECIABLE else None
        retirado = activo.compra_anulada or activo.fecha_baja
        estado = 'Anulado' if activo.compra_anulada else 'Baja' if activo.fecha_baja else 'En uso'
        seleccion = f.get('estado')
        if (seleccion == 'uso' and retirado or seleccion == 'baja' and not activo.fecha_baja
                or seleccion == 'total' and (retirado or not activo.totalmente_depreciado)
                or seleccion == 'vencimiento' and (retirado or not fin or not hoy <= fin <= hoy + timedelta(days=90))):
            continue
        mensual = sum(d.importe for d in activo.depreciaciones.all()
                      if d.asiento_id and (d.fecha.year, d.fecha.month) == (mes.year, mes.month))
        filas.append((activo, estado, fin, mensual))
    return filas, mes


@login_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@role_required('admin', 'contador')
@require_GET
def listado(request):
    filas, mes = _filtro(request)
    return render(request, 'activos/listado.html', {
        'filas': filas, 'mes': mes, 'categorias': Categoria.objects.filter(empresa=request.empresa),
        'filtros': request.GET.urlencode(), 'seccion_activa': 'contabilidad',
    })


@login_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@role_required('admin', 'contador')
@require_GET
def detalle(request, pk):
    activo = get_object_or_404(Activo.objects.select_related(
        'categoria', 'responsable', 'compra_origen__item__compra__proveedor',
    ).prefetch_related('depreciaciones__asiento', 'eventos__asiento', 'eventos__usuario'), empresa=request.empresa, pk=pk)
    compra = activo.compra_origen.item.compra if activo.compra_origen_id else None
    asiento = AsientoContable.objects.filter(
        empresa=request.empresa, estado=EstadoAsiento.CONTABILIZADO,
        origen_modelo='purchases.Compra' if compra else 'activos.apertura', origen_id=compra.pk if compra else activo.pk,
    ).first()
    return render(request, 'activos/detalle.html', {
        'activo': activo, 'compra': compra, 'asiento_inicial': asiento,
        'puede_operar': request.rol_en_empresa in ('admin', 'contador'),
        'siguiente_mes': services.siguiente_corte(activo),
        'evento_form': EventoForm(initial={'fecha': fecha_operacion(request.empresa)}),
        'seccion_activa': 'contabilidad',
    })


@login_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@role_required('admin')
def categorias(request, pk=None):
    empresa = request.empresa
    qs = Categoria.objects.filter(empresa=empresa)
    categoria = get_object_or_404(qs, pk=pk) if pk else None
    form = CategoriaForm(request.POST or None, empresa=empresa, instance=categoria)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                type(empresa).objects.select_for_update().get(pk=empresa.pk)
                if categoria:
                    qs.select_for_update().get(pk=categoria.pk)
                if categoria and Activo.objects.filter(categoria=categoria).exists() and any(
                    campo.startswith('cuenta_') for campo in form.changed_data
                ):
                    raise ValueError('Crea otra categoría para cambiar las cuentas de activos futuros.')
                form.instance.codigo = form.instance.codigo.lower()
                form.save()
        except ValueError as error:
            form.add_error(None, str(error))
        except IntegrityError:
            form.add_error('codigo', 'Ya existe una categoría con ese código.')
        else:
            messages.success(request, 'Categoría de activos guardada.')
            return redirect('activos:categorias')
    return render(request, 'activos/categorias.html', {'form': form, 'categorias': qs, 'seccion_activa': 'contabilidad'})


@login_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@role_required('admin')
def migracion(request):
    form = ArchivoForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        archivo = form.cleaned_data['archivo']
        try:
            nuevos, omitidos = services.importar(request.empresa, request.user, archivo.name, archivo.read(MAX_ARCHIVO + 1))
        except ValueError as error:
            form.add_error(None, str(error))
        except IntegrityError:
            form.add_error(None, 'El archivo contiene un registro que ya existe. Revisa los códigos y series.')
        else:
            messages.success(request, f'Activos importados: {nuevos}. Registros ya existentes: {omitidos}.')
            return redirect('activos:listado')
    return render(request, 'activos/migracion.html', {'form': form, 'seccion_activa': 'contabilidad'})


@login_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@role_required('admin', 'contador')
@require_POST
def depreciar(request, pk, depreciacion_pk=None):
    empresa = request.empresa
    get_object_or_404(Activo, empresa=empresa, pk=pk)
    try:
        if depreciacion_pk:
            get_object_or_404(Activo.objects.get(empresa=empresa, pk=pk).depreciaciones, pk=depreciacion_pk)
            services.aprobar(empresa, request.user, pk, depreciacion_pk)
            messages.success(request, 'Depreciación contabilizada.')
        else:
            corte = date.fromisoformat(request.POST.get('mes', '') + '-01')
            services.proponer(empresa, pk, corte.replace(day=monthrange(corte.year, corte.month)[1]))
            messages.success(request, 'Propuesta lista para revisión.')
    except ValueError as error:
        messages.error(request, str(error))
    return redirect('activos:detalle', pk=pk)


@login_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@role_required('admin', 'contador')
@require_POST
def evento(request, pk):
    empresa = request.empresa
    form = EventoForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Completa el tipo, la fecha y el detalle de la operación.')
        return redirect('activos:detalle', pk=pk)
    datos = form.cleaned_data
    try:
        with transaction.atomic():
            activo = get_object_or_404(Activo.objects.select_for_update(), empresa=empresa, pk=pk)
            fecha, tipo = datos['fecha'], datos['tipo']
            if activo.fecha_baja or activo.compra_anulada or not activo.fecha_inicio <= fecha <= fecha_operacion(empresa):
                raise ValueError('El activo está retirado o la fecha está fuera del rango de operación.')
            if tipo == Evento.Tipo.BAJA:
                services.baja(empresa, request.user, pk, fecha, datos['detalle'])
            else:
                detalle = datos['detalle']
                if tipo == Evento.Tipo.TRASLADO:
                    responsable = None
                    if datos['responsable']:
                        responsable = get_user_model().objects.filter(username=datos['responsable']).first()
                        if not responsable:
                            raise ValueError('El usuario responsable no existe.')
                    services.validar_responsable(empresa, responsable)
                    detalle = (f'{detalle}\nUbicación: {activo.ubicacion or "—"} → {datos["ubicacion"] or "—"}'
                               f'\nResponsable: {activo.responsable or "—"} → {responsable or "—"}')
                    activo.ubicacion, activo.responsable = datos['ubicacion'], responsable
                    activo.save(update_fields=['ubicacion', 'responsable'])
                Evento.objects.create(activo=activo, usuario=request.user, tipo=tipo, fecha=fecha, detalle=detalle)
    except ValueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, 'Operación registrada.')
    return redirect('activos:detalle', pk=pk)


def _excel(filas, nombre):
    from openpyxl import Workbook
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Activos fijos'
    for fila in filas:
        hoja.append(fila)
        for celda in hoja[hoja.max_row]:
            if isinstance(celda.value, str):
                celda.data_type = 's'
    hoja.freeze_panes = 'A2'
    hoja.auto_filter.ref = hoja.dimensions
    buffer = BytesIO()
    libro.save(buffer)
    buffer.seek(0)
    return FileResponse(buffer, as_attachment=True, filename=f'{nombre}.xlsx',
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@login_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@role_required('admin')
@require_GET
def plantilla(request):
    return _excel([services.COLUMNAS], 'plantilla-activos-fijos')


@login_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@role_required('admin', 'contador')
@require_GET
def exportar(request, formato):
    filas, mes = _filtro(request)
    encabezado = ['Código', 'Activo', 'Categoría', 'Adquisición', 'Ubicación', 'Responsable', 'Estado',
                  'Costo', 'Depreciación del mes', 'Acumulada', 'Valor en libros', 'Fin vida útil']
    datos = [[a.codigo, a.nombre, a.categoria.nombre, a.fecha_adquisicion, a.ubicacion,
              a.responsable.username if a.responsable else '', estado, a.costo, mensual,
              a.depreciacion_acumulada, a.valor_libros, fin] for a, estado, fin, mensual in filas]
    nombre = f'activos-fijos-{mes:%Y-%m}'
    if formato == 'xlsx':
        return _excel([encabezado, *datos], nombre)
    if formato != 'pdf':
        from django.http import Http404
        raise Http404
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle
    from xml.sax.saxutils import escape
    from core.pdf import respuesta_pdf
    estilos = getSampleStyleSheet()
    estilos['Normal'].fontSize = 8
    tabla = Table([[Paragraph(escape(str(valor) if valor is not None else ''), estilos['Normal'])
                    for valor in fila] for fila in [encabezado, *datos]], repeatRows=1,
                  colWidths=[75, 140, 100, 78, 110, 90, 70, 82, 100, 86, 86, 74])
    tabla.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey),
                               ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=landscape(A3)).build([
        Paragraph(f'Activos fijos · {escape(request.empresa.nombre_comercial)} · {mes:%Y-%m}', estilos['Title']), tabla,
    ])
    return respuesta_pdf(buffer, nombre)


@login_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@role_required('admin', 'contador')
def depreciaciones(request):
    from .models import Depreciacion
    empresa = request.empresa
    propuestas = Depreciacion.objects.filter(
        activo__empresa=empresa, activo__fecha_baja__isnull=True, activo__compra_anulada=False, asiento__isnull=True,
    ).select_related('activo').order_by('fecha', 'activo__codigo')
    if request.method == 'POST':
        try:
            if request.POST.get('accion') == 'preparar':
                cantidad = services.preparar_pendientes(empresa, fecha_operacion(empresa))
                messages.success(request, f'Propuestas preparadas para revisar: {cantidad}.')
            elif request.POST.get('accion') == 'aprobar':
                ids = [int(pk) for pk in request.POST.getlist('propuesta') if pk.isascii() and pk.isdigit() and len(pk) < 19]
                with transaction.atomic():
                    filas = list(propuestas.filter(pk__in=ids).order_by('activo_id', 'fecha'))
                    if not filas:
                        raise ValueError('Selecciona las propuestas que quieras aprobar.')
                    for fila in filas:
                        services.aprobar(empresa, request.user, fila.activo_id, fila.pk)
                messages.success(request, f'Depreciaciones contabilizadas: {len(filas)}.')
        except ValueError as error:
            messages.error(request, str(error))
        return redirect('activos:depreciaciones')
    return render(request, 'activos/depreciaciones.html', {
        'propuestas': propuestas, 'seccion_activa': 'contabilidad',
    })
