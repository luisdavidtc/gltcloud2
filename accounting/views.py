"""
Vistas de la app `accounting` (Contabilidad).

Fase 1: solo arquitectura. `dashboard` es el punto de entrada al que
llega el usuario después de pasar el flujo de OTP de `security`
(ver `templates/base.html`, enlace del sidebar `security:gate
'contabilidad' ?next=accounting:dashboard`) y muestra las 12 tarjetas
del módulo, agrupadas por categoría (Fase 3: rediseño visual). Cada
tarjeta lleva a `en_desarrollo`, una vista genérica (mismo patrón que
`core.views.modulo_en_desarrollo`, pero propia de esta app para no
mezclar metadata de Contabilidad dentro de `core`) que por ahora solo
informa "Próximamente" — la lógica contable real de cada pantalla es
la Fase 2.

Cadena de decoradores (mismo orden que usa el resto del ERP, ver
`purchases/views.py`):
    1. `@login_required`           -> exige sesión iniciada.
    2. `@contabilidad_required`    -> exige rol Administrador o Contador.
    3. `@requiere_modulo('contabilidad')` -> exige que la empresa tenga
       contratado el módulo (igual que cualquier otro módulo del ERP).
    4. `@requiere_acceso_seguro('contabilidad')` -> refuerza el OTP de
       `security` también aquí, por si alguien intenta entrar por URL
       directa saltándose el enlace del sidebar (mismo `ModuloProtegido`
       'contabilidad' que ya existe, sin tocar nada de `security`).
"""

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse

from core.modulos import requiere_modulo
from security.decorators import requiere_acceso_seguro

from .permissions import contabilidad_required

# Catálogo de tarjetas del Dashboard de Contabilidad. Metadata de
# presentación únicamente (igual que `core.views.CATALOGO_PROXIMAMENTE`):
# título, ícono, color, descripción corta, categoría (agrupación visual
# del rediseño Fase 3) e información secundaria (dato ilustrativo que
# se muestra en la tarjeta; la Fase 2 lo reemplazará por el dato real
# calculado a partir de los modelos contables, que todavía no existen).
# La Fase 2 irá reemplazando, una por una, la URL de cada tarjeta de
# `accounting:en_desarrollo` a su propia vista real, sin tocar las demás.
#
# El orden de la lista define el orden de agrupación por categoría que
# usa `{% regroup %}` en `accounting/dashboard.html`.
CATALOGO_MODULOS = [
    # ---- Catálogo ----
    {
        'codigo': 'plan-cuentas', 'titulo': 'Plan de cuentas',
        'icono': 'bi-list-columns-reverse', 'color': '#2563eb',
        'categoria': 'Catálogo',
        'descripcion': 'Catálogo de cuentas contables de la empresa.',
        'info_secundaria': 'Plan de cuentas',
        'info_icono': 'bi-diagram-3',
        'url_name': 'accounting:plan_cuentas',
    },
    {
        'codigo': 'configuracion-contable', 'titulo': 'Configuración Contable',
        'icono': 'bi-gear-wide-connected', 'color': '#64748b',
        'categoria': 'Catálogo',
        'descripcion': 'Parámetros, periodos e impuestos del módulo contable.',
        'info_secundaria': 'Períodos e impuestos',
        'info_icono': 'bi-calendar-check',
        'url_name': 'accounting:configuracion',
    },
    # ---- Procesos Contables ----
    {
        'codigo': 'asientos-contables', 'titulo': 'Asientos contables',
        'icono': 'bi-journal-plus', 'color': '#16a34a',
        'categoria': 'Procesos Contables',
        'descripcion': 'Registro manual y automático de movimientos contables.',
        'info_secundaria': 'Asientos del mes',
        'info_icono': 'bi-clock-history',
        'url_name': 'accounting:asientos_list',
    },
    {
        'codigo': 'comprobantes', 'titulo': 'Comprobantes',
        'icono': 'bi-receipt', 'color': '#0891b2',
        'categoria': 'Procesos Contables',
        'descripcion': 'Comprobantes de ingreso, egreso y contabilidad.',
        'info_secundaria': 'Comprobantes',
        'info_icono': 'bi-file-earmark-text',
        'url_name': 'accounting:comprobantes_list',
    },
    {
        'codigo': 'bancos', 'titulo': 'Bancos y cuentas',
        'icono': 'bi-bank2', 'color': '#2563eb',
        'categoria': 'Procesos Contables',
        'descripcion': 'Banco principal, caja mayor y bancos (Bancolombia, transferencias…). Saldos reales de tesorería.',
        'info_secundaria': 'Saldos al día',
        'info_icono': 'bi-wallet2',
        'url_name': 'accounting:bancos',
    },
    {
        'codigo': 'conciliacion-bancaria', 'titulo': 'Conciliación Bancaria',
        'icono': 'bi-arrow-left-right', 'color': '#1d4ed8',
        'categoria': 'Procesos Contables',
        'descripcion': 'Cruce entre extractos bancarios y movimientos contables.',
        'info_secundaria': 'Extractos',
        'info_icono': 'bi-hourglass-split',
        'url_name': 'accounting:conciliacion_list',
    },
    # ---- Libros Contables ----
    {
        'codigo': 'diario-general', 'titulo': 'Diario General',
        'icono': 'bi-journal-text', 'color': '#9333ea',
        'categoria': 'Libros Contables',
        'descripcion': 'Todos los movimientos contables en orden cronológico.',
        'info_secundaria': 'Movimientos',
        'info_icono': 'bi-list-ul',
        'url_name': 'accounting:diario_general',
    },
    {
        'codigo': 'libro-mayor', 'titulo': 'Libro Mayor',
        'icono': 'bi-journals', 'color': '#ca8a04',
        'categoria': 'Libros Contables',
        'descripcion': 'Movimientos y saldos acumulados por cuenta.',
        'info_secundaria': 'Cuentas con saldo',
        'info_icono': 'bi-stack',
        'url_name': 'accounting:libro_mayor',
    },
    {
        'codigo': 'balance-prueba', 'titulo': 'Balance de Prueba',
        'icono': 'bi-clipboard-data', 'color': '#ea580c',
        'categoria': 'Libros Contables',
        'descripcion': 'Verificación de saldos débito y crédito por cuenta.',
        'info_secundaria': 'Actualizado hoy',
        'info_icono': 'bi-check2-circle',
        'url_name': 'accounting:balance_prueba',
    },
    # ---- Estados Financieros ----
    {
        'codigo': 'balance-general', 'titulo': 'Balance General',
        'icono': 'bi-bank', 'color': '#0d3b38',
        'categoria': 'Estados Financieros',
        'descripcion': 'Activos, pasivos y patrimonio de la empresa.',
        'info_secundaria': 'Estado de situación',
        'info_icono': 'bi-calendar3',
        'url_name': 'accounting:balance_general',
    },
    {
        'codigo': 'estado-resultados', 'titulo': 'Estado de Resultados',
        'icono': 'bi-graph-up-arrow', 'color': '#dc2626',
        'categoria': 'Estados Financieros',
        'descripcion': 'Ingresos, costos y gastos del período.',
        'info_secundaria': 'P&L del período',
        'info_icono': 'bi-calendar3',
        'url_name': 'accounting:estado_resultados',
    },
    {
        'codigo': 'cuentas-cobrar', 'titulo': 'Cuentas por Cobrar',
        'icono': 'bi-cash-stack', 'color': '#16a398',
        'categoria': 'Estados Financieros',
        'descripcion': 'Saldos pendientes de cobro a clientes.',
        'info_secundaria': 'Cartera clientes',
        'info_icono': 'bi-arrow-down-circle',
        'url_name': 'accounting:cuentas_por_cobrar',
    },
    {
        'codigo': 'cuentas-pagar', 'titulo': 'Cuentas por Pagar',
        'icono': 'bi-credit-card', 'color': '#ea580c',
        'categoria': 'Estados Financieros',
        'descripcion': 'Saldos pendientes de pago a proveedores.',
        'info_secundaria': 'Obligaciones',
        'info_icono': 'bi-arrow-up-circle',
        'url_name': 'accounting:cuentas_por_pagar',
    },
]

