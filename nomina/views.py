"""Vistas del módulo de Nómina."""

from __future__ import annotations

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from accounts.decorators import role_required
from accounts.tenant_utils import obtener_empresa_actual
from core.modulos import requiere_modulo

from . import services
from .models import (
    TipoContrato,
    Empleado,
    EstadoEmpleado,
    EstadoLiquidacion,
    EstadoPeriodo,
    Liquidacion,
    Novedad,
    PeriodoNomina,
    TipoPeriodo,
)

ROLES = ('admin', 'gerente', 'contador')
ROLES_CAJA = ('admin', 'gerente', 'contador', 'cajero')


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def dashboard(request):
    empresa = obtener_empresa_actual(request)
    resumen = services.resumen_dashboard(empresa)
    return render(request, 'nomina/dashboard.html', {
        'titulo': 'Nómina',
        'seccion_activa': 'nomina',
        **resumen,
    })


# ---------------------------------------------------------------------------
# Empleados
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def empleado_list(request):
    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    estado = (request.GET.get('estado') or '').strip()
    empleados = services.listar_empleados(empresa, q=q, estado=estado)
    return render(request, 'nomina/empleado_list.html', {
        'titulo': 'Empleados',
        'seccion_activa': 'nomina',
        'empleados': empleados,
        'q': q,
        'estado': estado,
        'estados': EstadoEmpleado.choices,
    })


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
@require_http_methods(['GET', 'POST'])
def empleado_create(request):
    empresa = obtener_empresa_actual(request)
    datos = {}
    if request.method == 'POST':
        datos = request.POST.dict()
        try:
            emp = services.crear_empleado(empresa, request.user, datos)
            messages.success(request, f'Empleado {emp.nombre_completo} creado.')
            return redirect('nomina:empleado_detail', pk=emp.pk)
        except ValueError as e:
            messages.error(request, str(e))
    return render(request, 'nomina/empleado_form.html', {
        'titulo': 'Nuevo empleado',
        'seccion_activa': 'nomina',
        'datos': datos,
        'empleado': None,
    })


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def empleado_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    empleado = get_object_or_404(Empleado, pk=pk, empresa=empresa)
    contratos = list(empleado.contratos.all()[:10])
    contrato = next((c for c in contratos if c.activo), contratos[0] if contratos else None)
    return render(request, 'nomina/empleado_detail.html', {
        'titulo': empleado.nombre_completo,
        'seccion_activa': 'nomina',
        'empleado': empleado,
        'contrato': contrato,
        'contratos': contratos,
        'anticipos': services.anticipos_pendientes(empleado),
    })


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
@require_http_methods(['GET', 'POST'])
def empleado_edit(request, pk):
    empresa = obtener_empresa_actual(request)
    empleado = get_object_or_404(Empleado, pk=pk, empresa=empresa)
    if request.method == 'POST':
        try:
            services.actualizar_empleado(empleado, request.POST.dict())
            messages.success(request, 'Empleado actualizado.')
            return redirect('nomina:empleado_detail', pk=empleado.pk)
        except ValueError as e:
            messages.error(request, str(e))
    datos = {
        'nombres': empleado.nombres,
        'apellidos': empleado.apellidos,
        'documento': empleado.documento,
        'tipo_documento': empleado.tipo_documento,
        'cargo': empleado.cargo,
        'email': empleado.email,
        'telefono': empleado.telefono,
        'estado': empleado.estado,
    }
    return render(request, 'nomina/empleado_form.html', {
        'titulo': f'Editar · {empleado.nombre_completo}',
        'seccion_activa': 'nomina',
        'datos': datos,
        'empleado': empleado,
    })


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
@require_http_methods(['GET', 'POST'])
def contrato_create(request, pk):
    empresa = obtener_empresa_actual(request)
    empleado = get_object_or_404(Empleado, pk=pk, empresa=empresa)
    datos = {
        'auxilio_transporte': '0',
        'porcentaje_salud_empleado': '4.00',
        'porcentaje_pension_empleado': '4.00',
        'activo': 'on',
    }
    if request.method == 'POST':
        datos = request.POST.dict()
        # Checkbox: si no viene en POST, queda desmarcado
        if 'activo' not in datos:
            datos['activo'] = ''
        try:
            contrato = services.crear_contrato(empleado, request.user, datos)
            messages.success(
                request,
                f'Contrato {contrato.get_tipo_display()} guardado '
                f'(salario ${contrato.salario_base:,.0f}).'.replace(',', '.'),
            )
            return redirect('nomina:empleado_detail', pk=empleado.pk)
        except ValueError as e:
            messages.error(request, str(e))
        except Exception as e:
            messages.error(request, f'No se pudo guardar el contrato: {e}')
    return render(request, 'nomina/contrato_form.html', {
        'titulo': f'Contrato · {empleado.nombre_completo}',
        'seccion_activa': 'nomina',
        'empleado': empleado,
        'datos': datos,
        'tipos_contrato': TipoContrato.choices,
        'niveles_riesgo': [
            ('I', 'I — Riesgo mínimo'),
            ('II', 'II — Riesgo bajo'),
            ('III', 'III — Riesgo medio'),
            ('IV', 'IV — Riesgo alto'),
            ('V', 'V — Riesgo máximo'),
        ],
    })


