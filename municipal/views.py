"""
Vistas de Gestión Municipal — FASE 1: solo estructura visual.

Tres vistas, todas dirigidas por `catalogo.py`:

* `inicio`     -> /municipal/ redirige al Dashboard general.
* `modulo`     -> página de entrada de cada módulo (tarjetas de sus submódulos).
* `seccion`    -> página de cada submódulo (tabla / formulario / dashboard).

Ninguna vista lee ni escribe modelos: los datos son de demostración
(`demo.py`) y los formularios no tienen ninguna acción de guardado.
Cuando un submódulo tenga lógica real, se le crea su propia vista y URL
(declarada ANTES de la ruta genérica en `urls.py`) sin tocar el resto.
"""

from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse

from . import dashboard_demo
from .acceso import municipal_requerido
from .catalogo import MODULOS, obtener_modulo, obtener_seccion
from .demo import campos_formulario, filtros, generar_filas, generar_kpis

_CLASE_COLUMNA = {'monto': 'text-end', 'pct': 'text-end', 'num': 'text-end'}


def _contexto(modulo=None, seccion=None, **extra):
    ctx = {
        # Mantiene resaltada la sección en el menú (ver templates/base.html).
        'seccion_activa': 'municipal',
        'mun_modulo_slug': modulo['slug'] if modulo else '',
        'mun_seccion_slug': seccion['slug'] if seccion else '',
        'modulo': modulo,
        'seccion': seccion,
    }
    ctx.update(extra)
    return ctx


@municipal_requerido
def inicio(request):
    return redirect('municipal:seccion', modulo='panel', seccion='dashboard-general')


def _render_dashboard(request, modulo, seccion):
    return render(request, 'municipal/dashboard.html', _contexto(
        modulo, seccion,
        kpis=dashboard_demo.KPIS, recaudacion=dashboard_demo.RECAUDACION,
        presupuesto=dashboard_demo.PRESUPUESTO, actividad=dashboard_demo.ACTIVIDAD,
        alertas=dashboard_demo.ALERTAS, modulos_acceso=[m for m in MODULOS if m['slug'] != 'panel'],
    ))


@municipal_requerido
def modulo(request, modulo):
    m = obtener_modulo(modulo)
    if m is None:
        raise Http404('Módulo municipal no reconocido.')
    return render(request, 'municipal/modulo.html', _contexto(m))


@municipal_requerido
def seccion(request, modulo, seccion):
    m, s = obtener_seccion(modulo, seccion)
    if s is None:
        raise Http404('Sección municipal no reconocida.')

    if s['tipo'] == 'dashboard':
        return _render_dashboard(request, m, s)

    if s['tipo'] == 'formulario':
        return render(request, 'municipal/seccion_formulario.html', _contexto(m, s))

    columnas = s['columnas']
    filas = generar_filas(f'{m["slug"]}:{s["slug"]}', columnas)
    enlace = None
    if s.get('enlace_existente'):
        etiqueta, nombre_url = s['enlace_existente']
        try:
            enlace = {'etiqueta': etiqueta, 'url': reverse(nombre_url)}
        except NoReverseMatch:
            enlace = None

    return render(request, 'municipal/seccion.html', _contexto(
        m, s,
        columnas_ui=[{'etiqueta': c[0], 'clase': _CLASE_COLUMNA.get(c[1], '')} for c in columnas],
        filas=filas, kpis=generar_kpis(columnas, filas),
        campos=campos_formulario(columnas), filtros=filtros(columnas),
        enlace_existente=enlace,
    ))
