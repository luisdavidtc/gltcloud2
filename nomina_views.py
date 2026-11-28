"""Vistas del módulo de Nómina electrónica.

Capa delgada: validan permisos, resuelven la empresa del request y
delegan la lógica de negocio en `nomina.services`.
"""

import datetime
import io
import zipfile
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.decorators import role_required
from accounts.tenant_utils import obtener_empresa_actual
from company.models import PaymentMethod
from core.modulos import requiere_modulo
from core.pdf import crear_documento_pdf, respuesta_pdf

from . import services
from .models import (
    AnticipoNomina,
    ConceptoNomina,
    Contrato,
    Empleado,
    EstadoAnticipo,
    EstadoEmpleado,
    EstadoLiquidacion,
    EstadoPeriodo,
    Liquidacion,
    Novedad,
    PeriodoNomina,
    TipoContrato,
    TipoDocumento,
    TipoPeriodo,
)

ROLES_NOMINA = ('admin', 'gerente', 'contador')
ROLES_NOMINA_LECTURA = ('admin', 'gerente', 'contador', 'cajero')


def _pagina(request, qs, por_pagina=25):
    from django.core.paginator import Paginator
    return Paginator(qs, por_pagina).get_page(request.GET.get('page'))


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def dashboard(request):
    empresa = obtener_empresa_actual(request)
    empleados_activos = Empleado.objects.filter(
        empresa=empresa, estado=EstadoEmpleado.ACTIVO,
    ).count()
    anticipos_qs = AnticipoNomina.objects.filter(
        empleado__empresa=empresa, estado=EstadoAnticipo.PENDIENTE,
    )
    anticipos_agg = anticipos_qs.aggregate(total=Sum('valor'))
    periodos_abiertos = PeriodoNomina.objects.filter(
        empresa=empresa, estado=EstadoPeriodo.ABIERTO,
    ).order_by('-anio', '-mes')[:5]
    ultimas_liquidaciones = (
        Liquidacion.objects.filter(empresa=empresa)
        .exclude(estado=EstadoLiquidacion.ANULADA)
        .select_related('empleado', 'periodo')
        .order_by('-id')[:10]
    )
    return render(request, 'nomina/dashboard.html', {
        'titulo': 'Nómina electrónica',
        'empleados_activos': empleados_activos,
        'anticipos_pendientes_total': anticipos_agg['total'] or Decimal('0'),
        'anticipos_pendientes_cant': anticipos_qs.count(),
        'periodos_abiertos': periodos_abiertos,
        'ultimas_liquidaciones': ultimas_liquidaciones,
    })


# ---------------------------------------------------------------------------
# Empleados
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def empleado_list(request):
    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    estado = (request.GET.get('estado') or '').strip()
    empleados = services.listar_empleados(empresa, q=q, estado=estado)
    page = _pagina(request, empleados)
    return render(request, 'nomina/empleado_list.html', {
        'titulo': 'Empleados',
        'empleados': page,
        'q': q,
        'estado': estado,
        'estados': EstadoEmpleado.choices,
    })


@login_required
@role_required(*ROLES_NOMINA)
@requiere_modulo('nomina')
@require_http_methods(['GET', 'POST'])
def empleado_create(request):
    empresa = obtener_empresa_actual(request)
    datos = {}
    if request.method == 'POST':
        datos = request.POST.dict()
        try:
            emp = services.crear_empleado(empresa, request.user, datos)
            # Contrato inicial opcional
            salario = (datos.get('salario_base') or '').strip()
            if salario:
                try:
                    services.crear_contrato(emp, request.user, datos)
                except ValueError as e:
                    messages.warning(
                        request,
                        f'Empleado creado, pero el contrato no se registró: {e}',
                    )
                    return redirect('nomina:empleado_detail', pk=emp.pk)
            messages.success(request, f'Empleado {emp.nombre_completo} creado.')
            return redirect('nomina:empleado_detail', pk=emp.pk)
        except ValueError as e:
            messages.error(request, str(e))
    return render(request, 'nomina/empleado_form.html', {
        'titulo': 'Nuevo empleado',
        'datos': datos,
        'es_nuevo': True,
        'tipos_documento': TipoDocumento.choices,
        'tipos_contrato': TipoContrato.choices,
        'estados': EstadoEmpleado.choices,
    })


@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def empleado_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    empleado = get_object_or_404(Empleado, pk=pk, empresa=empresa)
    contrato = (
        Contrato.objects.filter(empleado=empleado, activo=True)
        .order_by('-fecha_inicio', '-id')
        .first()
    )
    historial = services.historial_empleado(empleado)
    return render(request, 'nomina/empleado_detail.html', {
        'titulo': empleado.nombre_completo,
        'empleado': empleado,
        'contrato': contrato,
        'historial': historial,
    })