# Índice rápido por código, para que `en_desarrollo` valide el `codigo`
# recibido en la URL contra este mismo catálogo (evita URLs inventadas).
_CATALOGO_POR_CODIGO = {item['codigo']: item for item in CATALOGO_MODULOS}

# Indicadores del dashboard: se calculan en `dashboard()` con datos reales.
# (Los valores de demostración fueron eliminados en la auditoría final.)

PERIODOS_CONTABLES = ['2026', '2025', '2024']


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def dashboard(request):
    """Dashboard de Contabilidad: KPIs reales y tarjetas por categoría."""
    from copy import deepcopy
    from decimal import Decimal

    from . import services
    from . import services_movimientos as mov
    from . import services_libros as libros
    from . import services_estados as est
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    resumen = services.resumen_dashboard(empresa)
    proc = mov.resumen_procesos(empresa)
    lib = libros.resumen_libros(empresa)
    re = est.resumen_estados(empresa)

    def _money(v):
        v = v or Decimal('0')
        return f"${v:,.0f}".replace(',', '.')

    kpis = [
        {
            'label': 'Activos totales',
            'valor': _money(re['total_activo']),
            'icono': 'bi-building',
            'color': '#2563eb',
            'variacion': None,
            'variacion_positiva': None,
        },
        {
            'label': 'Utilidad del período',
            'valor': _money(re['utilidad_neta']),
            'icono': 'bi-graph-up-arrow',
            'color': '#16a34a' if (re['utilidad_neta'] or 0) >= 0 else '#dc2626',
            'variacion': None,
            'variacion_positiva': None,
        },
        {
            'label': 'Por cobrar',
            'valor': _money(re['total_cxc']),
            'icono': 'bi-cash-stack',
            'color': '#16a398',
            'variacion': None,
            'variacion_positiva': None,
        },
        {
            'label': 'Por pagar',
            'valor': _money(re['total_cxp']),
            'icono': 'bi-credit-card',
            'color': '#ea580c',
            'variacion': None,
            'variacion_positiva': None,
        },
        {
            'label': 'Asientos del mes',
            'valor': str(proc['asientos_mes']),
            'icono': 'bi-journal-plus',
            'color': '#16a34a',
            'variacion': None,
            'variacion_positiva': None,
        },
        {
            'label': 'Movimientos contabilizados',
            'valor': f"{lib['movimientos']:,}".replace(',', '.'),
            'icono': 'bi-list-ul',
            'color': '#9333ea',
            'variacion': None,
            'variacion_positiva': None,
        },
    ]

    modulos = deepcopy(CATALOGO_MODULOS)
    for m in modulos:
        if m['codigo'] == 'plan-cuentas':
            n = resumen['cuentas_activas']
            m['info_secundaria'] = f'{n} cuenta{"s" if n != 1 else ""} activa{"s" if n != 1 else ""}'
        elif m['codigo'] == 'configuracion-contable':
            m['info_secundaria'] = f'Período {resumen["periodo_etiqueta"]}'
        elif m['codigo'] == 'asientos-contables':
            m['info_secundaria'] = f'{proc["asientos_mes"]} asiento(s) este mes'
        elif m['codigo'] == 'comprobantes':
            m['info_secundaria'] = f'{proc["comprobantes"]} comprobante(s)'
        elif m['codigo'] == 'conciliacion-bancaria':
            m['info_secundaria'] = (
                f'{proc["extractos_abiertos"]} extracto(s) abierto(s)'
                if proc['extractos_abiertos'] else 'Al día'
            )
        elif m['codigo'] == 'diario-general':
            m['info_secundaria'] = f'{lib["movimientos"]:,} movimiento(s)'.replace(',', '.')
        elif m['codigo'] == 'libro-mayor':
            m['info_secundaria'] = f'{lib["cuentas_con_saldo"]} cuenta(s) con saldo'
        elif m['codigo'] == 'balance-prueba':
            m['info_secundaria'] = f'Actualizado {lib["actualizado"].strftime("%d/%m/%Y")}'
        elif m['codigo'] == 'balance-general':
            m['info_secundaria'] = f'Activos {_money(re["total_activo"])}'
        elif m['codigo'] == 'estado-resultados':
            m['info_secundaria'] = f'Utilidad {_money(re["utilidad_neta"])}'
        elif m['codigo'] == 'cuentas-cobrar':
            m['info_secundaria'] = f'{_money(re["total_cxc"])} por cobrar'
        elif m['codigo'] == 'cuentas-pagar':
            m['info_secundaria'] = f'{_money(re["total_cxp"])} por pagar'

    periodos = list(services.listar_periodos(empresa)[:12])
    periodo_actual = resumen['periodo']
    etiquetas = [p.etiqueta for p in periodos] or PERIODOS_CONTABLES
    periodo_sel = periodo_actual.etiqueta if periodo_actual else (etiquetas[0] if etiquetas else '')

    return render(request, 'accounting/dashboard.html', {
        'modulos': modulos,
        'kpis': kpis,
        'periodos': etiquetas,
        'periodo_actual': periodo_sel,
        'seccion_activa': 'contabilidad',
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def en_desarrollo(request, codigo):
    """Pantalla "Próximamente" para cualquier tarjeta del Dashboard de
    Contabilidad. La lógica contable real de cada una llega en la
    Fase 2 (ver docstring del módulo)."""
    info = _CATALOGO_POR_CODIGO.get(codigo)
    if info is None:
        raise Http404('Pantalla de Contabilidad no reconocida.')

    return render(request, 'accounting/en_desarrollo.html', {
        'titulo_modulo': info['titulo'],
        'icono_modulo': info['icono'],
        'seccion_activa': 'contabilidad',
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def bancos(request):
    """Fase 1 de Bancos: listado de cuentas de tesorería con saldo real.

    Reutiliza `company.PaymentMethod` + `MovimientoMetodoPago` (no crea
    un libro paralelo). Agrupa visualmente:
    - Banco principal (capital de trabajo / compras)
    - Caja mayor y efectivo
    - Bancos y transferencias (Bancolombia, Nequi, etc.)
    """
    from company import tesoreria
    from sales.tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    filas, total = tesoreria.cuentas_tesoreria(empresa)

    from decimal import Decimal

    por_grupo = {}
    for f in filas:
        por_grupo.setdefault(f['clasificacion'], []).append(f)

    grupos = []
    for clave in ('capital', 'caja', 'banco'):
        if clave in por_grupo:
            cuentas = por_grupo[clave]
            grupos.append({
                'clave': clave,
                'titulo': tesoreria.etiqueta_clasificacion(clave),
                'cuentas': cuentas,
                'subtotal': sum((c['saldo'] for c in cuentas), Decimal('0')),
            })

    return render(request, 'accounting/bancos.html', {
        'titulo': 'Bancos y cuentas',
        'seccion_activa': 'contabilidad',
        'grupos': grupos,
        'filas': filas,
        'total_tesoreria': total,
    })



@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def bancos_traslado(request):
    """Traslado entre cuentas de tesorería (Fase 2)."""
    from decimal import Decimal, InvalidOperation
    from datetime import date

    from django.contrib import messages
    from django.shortcuts import redirect

    from company import tesoreria
    from sales.tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    filas, _total = tesoreria.cuentas_tesoreria(empresa)
    # Solo métodos de libro (no el cajón POS efectivo con afecta_caja, o sí incluirlos si no afectan caja abierta)
    # Incluimos todos los listados en cuentas_tesoreria; efectivo POS puede no tener libro MovimientoMetodoPago útil
    cuentas = [f['metodo'] for f in filas if not f['metodo'].afecta_caja]

    datos = {}
    if request.method == 'POST':
        datos = request.POST
        try:
            origen_id = request.POST.get('origen')
            destino_id = request.POST.get('destino')
            origen = next((c for c in cuentas if str(c.pk) == str(origen_id)), None)
            destino = next((c for c in cuentas if str(c.pk) == str(destino_id)), None)
            if origen is None or destino is None:
                raise ValueError('Selecciona cuentas de origen y destino válidas.')
            try:
                valor = Decimal(str(request.POST.get('valor') or '').replace(',', '.').strip())
            except (InvalidOperation, AttributeError):
                raise ValueError('Indica un valor numérico válido.')
            fecha_txt = (request.POST.get('fecha') or '').strip()[:10]
            fecha = date.fromisoformat(fecha_txt) if fecha_txt else None
            concepto = (request.POST.get('concepto') or '').strip()
            egreso, ingreso = tesoreria.trasladar(
                origen, destino, valor, concepto, fecha=fecha, usuario=request.user,
            )
            messages.success(
                request,
                f'Traslado de {tesoreria.dinero(valor)}: {origen.nombre} → {destino.nombre}.',
            )
            return redirect('accounting:bancos')
        except ValueError as e:
            messages.error(request, str(e))

    saldos = {f['metodo'].pk: f['saldo'] for f in filas}
    return render(request, 'accounting/bancos_traslado.html', {
        'titulo': 'Traslado entre cuentas',
        'seccion_activa': 'contabilidad',
        'cuentas': cuentas,
        'saldos': saldos,
        'datos': datos,
        'hoy': __import__('datetime').date.today().isoformat(),
    })



# ===========================================================================
# Plan de cuentas
# ===========================================================================

@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def plan_cuentas(request):
    from . import services
    from .models import ClaseCuenta
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    from django.contrib import messages
    from django.db import IntegrityError
    from django.shortcuts import redirect
    from .catalogo_archivo import exportar_plan, importar_plan

    if request.method == 'POST':
        try:
            nuevas, existentes = importar_plan(empresa, request.user, request.FILES.get('archivo'))
        except ValueError as exc:
            messages.error(request, str(exc))
        except IntegrityError:
            messages.error(request, 'El catálogo cambió durante la importación. Vuelve a intentarlo.')
        else:
            messages.success(request, f'{nuevas} cuentas importadas. {existentes} cuentas existentes conservadas.')
        return redirect('accounting:plan_cuentas')
    if request.GET.get('exportar') == 'csv':
        return exportar_plan(empresa)

    q = (request.GET.get('q') or '').strip()
    clase = (request.GET.get('clase') or '').strip()
    from .models import CuentaContable, NaturalezaCuenta
    naturaleza = request.GET.get('naturaleza', '')
    estado = request.GET.get('estado', 'todas' if request.GET.get('inactivas') == '1' else 'activas')
    vista = request.GET.get('vista', 'detallado')
    cuentas = services.listar_cuentas(empresa, q=q, clase=clase, solo_activas=estado == 'activas')
    if estado == 'inactivas':
        cuentas = cuentas.filter(activa=False)
    if naturaleza in dict(NaturalezaCuenta.choices):
        cuentas = cuentas.filter(naturaleza=naturaleza)
    if vista == 'sencillo' and not q:
        cuentas = cuentas.filter(nivel__lte=2)
    cuentas = cuentas.select_related('padre')
    cuenta_id = request.GET.get('cuenta', '')
    seleccion = (CuentaContable.objects.filter(empresa=empresa, pk=cuenta_id).select_related('padre').first()
                 if cuenta_id.isascii() and cuenta_id.isdigit() and len(cuenta_id) < 19 else None)
    seleccion = seleccion or cuentas.first()
    filtros = request.GET.copy()
    for clave in ('cuenta', 'panel', 'exportar'):
        filtros.pop(clave, None)
    return render(request, 'accounting/plan_cuentas.html', {
        'titulo': 'Plan de cuentas', 'seccion_activa': 'contabilidad',
        'cuentas': cuentas, 'q': q, 'clase': clase, 'clases': ClaseCuenta.choices,
        'naturaleza': naturaleza, 'naturalezas': NaturalezaCuenta.choices,
        'estado': estado, 'vista': vista, 'filtros': filtros.urlencode(),
        'seleccion': seleccion, 'panel': request.GET.get('panel', 'info'),
        'subcuentas': seleccion.hijos.filter(empresa=empresa) if seleccion else (),
        'historial': seleccion.historial.select_related('history_user')[:50] if seleccion else (),
        'total': cuentas.count(), 'tiene_plan': CuentaContable.objects.filter(empresa=empresa).exists(),
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def plan_cuentas_sembrar(request):
    from django.contrib import messages
    from django.shortcuts import redirect

    from . import services
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:plan_cuentas')
    empresa = obtener_empresa_actual(request)
    n = services.sembrar_plan_cuentas(empresa, request.user)
    services.sembrar_impuestos(empresa)
    services.asegurar_periodo_actual(empresa)
    if n:
        messages.success(
            request,
            f'Se cargó el plan de cuentas PUC base ({n} cuentas) e impuestos iniciales.',
        )
    else:
        messages.info(request, 'La empresa ya tiene un plan de cuentas.')
    return redirect('accounting:plan_cuentas')


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def plan_cuentas_crear(request):
    from django.contrib import messages
    from django.shortcuts import redirect

    from . import services
    from .models import ClaseCuenta, NaturalezaCuenta, TipoCuenta
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    datos = {'padre': request.GET.get('padre', '')}
    if request.method == 'POST':
        datos = request.POST.dict()
        try:
            cuenta = services.crear_cuenta(empresa, request.user, datos)
            messages.success(request, f'Cuenta {cuenta.codigo} · {cuenta.nombre} creada.')
            return redirect('accounting:plan_cuentas')
        except Exception as e:
            messages.error(request, str(e))
    padres = services.listar_cuentas(empresa, solo_activas=True)
    return render(request, 'accounting/plan_cuentas_form.html', {
        'titulo': 'Nueva cuenta contable',
        'seccion_activa': 'contabilidad',
        'datos': datos,
        'cuenta': None,
        'padres': padres,
        'clases': ClaseCuenta.choices,
        'naturalezas': NaturalezaCuenta.choices,
        'tipos': TipoCuenta.choices,
        'es_nuevo': True,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def plan_cuentas_editar(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services
    from .models import ClaseCuenta, CuentaContable, NaturalezaCuenta, TipoCuenta
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    cuenta = get_object_or_404(CuentaContable, pk=pk, empresa=empresa)
    if request.method == 'POST':
        datos = request.POST.dict()
        datos.setdefault('activa', '0')
        datos.setdefault('acepta_movimiento', '0')
        try:
            services.actualizar_cuenta(cuenta, datos)
            messages.success(request, f'Cuenta {cuenta.codigo} actualizada.')
            return redirect('accounting:plan_cuentas')
        except Exception as e:
            messages.error(request, str(e))
            datos_form = datos
    else:
        datos_form = {
            'codigo': cuenta.codigo,
            'nombre': cuenta.nombre,
            'descripcion': cuenta.descripcion,
            'naturaleza': cuenta.naturaleza,
            'tipo': cuenta.tipo,
            'acepta_movimiento': '1' if cuenta.acepta_movimiento else '',
            'activa': '1' if cuenta.activa else '',
            'padre': cuenta.padre_id or '',
        }
    padres = services.listar_cuentas(empresa, solo_activas=True).exclude(pk=cuenta.pk)
    return render(request, 'accounting/plan_cuentas_form.html', {
        'titulo': f'Editar · {cuenta.codigo}',
        'seccion_activa': 'contabilidad',
        'datos': datos_form,
        'cuenta': cuenta,
        'padres': padres,
        'clases': ClaseCuenta.choices,
        'naturalezas': NaturalezaCuenta.choices,
        'tipos': TipoCuenta.choices,
        'es_nuevo': False,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def plan_cuentas_desactivar(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services
    from .models import CuentaContable
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:plan_cuentas')
    empresa = obtener_empresa_actual(request)
    cuenta = get_object_or_404(CuentaContable, pk=pk, empresa=empresa)
    try:
        services.desactivar_cuenta(cuenta)
        messages.success(request, f'Cuenta {cuenta.codigo} desactivada.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:plan_cuentas')


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def plan_cuentas_eliminar(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services
    from .models import CuentaContable
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:plan_cuentas')
    empresa = obtener_empresa_actual(request)
    cuenta = get_object_or_404(CuentaContable, pk=pk, empresa=empresa)
    codigo = cuenta.codigo
    try:
        services.eliminar_cuenta(cuenta)
        messages.success(request, f'Cuenta {codigo} eliminada.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:plan_cuentas')


# ===========================================================================
# Configuración contable
# ===========================================================================

@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def configuracion(request):
    from django.contrib import messages
    from django.shortcuts import redirect

    from company.models import PaymentMethod
    from . import integraciones, services, services_movimientos as mov
    from .models import IntegracionContable, TipoImpuesto
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    cfg = services.obtener_o_crear_config(empresa, request.user)
    if request.method == 'POST' and request.POST.get('form') == 'integraciones':
        try:
            integraciones.guardar_parametros(empresa, request.POST)
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, 'Parametrización de integraciones guardada.')
        return redirect(reverse('accounting:configuracion') + '?tab=integraciones')
    if request.method == 'POST' and request.POST.get('form') == 'vincular_integracion':
        try:
            integraciones.vincular_asiento_manual(empresa, request.POST.get('evento_id'), request.POST.get('asiento_id'))
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, 'Pendiente conciliado con el asiento manual.')
        return redirect(reverse('accounting:configuracion') + '?tab=integraciones')
    if request.method == 'POST' and request.POST.get('form') == 'reintentar_integraciones':
        ids = list(IntegracionContable.objects.filter(empresa=empresa, procesada=False).values_list('id', flat=True)[:50])
        for pk in ids:
            integraciones.procesar(pk)
        messages.info(request, 'Consulta los pendientes que todavía requieren revisión.')
        return redirect(reverse('accounting:configuracion') + '?tab=integraciones')
    if request.method == 'POST' and request.POST.get('form') == 'numeracion':
        try:
            mov.configurar_numeracion_comprobantes(empresa, request.POST)
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, 'Numeración de comprobantes actualizada.')
        return redirect(reverse('accounting:configuracion') + '?tab=numeracion')
    if request.method == 'POST' and request.POST.get('form') == 'parametros':
        datos = request.POST.dict()
        # checkboxes no enviados
        for flag in (
            'exigir_periodo_abierto', 'permitir_asientos_futuros',
            'numeracion_asientos_automatica',
        ):
            if flag not in datos:
                datos[f'{flag}_present'] = '1'
        try:
            services.actualizar_config(empresa, request.user, datos)
            messages.success(request, 'Configuración contable guardada.')
            return redirect('accounting:configuracion')
        except Exception as e:
            messages.error(request, str(e))

    cuentas_mov = services.listar_cuentas(empresa, solo_activas=True, solo_movimiento=True)
    periodos = services.listar_periodos(empresa)
    impuestos = services.listar_impuestos(empresa, solo_activos=False)
    return render(request, 'accounting/configuracion.html', {
        'titulo': 'Configuración contable',
        'seccion_activa': 'contabilidad',
        'cfg': cfg,
        'cuentas_integraciones': [
            (clave, nombre, cfg.cuentas_integraciones.get(clave))
            for clave, nombre in (
                *integraciones.CUENTAS.items(),
                *((f'metodo_{metodo.pk}', f'Banco · {metodo.nombre}') for metodo in
                  PaymentMethod.objects.filter(company__empresa=empresa, afecta_caja=False)),
            )
        ],
        'integraciones_pendientes': IntegracionContable.objects.filter(empresa=empresa, procesada=False)[:50],
        'tab': request.GET.get('tab', 'param'),
        'numeracion': list(mov.numeracion_comprobantes(empresa)),
        'cuentas_mov': cuentas_mov,
        'cuentas_compras': [
            (campo, cfg._meta.get_field(campo).verbose_name, getattr(cfg, campo + '_id'))
            for campo in ('cuenta_inventario_compras', 'cuenta_servicios_compras', 'cuenta_activos_compras')
        ],
        'periodos': periodos,
        'impuestos': impuestos,
        'tipos_impuesto': TipoImpuesto.choices,
        'periodo_vigente': services.periodo_vigente(empresa),
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def periodo_crear(request):
    from django.contrib import messages
    from django.shortcuts import redirect

    from . import services
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:configuracion')
    empresa = obtener_empresa_actual(request)
    try:
        p = services.crear_periodo(
            empresa,
            request.POST.get('anio'),
            request.POST.get('mes'),
        )
        messages.success(request, f'Período {p.etiqueta} creado.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:configuracion')


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def periodo_cerrar(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services
    from .models import PeriodoContable
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:configuracion')
    empresa = obtener_empresa_actual(request)
    periodo = get_object_or_404(PeriodoContable, pk=pk, empresa=empresa)
    try:
        services.cerrar_periodo(periodo, request.user)
        messages.success(request, f'Período {periodo.etiqueta} cerrado.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:configuracion')


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def periodo_reabrir(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services
    from .models import PeriodoContable
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:configuracion')
    empresa = obtener_empresa_actual(request)
    periodo = get_object_or_404(PeriodoContable, pk=pk, empresa=empresa)
    try:
        services.reabrir_periodo(periodo, request.user)
        messages.success(request, f'Período {periodo.etiqueta} reabierto.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:configuracion')


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def impuesto_crear(request):
    from django.contrib import messages
    from django.shortcuts import redirect

    from . import services
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:configuracion')
    empresa = obtener_empresa_actual(request)
    try:
        imp = services.crear_impuesto(empresa, request.POST.dict())
        messages.success(request, f'Impuesto {imp.nombre} creado.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:configuracion')


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def impuesto_editar(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services
    from .models import ImpuestoContable
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:configuracion')
    empresa = obtener_empresa_actual(request)
    impuesto = get_object_or_404(ImpuestoContable, pk=pk, empresa=empresa)
    try:
        services.actualizar_impuesto(impuesto, request.POST.dict())
        messages.success(request, f'Impuesto {impuesto.nombre} actualizado.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:configuracion')



# ===========================================================================
# Asientos contables
# ===========================================================================

@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def asientos_list(request):
    from . import services_movimientos as mov
    from .models import EstadoAsiento, OrigenAsiento
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    estado = (request.GET.get('estado') or '').strip()
    asientos = mov.listar_asientos(empresa, q=q, estado=estado)
    from django.core.paginator import Paginator
    page = Paginator(asientos, 30).get_page(request.GET.get('page'))
    return render(request, 'accounting/asientos_list.html', {
        'titulo': 'Asientos contables',
        'seccion_activa': 'contabilidad',
        'asientos': page,
        'q': q,
        'estado': estado,
        'estados': EstadoAsiento.choices,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def asientos_crear(request):
    from django.contrib import messages
    from django.shortcuts import redirect

    from . import services, services_movimientos as mov
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    cuentas = services.listar_cuentas(empresa, solo_activas=True, solo_movimiento=True)
    datos = {'fecha': __import__('datetime').date.today().isoformat(), 'lineas': []}
    if request.method == 'POST':
        datos['concepto'] = request.POST.get('concepto', '')
        datos['fecha'] = request.POST.get('fecha', '')
        datos['referencia'] = request.POST.get('referencia', '')
        # líneas: cuenta_0, debito_0, credito_0, desc_0 ...
        lineas = []
        i = 0
        while True:
            cuenta = request.POST.get(f'cuenta_{i}')
            if cuenta is None and i > 0 and not request.POST.get(f'cuenta_{i+1}'):
                # allow sparse - break after gap
                if i > 20:
                    break
                i += 1
                continue
            if cuenta is None:
                if i > 15:
                    break
                i += 1
                continue
            if cuenta:
                lineas.append({
                    'cuenta': cuenta,
                    'debito': request.POST.get(f'debito_{i}') or '0',
                    'credito': request.POST.get(f'credito_{i}') or '0',
                    'descripcion': request.POST.get(f'desc_{i}') or '',
                })
            i += 1
            if i > 30:
                break
        datos['lineas'] = lineas
        try:
            asiento = mov.crear_asiento(
                empresa, request.user,
                fecha=datos['fecha'],
                concepto=datos['concepto'],
                lineas=lineas,
                referencia=datos.get('referencia') or '',
                contabilizar=request.POST.get('contabilizar') == '1',
            )
            messages.success(request, f'Asiento {asiento.numero_completo} creado.')
            return redirect('accounting:asientos_detail', pk=asiento.pk)
        except ValueError as e:
            messages.error(request, str(e))
    return render(request, 'accounting/asientos_form.html', {
        'titulo': 'Nuevo asiento',
        'seccion_activa': 'contabilidad',
        'cuentas': cuentas,
        'datos': datos,
        'rango_lineas': range(6),
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def asientos_detail(request, pk):
    from django.shortcuts import get_object_or_404

    from .models import AsientoContable
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    asiento = get_object_or_404(
        AsientoContable.objects.select_related('periodo', 'creado_por', 'contabilizado_por'),
        pk=pk, empresa=empresa,
    )
    lineas = asiento.lineas.select_related('cuenta').all()
    return render(request, 'accounting/asientos_detail.html', {
        'titulo': f'Asiento {asiento.numero_completo}',
        'seccion_activa': 'contabilidad',
        'asiento': asiento,
        'lineas': lineas,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def asientos_contabilizar(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services_movimientos as mov
    from .models import AsientoContable
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:asientos_list')
    empresa = obtener_empresa_actual(request)
    asiento = get_object_or_404(AsientoContable, pk=pk, empresa=empresa)
    try:
        mov.contabilizar_asiento(asiento, request.user)
        messages.success(request, f'Asiento {asiento.numero_completo} contabilizado.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:asientos_detail', pk=pk)


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def asientos_anular(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services_movimientos as mov
    from .models import AsientoContable
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:asientos_list')
    empresa = obtener_empresa_actual(request)
    asiento = get_object_or_404(AsientoContable, pk=pk, empresa=empresa)
    try:
        mov.anular_asiento(asiento, request.user, motivo=request.POST.get('motivo') or '')
        messages.success(request, f'Asiento {asiento.numero_completo} anulado.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:asientos_detail', pk=pk)


# ===========================================================================
# Comprobantes
# ===========================================================================

@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def comprobantes_list(request):
    from . import services_movimientos as mov
    from .models import EstadoComprobante, TipoComprobante
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    tipo = (request.GET.get('tipo') or '').strip()
    comps = mov.listar_comprobantes(empresa, q=q, tipo=tipo)
    from django.core.paginator import Paginator
    page = Paginator(comps, 30).get_page(request.GET.get('page'))
    return render(request, 'accounting/comprobantes_list.html', {
        'titulo': 'Comprobantes contables',
        'seccion_activa': 'contabilidad',
        'comprobantes': page,
        'q': q,
        'tipo': tipo,
        'tipos': TipoComprobante.choices,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def comprobantes_crear(request):
    return _formulario_comprobante(request)


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def comprobantes_editar(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect
    from django.core.exceptions import PermissionDenied
    from security.privilegios import tiene_permiso
    from .models import ComprobanteContable, EstadoComprobante
    from .tenant_utils import obtener_empresa_actual

    if not tiene_permiso(request, 'contabilidad.ver'):
        raise PermissionDenied
    comp = get_object_or_404(ComprobanteContable, pk=pk, empresa=obtener_empresa_actual(request))
    if comp.estado != EstadoComprobante.BORRADOR:
        messages.error(request, 'Solo se pueden editar comprobantes en borrador.')
        return redirect('accounting:comprobantes_detail', pk=pk)
    return _formulario_comprobante(request, comp)


def _formulario_comprobante(request, comp=None):
    from django.contrib import messages
    from django.shortcuts import redirect
    from django.utils import timezone

    from . import services, services_movimientos as mov
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    cuentas = services.listar_cuentas(empresa, solo_activas=True, solo_movimiento=True)
    campos = ('fecha', 'concepto', 'tercero_nombre', 'tercero_documento', 'observaciones')
    tipos = [(tipo, nombre) for tipo, nombre, _, _, activo in mov.numeracion_comprobantes(empresa)
             if activo or (comp and comp.tipo == tipo)]
    datos = {'fecha': timezone.localdate().isoformat(), 'tipo': 'diario'}
    filas = []
    if comp:
        datos.update({campo: getattr(comp, campo) for campo in campos})
        datos.update(fecha=comp.fecha.isoformat(), tipo=comp.tipo)
        filas = [
            {'cuenta': str(ln.cuenta_id), 'debito': str(ln.debito),
             'credito': str(ln.credito), 'descripcion': ln.descripcion}
            for ln in comp.lineas.all()
        ]
    if request.method == 'POST':
        datos.update({campo: request.POST.get(campo, '') for campo in campos})
        tipo = comp.tipo if comp else request.POST.get('tipo', '')
        datos['tipo'] = tipo
        filas = [
            {'cuenta': request.POST.get(f'cuenta_{i}', ''),
             'debito': request.POST.get(f'debito_{i}', ''),
             'credito': request.POST.get(f'credito_{i}', ''),
             'descripcion': request.POST.get(f'desc_{i}', '')}
            for i in range(12)
        ]
        lineas = [ln for ln in filas if any(ln.values())]
        valores = {campo: datos[campo] for campo in campos}
        valores.update(lineas=lineas, contabilizar=request.POST.get('accion', 'contabilizar') == 'contabilizar')
        try:
            resultado = (mov.editar_comprobante(comp, request.user, **valores) if comp
                         else mov.crear_comprobante(empresa, request.user, tipo=tipo, **valores))
            messages.success(request, f'Comprobante {resultado.numero_completo} guardado.')
            return redirect('accounting:comprobantes_detail', pk=resultado.pk)
        except ValueError as exc:
            messages.error(request, str(exc))
    filas.extend({} for _ in range(max(0, 12 - len(filas))))
    return render(request, 'accounting/comprobantes_form.html', {
        'titulo': f'Editar {comp.numero_completo}' if comp else 'Nuevo comprobante',
        'seccion_activa': 'contabilidad', 'cuentas': cuentas, 'datos': datos,
        'tipos': tipos, 'filas': filas, 'comprobante': comp,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def comprobantes_detail(request, pk):
    from django.shortcuts import get_object_or_404

    from .models import ComprobanteContable
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    comp = get_object_or_404(
        ComprobanteContable.objects.select_related('asiento'),
        pk=pk, empresa=empresa,
    )
    return render(request, 'accounting/comprobantes_detail.html', {
        'titulo': f'Comprobante {comp.numero_completo}',
        'seccion_activa': 'contabilidad',
        'comprobante': comp,
        'lineas': comp.lineas.select_related('cuenta').all(),
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def comprobantes_anular(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services_movimientos as mov
    from .models import ComprobanteContable
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:comprobantes_list')
    empresa = obtener_empresa_actual(request)
    comp = get_object_or_404(ComprobanteContable, pk=pk, empresa=empresa)
    try:
        mov.anular_comprobante(comp, request.user, motivo=request.POST.get('motivo') or '')
        messages.success(request, f'Comprobante {comp.numero_completo} anulado.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:comprobantes_detail', pk=pk)


# ===========================================================================
# Conciliación bancaria
# ===========================================================================

@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def conciliacion_list(request):
    from company.models import PaymentMethod

    from .models import ExtractoBancario
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    extractos = ExtractoBancario.objects.filter(empresa=empresa).select_related('metodo_pago').order_by('-fecha_fin')
    return render(request, 'accounting/conciliacion_list.html', {
        'titulo': 'Conciliación bancaria',
        'seccion_activa': 'contabilidad',
        'extractos': extractos,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def conciliacion_crear(request):
    from django.contrib import messages
    from django.shortcuts import redirect

    from company.models import PaymentMethod

    from . import services_movimientos as mov
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    metodos = PaymentMethod.activos_de(empresa)
    if request.method == 'POST':
        try:
            ext = mov.crear_extracto(
                empresa, request.user,
                metodo_pago_id=request.POST.get('metodo_pago'),
                fecha_inicio=request.POST.get('fecha_inicio'),
                fecha_fin=request.POST.get('fecha_fin'),
                saldo_inicial=request.POST.get('saldo_inicial') or 0,
                saldo_final=request.POST.get('saldo_final') or 0,
                notas=request.POST.get('notas') or '',
            )
            messages.success(request, 'Extracto creado. Agrega las líneas del banco.')
            return redirect('accounting:conciliacion_detail', pk=ext.pk)
        except ValueError as e:
            messages.error(request, str(e))
    return render(request, 'accounting/conciliacion_form.html', {
        'titulo': 'Nuevo extracto bancario',
        'seccion_activa': 'contabilidad',
        'metodos': metodos,
        'hoy': __import__('datetime').date.today().isoformat(),
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def conciliacion_detail(request, pk):
    from django.shortcuts import get_object_or_404

    from . import services_movimientos as mov
    from .models import ExtractoBancario
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    extracto = get_object_or_404(
        ExtractoBancario.objects.select_related('metodo_pago'),
        pk=pk, empresa=empresa,
    )
    lineas = list(extracto.lineas.all())
    pendientes = sum(1 for l in lineas if not l.conciliado)
    movimientos = mov.movimientos_tesoreria_periodo(extracto)
    return render(request, 'accounting/conciliacion_detail.html', {
        'titulo': f'Extracto · {extracto.metodo_pago.nombre}',
        'seccion_activa': 'contabilidad',
        'extracto': extracto,
        'lineas': lineas,
        'pendientes': pendientes,
        'movimientos': movimientos,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def conciliacion_agregar_linea(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services_movimientos as mov
    from .models import ExtractoBancario
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:conciliacion_list')
    empresa = obtener_empresa_actual(request)
    extracto = get_object_or_404(ExtractoBancario, pk=pk, empresa=empresa)
    try:
        mov.agregar_linea_extracto(
            extracto,
            fecha=request.POST.get('fecha'),
            descripcion=request.POST.get('descripcion') or '',
            valor=request.POST.get('valor') or 0,
            referencia=request.POST.get('referencia') or '',
        )
        messages.success(request, 'Línea agregada al extracto.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:conciliacion_detail', pk=pk)


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def conciliacion_linea(request, linea_id):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services_movimientos as mov
    from .models import LineaExtracto
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:conciliacion_list')
    empresa = obtener_empresa_actual(request)
    linea = get_object_or_404(LineaExtracto, pk=linea_id, extracto__empresa=empresa)
    try:
        mov.conciliar_linea(
            linea,
            movimiento_id=request.POST.get('movimiento_id') or None,
            linea_asiento_id=request.POST.get('linea_asiento_id') or None,
        )
        messages.success(request, 'Línea conciliada.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:conciliacion_detail', pk=linea.extracto_id)


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def conciliacion_desconciliar(request, linea_id):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services_movimientos as mov
    from .models import LineaExtracto
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:conciliacion_list')
    empresa = obtener_empresa_actual(request)
    linea = get_object_or_404(LineaExtracto, pk=linea_id, extracto__empresa=empresa)
    try:
        mov.desconciliar_linea(linea)
        messages.success(request, 'Línea desconciliada.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:conciliacion_detail', pk=linea.extracto_id)


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def conciliacion_auto(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services_movimientos as mov
    from .models import ExtractoBancario
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:conciliacion_list')
    empresa = obtener_empresa_actual(request)
    extracto = get_object_or_404(ExtractoBancario, pk=pk, empresa=empresa)
    n = mov.auto_conciliar_extracto(extracto)
    messages.success(request, f'Se conciliaron automáticamente {n} línea(s).')
    return redirect('accounting:conciliacion_detail', pk=pk)


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def conciliacion_cerrar(request, pk):
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect

    from . import services_movimientos as mov
    from .models import ExtractoBancario
    from .tenant_utils import obtener_empresa_actual

    if request.method != 'POST':
        return redirect('accounting:conciliacion_list')
    empresa = obtener_empresa_actual(request)
    extracto = get_object_or_404(ExtractoBancario, pk=pk, empresa=empresa)
    try:
        mov.cerrar_extracto(extracto, request.user)
        messages.success(request, 'Extracto conciliado y cerrado.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('accounting:conciliacion_detail', pk=pk)



# ===========================================================================
# Libros contables (tiempo real desde asientos contabilizados)
# ===========================================================================

def _fechas_filtro(request):
    from datetime import date
    from .services_libros import _parse_fecha
    hoy = date.today()
    desde = _parse_fecha(request.GET.get('desde'), date(hoy.year, 1, 1))
    hasta = _parse_fecha(request.GET.get('hasta'), hoy)
    return min(desde, hasta), max(desde, hasta)


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def diario_general(request):
    from . import services_libros as libros
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    desde, hasta = _fechas_filtro(request)
    q = (request.GET.get('q') or '').strip()
    data = libros.diario_general(empresa, desde=desde, hasta=hasta, q=q, limit=None if request.GET.get('exportar') in ('pdf', 'xlsx') else 500)
    from .exportaciones import exportar_reporte
    exportacion = exportar_reporte(request, empresa, 'diario-general', 'Diario general', data, desde=desde, hasta=hasta)
    if exportacion is not None:
        return exportacion
    return render(request, 'accounting/diario_general.html', {
        'titulo': 'Diario general',
        'seccion_activa': 'contabilidad',
        'desde': desde.isoformat(),
        'hasta': hasta.isoformat(),
        'q': q,
        **data,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def libro_mayor(request):
    from . import services_libros as libros
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    desde, hasta = _fechas_filtro(request)
    data = libros.resumen_mayor(empresa, desde=desde, hasta=hasta)
    from .exportaciones import exportar_reporte
    exportacion = exportar_reporte(request, empresa, 'libro-mayor', 'Libro mayor', data, desde=desde, hasta=hasta)
    if exportacion is not None:
        return exportacion
    return render(request, 'accounting/libro_mayor.html', {
        'titulo': 'Libro mayor',
        'seccion_activa': 'contabilidad',
        'desde': desde.isoformat(),
        'hasta': hasta.isoformat(),
        **data,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def libro_mayor_cuenta(request, cuenta_id):
    from django.shortcuts import get_object_or_404

    from . import services_libros as libros
    from .models import CuentaContable
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    cuenta = get_object_or_404(CuentaContable, pk=cuenta_id, empresa=empresa)
    desde, hasta = _fechas_filtro(request)
    data = libros.libro_mayor_cuenta(empresa, cuenta, desde=desde, hasta=hasta)
    from .exportaciones import exportar_reporte
    exportacion = exportar_reporte(request, empresa, 'movimientos-cuenta', 'Movimientos por cuenta', data, desde=desde, hasta=hasta)
    if exportacion is not None:
        return exportacion
    return render(request, 'accounting/libro_mayor_cuenta.html', {
        'titulo': f'Mayor · {cuenta.codigo}',
        'seccion_activa': 'contabilidad',
        'desde': desde.isoformat(),
        'hasta': hasta.isoformat(),
        **data,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def balance_prueba(request):
    from . import services_libros as libros
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    desde, hasta = _fechas_filtro(request)
    # Por defecto balance acumulado del ejercicio (desde 1 ene)
    data = libros.balance_prueba(empresa, desde=desde, hasta=hasta)
    from .exportaciones import exportar_reporte
    exportacion = exportar_reporte(request, empresa, 'balance-prueba', 'Balance de prueba', data, desde=desde, hasta=hasta)
    if exportacion is not None:
        return exportacion
    return render(request, 'accounting/balance_prueba.html', {
        'titulo': 'Balance de prueba',
        'seccion_activa': 'contabilidad',
        'desde': desde.isoformat() if desde else '',
        'hasta': hasta.isoformat(),
        **data,
    })



# ===========================================================================
# Estados financieros y cartera
# ===========================================================================

@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def balance_general(request):
    from . import services_estados as est
    from .services_libros import _parse_fecha
    from .tenant_utils import obtener_empresa_actual
    from datetime import date

    empresa = obtener_empresa_actual(request)
    hasta = _parse_fecha(request.GET.get('hasta'), date.today())
    data = est.balance_general(empresa, hasta=hasta)
    from .exportaciones import exportar_reporte
    exportacion = exportar_reporte(request, empresa, 'balance-general', 'Balance general', data, hasta=hasta)
    if exportacion is not None:
        return exportacion
    return render(request, 'accounting/balance_general.html', {
        'titulo': 'Balance general',
        'seccion_activa': 'contabilidad',
        'hasta_str': hasta.isoformat(),
        **data,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def estado_resultados(request):
    from . import services_estados as est
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    desde, hasta = _fechas_filtro(request)
    data = est.estado_resultados(empresa, desde=desde, hasta=hasta)
    from .exportaciones import exportar_reporte
    exportacion = exportar_reporte(request, empresa, 'estado-resultados', 'Estado de resultados', data, desde=desde, hasta=hasta)
    if exportacion is not None:
        return exportacion
    return render(request, 'accounting/estado_resultados.html', {
        'titulo': 'Estado de resultados',
        'seccion_activa': 'contabilidad',
        'desde': desde.isoformat(),
        'hasta': hasta.isoformat(),
        **data,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def cuentas_por_cobrar(request):
    from . import services_estados as est
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    data = est.cuentas_por_cobrar(empresa, q=q)
    return render(request, 'accounting/cuentas_por_cobrar.html', {
        'titulo': 'Cuentas por cobrar',
        'seccion_activa': 'contabilidad',
        'q': q,
        **data,
    })


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def cuentas_por_pagar(request):
    from . import services_estados as est
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    estado = (request.GET.get('estado') or '').strip()
    data = est.cuentas_por_pagar(empresa, q=q, estado=estado)
    return render(request, 'accounting/cuentas_por_pagar.html', {
        'titulo': 'Cuentas por pagar',
        'seccion_activa': 'contabilidad',
        'q': q,
        'estado': estado,
        **data,
    })



@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
def saldos_iniciales(request):
    from django.core.exceptions import PermissionDenied
    from security.privilegios import tiene_permiso
    if not tiene_permiso(request, 'contabilidad.ver'):
        raise PermissionDenied
    from company.models import MigracionEmpresa
    from .models import AsientoContable, ConfiguracionContable, EstadoAsiento, TipoAsiento
    from .tenant_utils import obtener_empresa_actual

    from decimal import Decimal
    from django.utils import timezone
    from django.db.models import F, Sum, Value
    from django.db.models.functions import Coalesce, NullIf
    from activos.models import Activo, Categoria
    from clients.models import Client
    from creditos.models import Credito
    from inventory.models import ProductoEmpresa
    from providers.models import Proveedor
    from purchases.models import CuentaPorPagar
    from .services_libros import _base_lineas

    empresa = obtener_empresa_actual(request)
    apertura = AsientoContable.objects.filter(empresa=empresa, tipo=TipoAsiento.APERTURA).exclude(
        estado=EstadoAsiento.ANULADO,
    ).first()
    lotes = MigracionEmpresa.objects.filter(empresa=empresa).defer(
        'filas', 'resultado', 'correcciones', 'encabezados', 'mapeo',
    )[:30]
    def total(qs, campo):
        return qs.aggregate(total=Sum(campo))['total'] or Decimal('0')

    inventario = ProductoEmpresa.objects.filter(empresa=empresa, producto__inventariable=True, stock__gt=0)
    costo = Coalesce(NullIf(F('costo_promedio'), Value(Decimal('0'))), F('precio_compra'))
    activos = Activo.objects.filter(
        empresa=empresa, fecha_baja__isnull=True, compra_anulada=False,
    ).prefetch_related('depreciaciones')
    cfg = ConfiguracionContable.objects.filter(empresa=empresa).first()
    cuentas_activos = {cuenta for par in Categoria.objects.filter(empresa=empresa).values_list(
        'cuenta_activo_id', 'cuenta_acumulada_id',
    ) for cuenta in par if cuenta}
    saldos = {
        fila['cuenta_id']: (fila['debito'] or Decimal('0')) - (fila['credito'] or Decimal('0'))
        for fila in _base_lineas(empresa, hasta=timezone.localdate()).order_by().values('cuenta_id').annotate(
            debito=Sum('debito'), credito=Sum('credito'),
        )
    }

    def fila(nombre, cantidad, operativo, cuentas=(), signo=1):
        ids = {cuenta for cuenta in cuentas if cuenta}
        contable = signo * sum((saldos.get(cuenta, Decimal('0')) for cuenta in ids), Decimal('0')) if ids else None
        return nombre, cantidad, operativo, contable, operativo - contable if contable is not None else None

    auxiliares = [
        fila('Clientes', Client.objects.filter(empresa=empresa).count(), None),
        fila('Proveedores', Proveedor.objects.filter(empresa=empresa).count(), None),
        fila('Inventario', inventario.count(), total(inventario, F('stock') * costo),
             (cfg.cuenta_inventario_compras_id,) if cfg else ()),
        fila('Activos fijos', len(activos), sum((activo.valor_libros for activo in activos), Decimal('0')), cuentas_activos),
        fila('Cuentas por cobrar', None, total(Credito.objects.filter(empresa=empresa, estado=Credito.Estado.ACTIVO), 'saldo_pendiente'),
             (cfg.cuenta_clientes_id,) if cfg else ()),
        fila('Cuentas por pagar', None, total(CuentaPorPagar.objects.filter(compra__empresa=empresa, saldo_pendiente__gt=0), 'saldo_pendiente'),
             (cfg.cuenta_proveedores_id,) if cfg else (), signo=-1),
    ]
    return render(request, 'accounting/saldos_iniciales.html', {
        'titulo': 'Saldos iniciales', 'seccion_activa': 'contabilidad',
        'apertura': apertura, 'lotes': lotes, 'auxiliares': auxiliares,
    })