@login_required
@role_required(*ROLES_CAJA)
@requiere_modulo('nomina')
@require_GET
def empleado_buscar(request):
    """JSON para el selector de empleados (gastos / egresos)."""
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
# Anticipos / Novedades
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def anticipo_list(request):
    empresa = obtener_empresa_actual(request)
    from .models import AnticipoNomina, EstadoAnticipo
    qs = AnticipoNomina.objects.filter(empleado__empresa=empresa).select_related(
        'empleado', 'gasto',
    )
    estado = (request.GET.get('estado') or '').strip()
    if estado:
        qs = qs.filter(estado=estado)
    qs = qs.order_by('-fecha', '-fecha_registro')[:200]
    return render(request, 'nomina/anticipo_list.html', {
        'titulo': 'Anticipos de nómina',
        'seccion_activa': 'nomina',
        'anticipos': qs,
        'estado': estado,
        'estados': EstadoAnticipo.choices,
    })


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def novedad_list(request):
    empresa = obtener_empresa_actual(request)
    qs = Novedad.objects.filter(empleado__empresa=empresa).select_related(
        'empleado',
    ).order_by('-fecha')[:200]
    return render(request, 'nomina/novedad_list.html', {
        'titulo': 'Novedades',
        'seccion_activa': 'nomina',
        'novedades': qs,
    })


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
@require_http_methods(['GET', 'POST'])
def novedad_create(request):
    empresa = obtener_empresa_actual(request)
    datos = {}
    if request.method == 'POST':
        datos = request.POST.dict()
        try:
            emp_id = datos.get('empleado')
            empleado = Empleado.objects.filter(pk=emp_id, empresa=empresa).first()
            if not empleado:
                raise ValueError('Selecciona un empleado válido.')
            services.registrar_novedad(
                empresa,
                request.user,
                empleado,
                concepto_id=datos.get('concepto'),
                fecha=datos.get('fecha'),
                valor_total=datos.get('valor_total') or datos.get('valor'),
                cantidad=datos.get('cantidad') or 1,
                valor_unitario=datos.get('valor_unitario'),
                descripcion=datos.get('descripcion') or '',
            )
            messages.success(request, 'Novedad registrada.')
            return redirect('nomina:novedad_list')
        except ValueError as e:
            messages.error(request, str(e))
        except Exception as e:
            messages.error(request, str(e))
    empleados = services.listar_empleados(empresa, estado=EstadoEmpleado.ACTIVO)
    from .models import ConceptoNomina
    conceptos = ConceptoNomina.objects.filter(empresa=empresa, activo=True).order_by('tipo', 'nombre')
    return render(request, 'nomina/novedad_form.html', {
        'titulo': 'Nueva novedad',
        'seccion_activa': 'nomina',
        'datos': datos,
        'empleados': empleados,
        'conceptos': conceptos,
    })