@login_required
@role_required(*ROLES_NOMINA)
@requiere_modulo('nomina')
@require_http_methods(['GET', 'POST'])
def empleado_edit(request, pk):
    empresa = obtener_empresa_actual(request)
    empleado = get_object_or_404(Empleado, pk=pk, empresa=empresa)
    if request.method == 'POST':
        datos = request.POST.dict()
        try:
            services.actualizar_empleado(empleado, datos)
            messages.success(request, 'Empleado actualizado.')
            return redirect('nomina:empleado_detail', pk=empleado.pk)
        except ValueError as e:
            messages.error(request, str(e))
            datos_form = datos
    else:
        datos_form = {
            'tipo_documento': empleado.tipo_documento,
            'documento': empleado.documento,
            'nombres': empleado.nombres,
            'apellidos': empleado.apellidos,
            'email': empleado.email,
            'telefono': empleado.telefono,
            'direccion': empleado.direccion,
            'ciudad': empleado.ciudad,
            'fecha_nacimiento': empleado.fecha_nacimiento.isoformat() if empleado.fecha_nacimiento else '',
            'cargo': empleado.cargo,
            'centro_costo': empleado.centro_costo,
            'cuenta_bancaria': empleado.cuenta_bancaria,
            'banco': empleado.banco,
            'tipo_cuenta': empleado.tipo_cuenta,
            'estado': empleado.estado,
            'fecha_ingreso': empleado.fecha_ingreso.isoformat() if empleado.fecha_ingreso else '',
            'fecha_retiro': empleado.fecha_retiro.isoformat() if empleado.fecha_retiro else '',
            'observaciones': empleado.observaciones,
        }
    return render(request, 'nomina/empleado_form.html', {
        'titulo': f'Editar · {empleado.nombre_completo}',
        'datos': datos_form,
        'es_nuevo': False,
        'empleado': empleado,
        'tipos_documento': TipoDocumento.choices,
        'tipos_contrato': TipoContrato.choices,
        'estados': EstadoEmpleado.choices,
    })


@login_required
@role_required(*ROLES_NOMINA)
@requiere_modulo('nomina')
@require_http_methods(['GET', 'POST'])
def contrato_create(request, pk):
    empresa = obtener_empresa_actual(request)
    empleado = get_object_or_404(Empleado, pk=pk, empresa=empresa)
    datos = {}
    if request.method == 'POST':
        datos = request.POST.dict()
        try:
            services.crear_contrato(empleado, request.user, datos)
            messages.success(request, 'Contrato registrado.')
            return redirect('nomina:empleado_detail', pk=empleado.pk)
        except ValueError as e:
            messages.error(request, str(e))
    return render(request, 'nomina/contrato_form.html', {
        'titulo': f'Contrato · {empleado.nombre_completo}',
        'empleado': empleado,
        'datos': datos,
        'tipos_contrato': TipoContrato.choices,
    })


@login_required
@role_required('admin', 'gerente', 'contador', 'cajero')
@requiere_modulo('nomina')
@require_GET
def empleado_buscar(request):
    """JSON para el selector de empleados en el formulario de gastos / egresos.

    Incluye el rol cajero porque el endpoint se usa desde Registrar gasto
    (roles de creación de egresos), no solo desde el módulo de nómina.
    """
    empresa = obtener_empresa_actual(request)
    q = request.GET.get('q', '').strip()
    if len(q) < 2:
        return JsonResponse({'resultados': []})
    qs = Empleado.objects.filter(
        empresa=empresa, estado=EstadoEmpleado.ACTIVO,
    ).filter(
        Q(nombres__icontains=q) | Q(apellidos__icontains=q) | Q(documento__icontains=q)
    )[:15]
    return JsonResponse({
        'resultados': [
            {
                'id': e.pk,
                'texto': f'{e.nombre_completo} · {e.documento}',
                'documento': e.documento,
                'cargo': e.cargo,
            }
            for e in qs
        ],
    })


# ---------------------------------------------------------------------------
# Anticipos
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def anticipo_list(request):
    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    estado = (request.GET.get('estado') or '').strip()
    qs = AnticipoNomina.objects.filter(empleado__empresa=empresa).select_related(
        'empleado', 'gasto',
    ).order_by('-fecha', '-id')
    if estado in dict(EstadoAnticipo.choices):
        qs = qs.filter(estado=estado)
    if q:
        qs = qs.filter(
            Q(empleado__nombres__icontains=q)
            | Q(empleado__apellidos__icontains=q)
            | Q(empleado__documento__icontains=q)
        )
    page = _pagina(request, qs)
    return render(request, 'nomina/anticipo_list.html', {
        'titulo': 'Anticipos de nómina',
        'anticipos': page,
        'q': q,
        'estado': estado,
    })


