"""
Vistas del Portal Ciudadano — FASE 1: solo estructura visual y datos de demostración.

* Público y SIN la sesión del ERP (no hay autenticación ciudadana real todavía).
* No lee ni escribe modelos; el contenido viene de `contenido.py`, que a futuro
  se sustituye por llamadas a la API de GLT Cloud (ver README_PORTAL.md).
* Apagado por defecto fuera de DEBUG (`settings.PORTAL_CIUDADANO_HABILITADO`): 404.
* Los formularios no tienen `action` ni atributos `name`: aunque se envíen, no
  viaja ningún dato; el navegador solo muestra "Funcionalidad en desarrollo".
"""

from django.conf import settings
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse

from . import contenido as c


def _url(clave, *args):
    return reverse(f'portal:{clave}', args=args)


def _requerir_habilitado():
    if not getattr(settings, 'PORTAL_CIUDADANO_HABILITADO', False):
        raise Http404('El portal ciudadano no está habilitado.')


def _base(clave_activa='', area=''):
    nav = []
    for item in c.NAV:
        if 'hijos' in item:
            hijos = [(et, _url(k), k == clave_activa) for et, k in item['hijos']]
            nav.append({'etiqueta': item['etiqueta'], 'hijos': hijos, 'activo': any(h[2] for h in hijos)})
        else:
            nav.append({'etiqueta': item['etiqueta'], 'url': _url(item['clave']), 'activo': item['clave'] == clave_activa})
    return {
        'inst': c.INSTITUCION, 'nav': nav, 'ciudadano': c.CIUDADANO,
        'url_ingresar': _url('ingresar'), 'url_registro': _url('registro'), 'url_panel': _url('panel'),
        'clave_activa': clave_activa, 'area': area,
        'menu_cuenta': [(et, _url(k), ic, k == clave_activa) for et, k, ic in c.MENU_CUENTA],
    }


def _filas(p, q):
    acc = p.get('accion')
    out = []
    for fila in p.get('filas', []):
        if q and q.lower() not in ' '.join(fila).lower():
            continue
        celdas = [{
            'v': v, 'der': i in p.get('der', ()),
            'color': c.COLOR_ESTADO.get(v, 'secondary') if i == p.get('estado_col') else '',
        } for i, v in enumerate(fila)]
        url = ''
        if acc and acc[1]:
            url = _url(acc[1], fila[acc[2]]) if acc[2] is not None else _url(acc[1])
        out.append({'celdas': celdas, 'url': url})
    return out


def inicio(request):
    _requerir_habilitado()
    ctx = _base('inicio')
    ctx.update(
        accesos=[(et, _url(k), ic) for et, k, ic in c.ACCESOS_RAPIDOS],
        noticias=c.NOTICIAS, avisos=c.AVISOS, calendario=c.CALENDARIO,
        url_tramites=_url('tramites'), url_noticias=_url('noticias'), url_avisos=_url('avisos'),
        url_contacto=_url('contacto'),
    )
    return render(request, 'portal/inicio.html', ctx)


def pagina(request, clave):
    """Una sola vista para todas las páginas genéricas (ver `contenido.PAGINAS`)."""
    _requerir_habilitado()
    p = c.PAGINAS.get(clave)
    if p is None:
        raise Http404
    ctx = _base(clave, p['area'])
    ctx['p'] = p
    ctx['plantilla_tipo'] = f'portal/tipos/{p["tipo"]}.html'
    q = request.GET.get('q', '').strip()[:80] if p.get('buscable') else ''
    ctx['q'] = q

    tipo = p['tipo']
    if tipo == 'tabla':
        ctx['filas'] = _filas(p, q)
        ctx['accion_etiqueta'] = p['accion'][0] if p.get('accion') else ''
        ctx['accion_inactiva'] = bool(p.get('accion') and not p['accion'][1])
    elif tipo == 'tarjetas':
        ctx['tarjetas'] = [(t, d, i, _url(k) if k else '') for t, d, i, k in p.get('tarjetas', [])]
    elif tipo == 'tramites':
        ctx['tramites'] = [dict(t, url=_url('tramite_detalle', t['slug'])) for t in c.TRAMITES
                           if not q or q.lower() in (t['titulo'] + ' ' + t['descripcion']).lower()]
    elif tipo == 'timeline':
        ctx['pasos'] = [(t, f, e, c.COLOR_ESTADO.get(e, 'secondary')) for t, f, e in p['pasos']]
    elif tipo == 'noticias':
        ctx['noticias'] = c.NOTICIAS
    for clave_nav in ('siguiente', 'anterior'):
        if p.get(clave_nav):
            ctx[f'{clave_nav}_url'] = _url(p[clave_nav][1])
            ctx[f'{clave_nav}_etiqueta'] = p[clave_nav][0]
    if p.get('enlaces'):
        ctx['enlaces'] = [(et, _url(k)) for et, k in p['enlaces']]
    if p.get('paso'):
        ctx['pasos_pago'] = [(n, t, n == p['paso'], n < p['paso']) for n, t in
                             ((1, 'Obligaciones'), (2, 'Resumen'), (3, 'Método'), (4, 'Resultado'))]
        ctx['url_inicio_pago'] = _url('pago_seleccion')
    return render(request, 'portal/pagina.html', ctx)


def ficha_inmueble(request, codigo):
    _requerir_habilitado()
    inmueble = c.INMUEBLES.get(codigo)
    if inmueble is None:
        raise Http404('Inmueble de demostración no encontrado.')
    ctx = _base('catastro', 'catastro')
    ctx.update(codigo=codigo, inmueble=inmueble, color=c.COLOR_ESTADO.get(inmueble['estado'], 'secondary'),
               url_volver=_url('catastro'), url_obligaciones=_url('tributos_resumen'), url_movimientos=_url('tributos_movimientos'))
    return render(request, 'portal/ficha_inmueble.html', ctx)


def tramite_detalle(request, slug):
    _requerir_habilitado()
    tramite = next((t for t in c.TRAMITES if t['slug'] == slug), None)
    if tramite is None:
        raise Http404
    ctx = _base('tramites', 'tramites')
    ctx.update(tramite=tramite, url_volver=_url('tramites'), url_cita=_url('cita'),
               campos=c.F_PERSONA[:4])
    return render(request, 'portal/tramite_detalle.html', ctx)