# ---------------------------------------------------------------------------
# Períodos y liquidaciones
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def periodo_list(request):
    empresa = obtener_empresa_actual(request)
    periodos = PeriodoNomina.objects.filter(empresa=empresa).order_by('-anio', '-mes', '-numero_periodo')
    return render(request, 'nomina/periodo_list.html', {
        'titulo': 'Períodos de nómina',
        'seccion_activa': 'nomina',
        'periodos': periodos,
    })


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
@require_http_methods(['GET', 'POST'])
def periodo_create(request):
    empresa = obtener_empresa_actual(request)
    hoy = date.today()
    if request.method == 'POST':
        try:
            anio = int(request.POST.get('anio') or hoy.year)
            mes = int(request.POST.get('mes') or hoy.month)
            tipo = request.POST.get('tipo_periodo') or TipoPeriodo.MENSUAL
            numero = int(request.POST.get('numero_periodo') or 1)
            # crear_periodo devuelve (periodo, creado)
            periodo, creado = services.crear_periodo(
                empresa, anio, mes, tipo_periodo=tipo, numero_periodo=numero,
            )
            if creado:
                messages.success(request, f'Período {periodo} creado.')
            else:
                messages.info(request, f'El período {periodo} ya existía.')
            return redirect('nomina:periodo_detail', pk=periodo.pk)
        except ValueError as e:
            messages.error(request, str(e))
        except Exception as e:
            messages.error(request, str(e))
    return render(request, 'nomina/periodo_form.html', {
        'titulo': 'Nuevo período',
        'seccion_activa': 'nomina',
        'anio': hoy.year,
        'mes': hoy.month,
        'tipos_periodo': TipoPeriodo.choices,
    })


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def periodo_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    periodo = get_object_or_404(PeriodoNomina, pk=pk, empresa=empresa)
    liquidaciones = periodo.liquidaciones.select_related('empleado').order_by('empleado__apellidos')
    resumen = services.resumen_periodo(periodo)
    return render(request, 'nomina/periodo_detail.html', {
        'titulo': str(periodo),
        'seccion_activa': 'nomina',
        'periodo': periodo,
        'liquidaciones': liquidaciones,
        'resumen': resumen,
    })


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
@require_http_methods(['POST'])
def periodo_liquidar(request, pk):
    empresa = obtener_empresa_actual(request)
    periodo = get_object_or_404(PeriodoNomina, pk=pk, empresa=empresa)
    try:
        resultados, errores = services.liquidar_periodo(empresa, request.user, periodo)
        if resultados:
            messages.success(request, f'{len(resultados)} liquidación(es) calculada(s).')
        for err in (errores or [])[:10]:
            messages.warning(request, err)
        if not resultados and not errores:
            messages.info(request, 'No había empleados activos para liquidar.')
    except ValueError as e:
        messages.error(request, str(e))
    except Exception as e:
        messages.error(request, str(e))
    return redirect('nomina:periodo_detail', pk=periodo.pk)


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def liquidacion_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    liq = get_object_or_404(
        Liquidacion.objects.select_related('empleado', 'periodo', 'contrato', 'gasto'),
        pk=pk, empresa=empresa,
    )
    metodos = []
    if liq.estado == EstadoLiquidacion.CALCULADA:
        try:
            from ingresos_egresos import services as egresos_svc
            metodos = list(egresos_svc.metodos_disponibles(empresa))
        except Exception:
            metodos = []
    return render(request, 'nomina/liquidacion_detail.html', {
        'titulo': f'Liquidación · {liq.empleado}',
        'seccion_activa': 'nomina',
        'liquidacion': liq,
        'metodos': metodos,
    })


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
@require_http_methods(['POST'])
def liquidacion_pagar(request, pk):
    empresa = obtener_empresa_actual(request)
    liq = get_object_or_404(Liquidacion, pk=pk, empresa=empresa)
    try:
        metodo_id = request.POST.get('metodo_pago') or request.POST.get('metodo_id')
        if not metodo_id:
            raise ValueError('Selecciona un método de pago.')
        services.pagar_liquidacion(
            empresa, request.user, liq,
            metodo_id=metodo_id,
            fecha=request.POST.get('fecha') or None,
            observaciones=request.POST.get('observaciones') or '',
        )
        messages.success(request, 'Liquidación marcada como pagada.')
    except ValueError as e:
        messages.error(request, str(e))
    except Exception as e:
        messages.error(request, str(e))
    return redirect('nomina:liquidacion_detail', pk=liq.pk)


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def liquidacion_pdf(request, pk):
    empresa = obtener_empresa_actual(request)
    liq = get_object_or_404(Liquidacion, pk=pk, empresa=empresa)
    # Placeholder: si existe generador de PDF en services, usarlo
    gen = getattr(services, 'generar_pdf_liquidacion', None)
    if gen:
        pdf = gen(liq)
        resp = HttpResponse(pdf, content_type='application/pdf')
        resp['Content-Disposition'] = f'inline; filename="liquidacion_{liq.pk}.pdf"'
        return resp
    messages.info(request, 'La generación de PDF aún no está disponible.')
    return redirect('nomina:liquidacion_detail', pk=liq.pk)


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def periodo_pdfs_zip(request, pk):
    empresa = obtener_empresa_actual(request)
    periodo = get_object_or_404(PeriodoNomina, pk=pk, empresa=empresa)
    gen = getattr(services, 'generar_zip_pdfs_periodo', None)
    if gen:
        data = gen(periodo)
        resp = HttpResponse(data, content_type='application/zip')
        resp['Content-Disposition'] = f'attachment; filename="nomina_{periodo.anio}_{periodo.mes:02d}.zip"'
        return resp
    messages.info(request, 'La descarga masiva de PDFs aún no está disponible.')
    return redirect('nomina:periodo_detail', pk=periodo.pk)


@login_required
@role_required(*ROLES)
@requiere_modulo('nomina')
def reportes(request):
    empresa = obtener_empresa_actual(request)
    resumen = services.resumen_dashboard(empresa)
    return render(request, 'nomina/reportes.html', {
        'titulo': 'Reportes de nómina',
        'seccion_activa': 'nomina',
        **resumen,
    })