# ---------------------------------------------------------------------------
# Novedades
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def novedad_list(request):
    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    qs = Novedad.objects.filter(empresa=empresa).select_related(
        'empleado', 'concepto', 'periodo',
    ).order_by('-fecha', '-id')
    if q:
        qs = qs.filter(
            Q(empleado__nombres__icontains=q)
            | Q(empleado__apellidos__icontains=q)
            | Q(empleado__documento__icontains=q)
            | Q(concepto__nombre__icontains=q)
        )
    page = _pagina(request, qs)
    return render(request, 'nomina/novedad_list.html', {
        'titulo': 'Novedades de nómina',
        'novedades': page,
        'q': q,
    })


@login_required
@role_required(*ROLES_NOMINA)
@requiere_modulo('nomina')
@require_http_methods(['GET', 'POST'])
def novedad_create(request):
    empresa = obtener_empresa_actual(request)
    services.asegurar_conceptos_sistema(empresa)
    conceptos = ConceptoNomina.objects.filter(empresa=empresa, activo=True).order_by('tipo', 'orden', 'nombre')
    datos = {}
    if request.method == 'POST':
        datos = request.POST.dict()
        try:
            empleado_id = datos.get('empleado')
            empleado = get_object_or_404(Empleado, pk=empleado_id, empresa=empresa)
            fecha = services._parse_fecha(datos.get('fecha')) or datetime.date.today()
            periodo = None
            periodo_id = (datos.get('periodo') or '').strip()
            if periodo_id:
                periodo = get_object_or_404(PeriodoNomina, pk=periodo_id, empresa=empresa)
            nov = services.registrar_novedad(
                empresa, request.user, empleado,
                concepto_id=datos.get('concepto'),
                fecha=fecha,
                valor_total=datos.get('valor_total'),
                cantidad=datos.get('cantidad') or 1,
                valor_unitario=datos.get('valor_unitario') or None,
                descripcion=datos.get('descripcion') or '',
                periodo=periodo,
            )
            messages.success(request, f'Novedad registrada: {nov.concepto.nombre}.')
            return redirect('nomina:novedad_list')
        except (ValueError, Empleado.DoesNotExist) as e:
            messages.error(request, str(e))
    periodos = PeriodoNomina.objects.filter(
        empresa=empresa, estado=EstadoPeriodo.ABIERTO,
    ).order_by('-anio', '-mes')
    empleados = Empleado.objects.filter(
        empresa=empresa, estado=EstadoEmpleado.ACTIVO,
    ).order_by('apellidos', 'nombres')
    return render(request, 'nomina/novedad_form.html', {
        'titulo': 'Nueva novedad',
        'datos': datos,
        'conceptos': conceptos,
        'periodos': periodos,
        'empleados': empleados,
        'hoy': datetime.date.today().isoformat(),
    })


# ---------------------------------------------------------------------------
# Períodos y liquidaciones
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def periodo_list(request):
    empresa = obtener_empresa_actual(request)
    periodos = PeriodoNomina.objects.filter(empresa=empresa).order_by('-anio', '-mes', '-numero_periodo')
    page = _pagina(request, periodos)
    return render(request, 'nomina/periodo_list.html', {
        'titulo': 'Períodos de nómina',
        'periodos': page,
    })


@login_required
@role_required(*ROLES_NOMINA)
@requiere_modulo('nomina')
@require_http_methods(['GET', 'POST'])
def periodo_create(request):
    empresa = obtener_empresa_actual(request)
    hoy = datetime.date.today()
    anio = hoy.year
    mes = hoy.month
    tipo_periodo = TipoPeriodo.MENSUAL
    numero_periodo = 1
    if request.method == 'POST':
        try:
            anio = int(request.POST.get('anio') or hoy.year)
            mes = int(request.POST.get('mes') or hoy.month)
            tipo_periodo = request.POST.get('tipo_periodo') or TipoPeriodo.MENSUAL
            numero_periodo = int(request.POST.get('numero_periodo') or 1)
            periodo = services.crear_periodo(
                empresa, anio, mes,
                tipo_periodo=tipo_periodo,
                numero_periodo=numero_periodo,
            )
            messages.success(request, f'Período {periodo} creado.')
            return redirect('nomina:periodo_detail', pk=periodo.pk)
        except (ValueError, TypeError) as e:
            messages.error(request, str(e))
            anio = request.POST.get('anio') or anio
            mes = request.POST.get('mes') or mes
            tipo_periodo = request.POST.get('tipo_periodo') or tipo_periodo
            numero_periodo = request.POST.get('numero_periodo') or numero_periodo
    return render(request, 'nomina/periodo_form.html', {
        'titulo': 'Nuevo período',
        'anio': anio,
        'mes': mes,
        'tipo_periodo': tipo_periodo,
        'numero_periodo': numero_periodo,
        'tipos_periodo': TipoPeriodo.choices,
    })


