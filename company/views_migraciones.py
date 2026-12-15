from io import BytesIO

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, OperationalError, transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from accounts.decorators import admin_required
from accounting.models import CuentaContable

from .migraciones_archivos import MAX_ARCHIVO, MAX_CELDA, MAX_FILAS
from .migraciones_campos import CAMPOS, T, TIPOS_SALDOS
from .migraciones_servicio import cargar_lote, confirmar_lote, validar_lote, valores_fila
from .models import MigracionEmpresa, PaymentMethod
from .tenant_utils import obtener_empresa_actual

SECCION = {'seccion_activa': 'configuracion_empresa'}


class ArchivoMigracionForm(forms.Form):
    tipo = forms.ChoiceField(label='Tipo de migración', choices=MigracionEmpresa.Tipo.choices,
                             widget=forms.Select(attrs={'class': 'form-select'}))
    fecha_corte = forms.DateField(label='Fecha de corte para saldos iniciales', required=False,
                                 widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}))
    archivo = forms.FileField(label='Archivo Excel o CSV',
                              widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.xlsx,.csv'}))

    def clean_archivo(self):
        archivo = self.cleaned_data['archivo']
        if archivo.size > MAX_ARCHIVO:
            raise forms.ValidationError('El archivo puede pesar hasta 5 MB.')
        return archivo


def _empresa(request):
    empresa = obtener_empresa_actual(request)
    if empresa is None:
        raise PermissionDenied('Selecciona una empresa activa.')
    return empresa


@admin_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def inicio(request):
    empresa = _empresa(request)
    apertura = request.GET.get('apertura')
    inicial = {}
    if apertura in (T.COBRAR, T.PAGAR, T.TESORERIA):
        from tenants.onboarding import acceso, estado_inicial

        estado = estado_inicial(empresa) if acceso(request) else None
        if not estado or not estado.fecha_corte or 'empresa' not in estado.completados:
            raise PermissionDenied
        inicial = {'tipo': apertura, 'fecha_corte': estado.fecha_corte}
    form = ArchivoMigracionForm(
        request.POST if request.method == 'POST' else None, request.FILES or None, initial=inicial,
    )
    for campo in inicial:
        form.fields[campo].disabled = True
    if request.method == 'POST' and form.is_valid():
        datos = form.cleaned_data
        archivo = datos['archivo']
        try:
            if inicial:
                from tenants.models import Empresa
                from tenants.onboarding import estado_inicial

                with transaction.atomic():
                    Empresa.objects.select_for_update().get(pk=empresa.pk)
                    if estado_inicial(empresa).fecha_corte != datos['fecha_corte']:
                        raise ValueError('Cambió la fecha de corte. Recarga esta página antes de cargar el archivo.')
                    lote, creado = cargar_lote(
                        empresa, request.user, datos['tipo'], archivo.name,
                        archivo.read(MAX_ARCHIVO + 1), datos['fecha_corte'],
                    )
                    if lote.fecha_corte != datos['fecha_corte']:
                        raise ValueError('Ya existe un lote de este archivo con otra fecha de corte.')
            else:
                lote, creado = cargar_lote(
                    empresa, request.user, datos['tipo'], archivo.name,
                    archivo.read(MAX_ARCHIVO + 1), datos['fecha_corte'],
                )
        except ValueError as exc:
            form.add_error(None, str(exc))
        else:
            if not creado:
                messages.info(request, 'Este archivo ya se cargó para este tipo. Se abrió su lote existente.')
            return redirect('company:migracion_detalle', pk=lote.pk)
    qs = MigracionEmpresa.objects.filter(empresa=empresa).select_related(
        'creado_por', 'confirmado_por',
    ).defer('filas', 'correcciones', 'resultado', 'encabezados', 'mapeo')
    return render(request, 'company/migraciones/inicio.html', {
        **SECCION, 'form': form, 'historial': Paginator(qs, 20).get_page(request.GET.get('page')),
        'tipos': MigracionEmpresa.Tipo.choices, 'limite': MAX_FILAS,
    })


@admin_required
@require_http_methods(['GET', 'HEAD'])
def plantilla(request, tipo):
    empresa = _empresa(request)
    if tipo not in CAMPOS:
        raise Http404
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Datos'
    campos = CAMPOS[tipo]
    hoja.append([c.clave for c in campos])
    hoja.freeze_panes = 'A2'
    for indice, campo in enumerate(campos, 1):
        letra = get_column_letter(indice)
        hoja.column_dimensions[letra].width = max(19, len(campo.clave) + 4)
        hoja.column_dimensions[letra].number_format = '@'
        celda = hoja.cell(1, indice)
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor='007E70')
    notas = libro.create_sheet('Campos')
    notas.append(['Columna', 'Nombre en el ERP', 'Obligatorio'])
    for campo in campos:
        notas.append([campo.clave, campo.etiqueta, 'Sí' if campo.obligatorio else 'No'])
    notas.append([])
    notas.append(['Fechas', 'Formato AAAA-MM-DD o DD/MM/AAAA.'])
    notas.append(['Identificaciones', 'Escríbelas como texto para conservar todos los dígitos y ceros iniciales.'])
    notas.append(['Importes', 'Ejemplo: 150000,50. Usa valores en lugar de fórmulas.'])
    if tipo in TIPOS_SALDOS:
        notas.append(['Fecha de corte', 'Se indica en el asistente al cargar el archivo.'])
    notas.column_dimensions['A'].width = 26
    notas.column_dimensions['B'].width = 83
    notas.column_dimensions['C'].width = 16
    if tipo == T.TESORERIA:
        cuentas = PaymentMethod.objects.filter(company__empresa=empresa, activo=True, afecta_caja=False).exclude(
            codigo__in=('efectivo', 'credito', 'plan_separe', 'saldo-favor'),
        )
        notas.append(['Caja inicial', 'Usa Caja mayor o una cuenta independiente de tesorería.'])
    elif tipo == T.CONTABILIDAD:
        cuentas = CuentaContable.objects.filter(empresa=empresa, activa=True, acepta_movimiento=True)
    else:
        cuentas = None
    if cuentas is not None:
        referencias = libro.create_sheet('Cuentas disponibles')
        referencias.append(['Código', 'Nombre'])
        for codigo, nombre in cuentas.values_list('codigo', 'nombre'):
            referencias.append([codigo, nombre])
            for celda in referencias[referencias.max_row]:
                celda.data_type = 's'
        referencias.column_dimensions['A'].width = 28
        referencias.column_dimensions['B'].width = 55
    buffer = BytesIO()
    libro.save(buffer)
    buffer.seek(0)
    return FileResponse(buffer, as_attachment=True, filename=f'GLT-plantilla-{tipo}.xlsx',
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


def _mapeo(lote, post):
    mapa = {}
    for campo in CAMPOS[lote.tipo]:
        valor = post.get(f'col_{campo.clave}', '')
        if not valor:
            continue
        if not valor.isascii() or not valor.isdigit() or len(valor) > 2 or int(valor) >= len(lote.encabezados):
            raise ValueError('Selecciona una columna válida para cada campo.')
        mapa[campo.clave] = int(valor)
    if len(mapa) != len(set(mapa.values())):
        raise ValueError('Una columna del archivo solo puede relacionarse con un campo.')
    lote.mapeo = mapa
    lote.save(update_fields=['mapeo'])


@admin_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def detalle(request, pk):
    empresa = _empresa(request)
    lote = get_object_or_404(MigracionEmpresa.objects.select_related('creado_por', 'confirmado_por'), empresa=empresa, pk=pk)
    if request.method == 'POST' and lote.estado == MigracionEmpresa.Estado.BORRADOR:
        accion = request.POST.get('accion')
        try:
            if accion == 'mapeo':
                with transaction.atomic():
                    editable = get_object_or_404(MigracionEmpresa.objects.select_for_update(), empresa=empresa, pk=pk,
                                                 estado=MigracionEmpresa.Estado.BORRADOR)
                    _mapeo(editable, request.POST)
                messages.success(request, 'Relación de columnas guardada.')
            elif accion == 'confirmar':
                _, creado = confirmar_lote(pk, empresa, request.user, actualizar=request.POST.get('actualizar') == '1')
                if creado:
                    messages.success(request, 'Migración completada.')
            else:
                raise ValueError('Acción de migración inválida.')
        except (ValueError, IntegrityError, OperationalError) as exc:
            mensaje = str(exc) if isinstance(exc, ValueError) else 'Cambió un registro durante la importación. Revisa el lote e inténtalo de nuevo.'
            messages.error(request, mensaje)
            if accion == 'confirmar':
                MigracionEmpresa.objects.filter(empresa=empresa, pk=pk, estado=MigracionEmpresa.Estado.BORRADOR).update(
                    resultado={'error': mensaje, 'intento': timezone.localtime().isoformat(timespec='seconds'),
                               'usuario': request.user.get_username()},
                )
        return redirect('company:migracion_detalle', pk=pk)
    ctx = {**SECCION, 'lote': lote}
    if lote.estado == MigracionEmpresa.Estado.IMPORTADA:
        ctx.update(conteos=lote.resultado['conteos'], pagina=Paginator(lote.resultado['filas'], 30).get_page(request.GET.get('page')))
    else:
        filas, conteos, errores_lote, resumen = validar_lote(lote)
        encabezados = list(enumerate(lote.encabezados))
        campos = CAMPOS[lote.tipo]
        ctx.update(
            campos=campos, conteos=conteos, errores_lote=errores_lote, resumen=resumen,
            mapa=[(campo, lote.mapeo.get(campo.clave), encabezados) for campo in campos],
            pagina=Paginator(filas, 30).get_page(request.GET.get('page')),
            puede_confirmar=not errores_lote and not conteos['error'] and bool(conteos['listo'] or conteos['advertencia']),
        )
    return render(request, 'company/migraciones/detalle.html', ctx)


@admin_required
@require_http_methods(['GET', 'HEAD', 'POST'])
@transaction.atomic
def fila(request, pk, numero):
    empresa = _empresa(request)
    lote = get_object_or_404(MigracionEmpresa.objects.select_for_update(), empresa=empresa, pk=pk,
                             estado=MigracionEmpresa.Estado.BORRADOR)
    origen = next((f for f in lote.filas if f['numero'] == numero), None)
    if origen is None:
        raise Http404
    campos = CAMPOS[lote.tipo]
    valores = valores_fila(lote, origen)
    excluida = numero in lote.excluidas
    if request.method == 'POST':
        datos = {c.clave: request.POST.get(c.clave, '') for c in campos}
        if any(len(valor) > MAX_CELDA for valor in datos.values()):
            messages.error(request, 'Un campo supera el límite de 2.000 caracteres.')
        else:
            originales = {c.clave: origen['valores'][lote.mapeo[c.clave]] if c.clave in lote.mapeo else '' for c in campos}
            lote.correcciones[str(numero)] = {k: v for k, v in datos.items() if v != originales[k]}
            excluidas = set(lote.excluidas)
            if request.POST.get('excluir') == '1':
                excluidas.add(numero)
            else:
                excluidas.discard(numero)
            lote.excluidas = sorted(excluidas)
            lote.save(update_fields=['correcciones', 'excluidas'])
            return redirect('company:migracion_detalle', pk=pk)
    return render(request, 'company/migraciones/fila.html', {
        **SECCION, 'lote': lote, 'numero': numero, 'excluida': excluida,
        'campos': [(campo, valores[campo.clave]) for campo in campos],
        'diagnostico': next(f for f in validar_lote(lote)[0] if f['numero'] == numero),
    })