@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def periodo_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    periodo = get_object_or_404(PeriodoNomina, pk=pk, empresa=empresa)
    liquidaciones = (
        Liquidacion.objects.filter(periodo=periodo)
        .exclude(estado=EstadoLiquidacion.ANULADA)
        .select_related('empleado')
        .order_by('empleado__apellidos', 'empleado__nombres')
    )
    resumen = services.resumen_periodo(periodo)
    return render(request, 'nomina/periodo_detail.html', {
        'titulo': str(periodo),
        'periodo': periodo,
        'liquidaciones': liquidaciones,
        'resumen': resumen,
    })


@login_required
@role_required(*ROLES_NOMINA)
@requiere_modulo('nomina')
@require_POST
def periodo_liquidar(request, pk):
    empresa = obtener_empresa_actual(request)
    periodo = get_object_or_404(PeriodoNomina, pk=pk, empresa=empresa)
    if periodo.estado != EstadoPeriodo.ABIERTO:
        messages.error(request, 'Solo se pueden liquidar períodos abiertos.')
        return redirect('nomina:periodo_detail', pk=periodo.pk)
    try:
        resultados, errores = services.liquidar_periodo(empresa, request.user, periodo)
        ok = len(resultados)
        if ok:
            messages.success(request, f'Se calcularon {ok} liquidación(es).')
        for err in errores:
            messages.warning(
                request,
                f'{err["empleado"].nombre_completo}: {err["error"]}',
            )
        if not ok and not errores:
            messages.info(request, 'No había empleados activos para liquidar.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('nomina:periodo_detail', pk=periodo.pk)


@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def liquidacion_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    liquidacion = get_object_or_404(
        Liquidacion.objects.select_related('empleado', 'periodo', 'gasto', 'contrato'),
        pk=pk, empresa=empresa,
    )
    detalles = liquidacion.detalles.select_related('concepto').order_by('orden', 'id')
    metodos = PaymentMethod.activos_de(empresa)
    return render(request, 'nomina/liquidacion_detail.html', {
        'titulo': f'Liquidación · {liquidacion.empleado.nombre_completo}',
        'liquidacion': liquidacion,
        'detalles': detalles,
        'metodos': metodos,
    })


@login_required
@role_required(*ROLES_NOMINA)
@requiere_modulo('nomina')
@require_POST
def liquidacion_pagar(request, pk):
    empresa = obtener_empresa_actual(request)
    liquidacion = get_object_or_404(Liquidacion, pk=pk, empresa=empresa)
    metodo_id = request.POST.get('metodo_pago')
    fecha = services._parse_fecha(request.POST.get('fecha'))
    observaciones = (request.POST.get('observaciones') or '').strip()
    try:
        services.pagar_liquidacion(
            empresa, request.user, liquidacion,
            metodo_id=metodo_id, fecha=fecha, observaciones=observaciones,
        )
        messages.success(
            request,
            f'Liquidación de {liquidacion.empleado.nombre_completo} pagada.',
        )
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('nomina:liquidacion_detail', pk=liquidacion.pk)


# ---------------------------------------------------------------------------
# PDFs
# ---------------------------------------------------------------------------

def _build_liquidacion_pdf(liquidacion):
    """Construye el PDF de una liquidación individual."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    buffer, doc = crear_documento_pdf(
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=15 * mm, bottomMargin=15 * mm,
    )
    styles = getSampleStyleSheet()
    titulo = ParagraphStyle(
        'TituloNomina', parent=styles['Heading1'], fontSize=14, spaceAfter=6,
    )
    normal = styles['Normal']
    muted = ParagraphStyle('Muted', parent=normal, textColor=colors.HexColor('#6b7280'), fontSize=9)

    emp = liquidacion.empleado
    periodo = liquidacion.periodo
    story = [
        Paragraph('Comprobante de liquidación de nómina', titulo),
        Paragraph(f'Período: {periodo}', normal),
        Paragraph(
            f'{periodo.fecha_inicio.strftime("%d/%m/%Y")} – {periodo.fecha_fin.strftime("%d/%m/%Y")}',
            muted,
        ),
        Spacer(1, 8),
        Paragraph(f'<b>Empleado:</b> {emp.nombre_completo}', normal),
        Paragraph(f'{emp.tipo_documento} {emp.documento} · {emp.cargo or "—"}', muted),
        Spacer(1, 10),
    ]

    detalles = list(
        liquidacion.detalles.select_related('concepto').order_by('orden', 'id')
    )
    data = [['Concepto', 'Tipo', 'Valor']]
    for d in detalles:
        signo = '-' if d.tipo == 'deduccion' else ''
        data.append([
            d.concepto.nombre + (f' ({d.descripcion})' if d.descripcion else ''),
            d.get_tipo_display(),
            f'{signo}${d.valor:,.0f}'.replace(',', '.'),
        ])
    data.append(['', 'Total devengado', f'${liquidacion.total_devengado:,.0f}'.replace(',', '.')])
    data.append(['', 'Total deducciones', f'-${liquidacion.total_deducciones:,.0f}'.replace(',', '.')])
    data.append(['', 'NETO A PAGAR', f'${liquidacion.neto_pagar:,.0f}'.replace(',', '.')])

    table = Table(data, colWidths=[95 * mm, 40 * mm, 35 * mm])
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e5e7eb')),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('ALIGN', (2, 0), (2, -1), 'RIGHT'),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('GRID', (0, 0), (-1, -4), 0.3, colors.HexColor('#d1d5db')),
        ('LINEABOVE', (0, -3), (-1, -3), 0.8, colors.black),
    ]))
    story.append(table)
    story.append(Spacer(1, 12))
    story.append(Paragraph(
        f'Estado: {liquidacion.get_estado_display()}'
        + (f' · Pagado el {liquidacion.fecha_pago.strftime("%d/%m/%Y")}' if liquidacion.fecha_pago else ''),
        muted,
    ))
    if liquidacion.cune:
        story.append(Paragraph(f'CUNE: {liquidacion.cune}', muted))

    doc.build(story)
    return buffer


@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def liquidacion_pdf(request, pk):
    empresa = obtener_empresa_actual(request)
    liquidacion = get_object_or_404(
        Liquidacion.objects.select_related('empleado', 'periodo'),
        pk=pk, empresa=empresa,
    )
    buffer = _build_liquidacion_pdf(liquidacion)
    nombre = f'liquidacion_{liquidacion.empleado.documento}_{liquidacion.periodo_id}'
    return respuesta_pdf(buffer, nombre)


@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def periodo_pdfs_zip(request, pk):
    empresa = obtener_empresa_actual(request)
    periodo = get_object_or_404(PeriodoNomina, pk=pk, empresa=empresa)
    liquidaciones = (
        Liquidacion.objects.filter(periodo=periodo)
        .exclude(estado=EstadoLiquidacion.ANULADA)
        .select_related('empleado', 'periodo')
    )
    if not liquidaciones.exists():
        messages.info(request, 'No hay liquidaciones para descargar.')
        return redirect('nomina:periodo_detail', pk=periodo.pk)

    mem = io.BytesIO()
    with zipfile.ZipFile(mem, 'w', zipfile.ZIP_DEFLATED) as zf:
        for liq in liquidaciones:
            buf = _build_liquidacion_pdf(liq)
            buf.seek(0)
            nombre = f'liquidacion_{liq.empleado.documento}_{liq.pk}.pdf'
            zf.writestr(nombre, buf.read())
    mem.seek(0)
    response = HttpResponse(mem.read(), content_type='application/zip')
    response['Content-Disposition'] = (
        f'attachment; filename="liquidaciones_{periodo.anio}_{periodo.mes:02d}.zip"'
    )
    return response


# ---------------------------------------------------------------------------
# Reportes
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES_NOMINA_LECTURA)
@requiere_modulo('nomina')
def reportes(request):
    empresa = obtener_empresa_actual(request)
    total_empleados = Empleado.objects.filter(empresa=empresa).count()
    empleados_activos = Empleado.objects.filter(
        empresa=empresa, estado=EstadoEmpleado.ACTIVO,
    ).count()
    anticipos_pendientes = (
        AnticipoNomina.objects.filter(
            empleado__empresa=empresa, estado=EstadoAnticipo.PENDIENTE,
        ).aggregate(t=Sum('valor'))['t']
        or Decimal('0')
    )
    return render(request, 'nomina/reportes.html', {
        'titulo': 'Reportes de nómina',
        'total_empleados': total_empleados,
        'empleados_activos': empleados_activos,
        'anticipos_pendientes': anticipos_pendientes,
    })
