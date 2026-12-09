"""
Panel administrativo de la Tienda Online (para la empresa).

Cada vista exige, en este orden: sesión, rol y módulo `tienda_online` activo
(el mismo decorador que protege el resto de módulos). Todos los objetos se
buscan SIEMPRE dentro de `request.empresa`, así que una empresa nunca ve ni
modifica la tienda, productos o pedidos de otra, aunque manipule los IDs.
"""

import logging
import os
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from core.modulos import requiere_modulo
from inventory.ia.almacenamiento import ErrorAlmacenamientoIA
from inventory.models import Category, Product, ProductoEmpresa

from django.http import Http404

from . import presentacion, services, temas
from .forms import (
    BannerForm, CategoriasDestacadasForm, ConfiguracionForm, ContactoForm, IdentidadForm, InicioForm, PagosForm,
    TemaForm, preparar_fotos,
)
from .forms_producto import ProductoTiendaForm
from .pagos import wompi
from .resumen import estado_configuracion, resumen_periodo
from .models import PagoOnline, PagoWebhook, PedidoOnline, TiendaBanner, TiendaConfig, TiendaProductoDestacado, TiendaProductoImagen

ROLES_PANEL = ('admin', 'vendedor', 'gerente')
ROLES_AJUSTES = ('admin',)
ROLES_FACTURAR = ('admin', 'vendedor')
SECCION = 'tienda_online'
logger = logging.getLogger(__name__)


def _empresa(request):
    return request.empresa


def _render(request, plantilla, contexto):
    contexto.setdefault('seccion_activa', SECCION)
    return render(request, plantilla, contexto)


def _url_publica(request, empresa):
    return request.build_absolute_uri(reverse('tienda_publica:catalogo', args=[empresa.slug]))


def _preparar_imagen(form, campo):
    if os.getenv('VERCEL') != '1' or not form.files.get(campo):
        return
    archivo = form.cleaned_data[campo]
    extension = archivo.name.rpartition('.')[2].lower()
    if not (extension.isascii() and extension.isalnum() and len(extension) <= 10):
        extension = 'img'
    archivo.name = f'r2-{uuid4().hex}.{extension}'
    getattr(form.instance, campo).name = archivo.name


def _error_imagen(form, campo, anterior, error):
    setattr(form.instance, campo, anterior)
    if isinstance(error, ErrorAlmacenamientoIA):
        mensaje = str(error)
    else:
        logger.warning('No se pudo guardar %s de Tienda Online (%s)', campo, type(error).__name__)
        mensaje = 'No se pudo guardar la imagen. Verifica el almacenamiento y vuelve a adjuntarla.'
    form.add_error(campo, mensaje)


def _next_seguro(request, por_defecto):
    destino = request.POST.get('next') or ''
    if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
        return destino
    return por_defecto


# ------------------------------------------------------------------ resumen

@login_required
@role_required(*ROLES_PANEL)
@requiere_modulo(services.CODIGO_MODULO)
def resumen(request):
    empresa = _empresa(request)
    config = TiendaConfig.para_empresa(empresa)
    disponible = services.tienda_disponible(empresa, config)
    return _render(request, 'tienda/admin/resumen.html', {
        'titulo': 'Tienda online', 'moneda': empresa.moneda,
        'url_publica': _url_publica(request, empresa),
        'disponible': disponible,
        'seccion_tienda': 'resumen',
        **resumen_periodo(empresa, request.GET.get('dias')),
        **estado_configuracion(empresa, config, disponible),
    })


# ------------------------------------------------------------------ diseño
# Todas las vistas de esta sección: sesión + rol admin + módulo activo, y TODO se
# busca dentro de `request.empresa` (nunca por una empresa recibida en la URL o el POST).

SECCIONES_DISENO = (
    ('tema', 'Tema', 'bi-palette'),
    ('identidad', 'Identidad visual', 'bi-brush'),
    ('inicio', 'Página de inicio', 'bi-house'),
    ('banners', 'Banners', 'bi-images'),
    ('categorias', 'Categorías', 'bi-grid-3x3-gap'),
    ('contacto', 'Contacto', 'bi-telephone'),
)
_FORMS_CONFIG = {'tema': TemaForm, 'identidad': IdentidadForm, 'inicio': InicioForm, 'contacto': ContactoForm}
MENSAJES_SECCION = {
    'tema': 'Tema de la tienda actualizado.', 'identidad': 'Identidad visual actualizada.',
    'inicio': 'Página de inicio actualizada.', 'contacto': 'Datos de contacto actualizados.',
    'categorias': 'Categorías del inicio actualizadas.',
}
MAX_PRODUCTOS_DESTACADOS = 24


def _url_diseno(seccion):
    return f"{reverse('tienda:diseno')}?seccion={seccion}"


def _contexto_diseno(request, empresa, config, seccion, form=None, form_categorias=None):
    contexto = {
        'titulo': 'Diseño de tienda', 'config': config, 'seccion_tienda': 'diseno',
        'secciones': SECCIONES_DISENO, 'seccion': seccion, 'form': form,
        'temas': temas.lista_temas(), 'tema_actual': temas.obtener_tema(config.tema),
        'url_publica': _url_publica(request, empresa),
        'disponible': services.tienda_disponible(empresa, config),
    }
    if seccion == 'banners':
        contexto['banners'] = TiendaBanner.objects.filter(empresa=empresa).order_by('posicion', 'orden', 'id')
        contexto['maximos'] = services.MAX_BANNERS
    elif seccion == 'categorias':
        formc = form_categorias or CategoriasDestacadasForm(empresa=empresa)
        elegidas = {d.categoria_id: d.orden for d in empresa.tienda_categorias_destacadas.all()}
        contexto['form_categorias'] = formc
        contexto['filas_categorias'] = [
            {'categoria': c, 'elegida': c.pk in elegidas, 'orden': elegidas.get(c.pk, 0)} for c in formc.disponibles
        ]
    elif seccion == 'inicio':
        contexto['destacados'] = (
            TiendaProductoDestacado.objects.filter(empresa=empresa)
            .select_related('producto_empresa__producto').order_by('orden', 'id')
        )
    return contexto


@login_required
@role_required(*ROLES_AJUSTES)
@requiere_modulo(services.CODIGO_MODULO)
def diseno(request):
    empresa = _empresa(request)
    config = TiendaConfig.para_empresa(empresa)
    seccion = request.POST.get('seccion') or request.GET.get('seccion') or 'tema'
    if seccion not in {c for c, _, _ in SECCIONES_DISENO}:
        seccion = 'tema'

    if request.method == 'POST':
        if seccion == 'categorias':
            form_cat = CategoriasDestacadasForm(request.POST, empresa=empresa)
            if form_cat.is_valid():
                form_cat.save()
                messages.success(request, MENSAJES_SECCION['categorias'])
                return redirect(_url_diseno('categorias'))
            messages.error(request, 'Corrige los errores del formulario.')
            return _render(request, 'tienda/admin/diseno.html',
                           _contexto_diseno(request, empresa, config, seccion, form_categorias=form_cat))
        clase = _FORMS_CONFIG.get(seccion)
        if clase is None:  # banners se editan en sus propias vistas
            return redirect(_url_diseno(seccion))
        logo_anterior = config.logo.name
        form = clase(request.POST, request.FILES, instance=config)
        if form.is_valid():
            if seccion == 'identidad':
                _preparar_imagen(form, 'logo')
            try:
                with transaction.atomic():
                    form.save()
            except OSError as error:
                if seccion != 'identidad' or not request.FILES.get('logo'):
                    raise
                _error_imagen(form, 'logo', logo_anterior, error)
            else:
                messages.success(request, MENSAJES_SECCION[seccion])
                return redirect(_url_diseno(seccion))
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        clase = _FORMS_CONFIG.get(seccion)
        form = clase(instance=config) if clase else None
    return _render(request, 'tienda/admin/diseno.html', _contexto_diseno(request, empresa, config, seccion, form=form))


@login_required
@role_required(*ROLES_AJUSTES)
@requiere_modulo(services.CODIGO_MODULO)
@require_POST
def diseno_restaurar(request):
    config = TiendaConfig.para_empresa(_empresa(request))
    services.restaurar_tema(config)
    messages.success(request, 'Restauramos los colores, la tipografía y los bloques predeterminados del tema.')
    return redirect(_url_diseno('tema'))


@login_required
@role_required(*ROLES_AJUSTES)
@requiere_modulo(services.CODIGO_MODULO)
def diseno_previa(request, codigo):
    """Vista previa de un tema con los datos reales de la empresa. SOLO LECTURA:
    no crea pedidos, no toca el stock ni guarda la elección; el contenido se
    renderiza inerte (sin enlaces ni formularios activos)."""
    if request.method != 'GET':
        return redirect('tienda:diseno')
    if not temas.tema_valido(codigo):
        raise Http404
    empresa = _empresa(request)
    config = TiendaConfig.para_empresa(empresa)
    slug = empresa.slug
    vista = 'catalogo' if request.GET.get('vista') == 'catalogo' else 'inicio'

    publicados = services.productos_publicados(empresa)
    con_datos_reales = publicados.exists()
    contexto = {
        'empresa': empresa, 'config': config, 'slug': slug, 'carrito_unidades': 0,
        'modo_previa': True, 'previa_ejemplo': not con_datos_reales, 'previa_vista': vista,
        'temas_previa': temas.lista_temas(), 'q': '', 'categoria_id': None, 'orden': '', 'ordenes': services.ETIQUETAS_ORDEN,
    }
    contexto.update(presentacion.contexto_tema(config, empresa, tema_codigo=codigo))
    if con_datos_reales:
        contexto.update(
            banners=services.banners_inicio(empresa, config),
            categorias_inicio=services.categorias_inicio(empresa, config),
            productos_destacados=presentacion.anotar_productos(services.destacados(empresa, config), slug, previa=True),
            productos_novedades=presentacion.anotar_productos(services.novedades(empresa, config), slug, previa=True),
        )
        pagina = Paginator(publicados, 12).get_page(1)
        presentacion.anotar_productos(pagina, slug, previa=True)
    else:
        cats, prods = presentacion.datos_de_ejemplo()
        for pe in prods:
            pe.disponibilidad = services.disponibilidad(pe)
            pe.url_producto = '#'
        contexto.update(
            banners=services.banners_inicio(empresa, config), categorias_menu=cats, categorias_inicio=cats,
            productos_destacados=prods[:4], productos_novedades=prods,
        )
        pagina = Paginator(prods, 12).get_page(1)
    contexto['pagina'] = pagina
    contexto['categorias'] = contexto['categorias_menu']
    plantilla = 'tienda/publica/catalogo.html' if vista == 'catalogo' else 'tienda/publica/inicio.html'
    return render(request, plantilla, contexto)


@login_required
@role_required(*ROLES_AJUSTES)
@requiere_modulo(services.CODIGO_MODULO)
def banner_form(request, pk=None):
    empresa = _empresa(request)
    banner = get_object_or_404(TiendaBanner, pk=pk, empresa=empresa) if pk else None
    if request.method == 'POST':
        form = BannerForm(request.POST, request.FILES, instance=banner, empresa=empresa)
        if form.is_valid():
            nuevo = form.save(commit=False)
            nuevo.empresa = empresa
            nuevo.save()
            messages.success(request, 'Banner guardado.')
            return redirect(_url_diseno('banners'))
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = BannerForm(instance=banner, empresa=empresa)
    return _render(request, 'tienda/admin/banner_form.html', {
        'titulo': 'Editar banner' if banner else 'Nuevo banner', 'form': form, 'banner': banner,
        'seccion_tienda': 'diseno',
    })


@login_required
@role_required(*ROLES_AJUSTES)
@requiere_modulo(services.CODIGO_MODULO)
@require_POST
def banner_eliminar(request, pk):
    banner = get_object_or_404(TiendaBanner, pk=pk, empresa=_empresa(request))
    banner.delete()
    messages.success(request, 'Banner eliminado.')
    return redirect(_url_diseno('banners'))


@login_required
@role_required(*ROLES_AJUSTES)
@requiere_modulo(services.CODIGO_MODULO)
@require_POST
def destacar_producto(request, pk):
    """Marca o desmarca un producto como destacado en el inicio (solo guarda la selección)."""
    empresa = _empresa(request)
    pe = get_object_or_404(ProductoEmpresa, pk=pk, empresa=empresa)
    existente = TiendaProductoDestacado.objects.filter(empresa=empresa, producto_empresa=pe).first()
    if existente:
        existente.delete()
        messages.success(request, f'"{pe.producto.nombre}" ya no es un producto destacado.')
    elif TiendaProductoDestacado.objects.filter(empresa=empresa).count() >= MAX_PRODUCTOS_DESTACADOS:
        messages.error(request, f'Puedes destacar hasta {MAX_PRODUCTOS_DESTACADOS} productos.')
    else:
        ultimo = TiendaProductoDestacado.objects.filter(empresa=empresa).order_by('-orden').first()
        TiendaProductoDestacado.objects.create(
            empresa=empresa, producto_empresa=pe, orden=(ultimo.orden + 1) if ultimo else 0,
        )
        messages.success(request, f'"{pe.producto.nombre}" ahora es un producto destacado.')
    return redirect(_next_seguro(request, reverse('tienda:catalogo')))


# ------------------------------------------------------------------ catálogo

@login_required
@role_required(*ROLES_PANEL)
@requiere_modulo(services.CODIGO_MODULO)
def catalogo(request):
    empresa = _empresa(request)
    qs = (
        ProductoEmpresa.objects.filter(empresa=empresa)
        .select_related('producto', 'producto__categoria')
        .order_by('producto__nombre', 'id')
    )
    categorias = Category.objects.filter(
        pk__in=qs.order_by().values('producto__categoria_id'),
    ).order_by('nombre', 'pk')
    categoria = request.GET.get('categoria', '')
    if categoria.isascii() and categoria.isdecimal() and len(categoria) <= 18:
        qs = qs.filter(producto__categoria_id=categoria)
    else:
        categoria = ''

    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(
            Q(producto__nombre__icontains=q) | Q(producto__codigo__icontains=q) | Q(producto__marca__icontains=q)
        )
    filtro = request.GET.get('filtro') or 'todos'
    if filtro == 'visibles':
        qs = qs.filter(visible_en_tienda=True)
    elif filtro == 'ocultos':
        qs = qs.filter(visible_en_tienda=False)
    elif filtro == 'no_publicados':
        publicados = services.productos_publicados(empresa).order_by().values('pk')
        qs = qs.filter(visible_en_tienda=True).exclude(pk__in=publicados)

    pagina = Paginator(qs, 25).get_page(request.GET.get('page'))
    destacados = set(
        TiendaProductoDestacado.objects.filter(empresa=empresa).values_list('producto_empresa_id', flat=True)
    )
    conteo_fotos = {
        f['producto_id']: f['n'] for f in TiendaProductoImagen.objects
        .filter(empresa=empresa, producto_id__in=[pe.producto_id for pe in pagina])
        .values('producto_id').annotate(n=Count('id'))
    }
    filas = [
        {'pe': pe, 'razones': services.razones_no_publicable(pe) if pe.visible_en_tienda else [],
         'destacado': pe.pk in destacados, 'fotos': conteo_fotos.get(pe.producto_id, 0)}
        for pe in pagina
    ]
    return _render(request, 'tienda/admin/catalogo.html', {
        'titulo': 'Catálogo online', 'filas': filas, 'pagina': pagina, 'q': q, 'filtro': filtro,
        'seccion_tienda': 'catalogo', 'categorias': categorias, 'categoria': categoria,
    })


@login_required
@role_required(*ROLES_AJUSTES)
@requiere_modulo(services.CODIGO_MODULO)
def catalogo_producto(request, pk=None):
    empresa = _empresa(request)
    disponibilidad = None
    if pk is not None:
        disponibilidad = get_object_or_404(
            ProductoEmpresa.objects.select_related('producto', 'producto__categoria'), pk=pk, empresa=empresa,
        )
    producto = disponibilidad.producto if disponibilidad else Product(empresa=empresa)
    compartido = producto.empresa_id != empresa.pk
    imagen_anterior = producto.imagen.name
    form = ProductoTiendaForm(
        request.POST if request.method == 'POST' else None,
        request.FILES if request.method == 'POST' else None,
        instance=producto, empresa=empresa, disponibilidad=disponibilidad,
    )
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                if not compartido:
                    _preparar_imagen(form, 'imagen')
                    producto = form.save(commit=False)
                    if producto.categoria_id is None:
                        producto.categoria, _ = Category.obtener_o_crear(empresa=empresa, nombre='Sin categoría')
                    producto.save()
                if disponibilidad is None:
                    disponibilidad = producto.para_empresa(empresa)
                datos = form.cleaned_data
                disponibilidad.precio_venta = datos['precio_venta']
                disponibilidad.visible_en_tienda = datos['visible_en_tienda']
                disponibilidad.dias_entrega_bajo_pedido = datos['dias_entrega'] if datos['bajo_pedido'] else None
                disponibilidad.save(update_fields=['precio_venta', 'visible_en_tienda', 'dias_entrega_bajo_pedido'])
        except OSError as error:
            if compartido or not request.FILES.get('imagen'):
                raise
            _error_imagen(form, 'imagen', imagen_anterior, error)
        except IntegrityError:
            if not Product.objects.filter(
                empresa=empresa, codigo__iexact=form.cleaned_data['codigo'],
            ).exclude(pk=producto.pk).exists():
                raise
            form.add_error('codigo', 'Ya hay un producto con este código en la empresa.')
        else:
            messages.success(request, 'Producto guardado.')
            return redirect('tienda:catalogo')
    return _render(request, 'tienda/admin/producto_form.html', {
        'titulo': 'Editar producto' if pk is not None else 'Nuevo producto',
        'form': form, 'compartido': compartido, 'disponibilidad': disponibilidad,
        'seccion_tienda': 'catalogo',
    })


@login_required
@role_required(*ROLES_PANEL)
@requiere_modulo(services.CODIGO_MODULO)
@require_POST
def catalogo_visibilidad(request, pk):
    empresa = _empresa(request)
    pe = get_object_or_404(ProductoEmpresa, pk=pk, empresa=empresa)
    pe.visible_en_tienda = not pe.visible_en_tienda
    pe.save(update_fields=['visible_en_tienda'])
    messages.success(
        request,
        f'"{pe.producto.nombre}" ahora está {"visible" if pe.visible_en_tienda else "oculto"} en la tienda online.',
    )
    return redirect(_next_seguro(request, reverse('tienda:catalogo')))


@login_required
@role_required(*ROLES_PANEL)
@requiere_modulo(services.CODIGO_MODULO)
def producto_fotos(request, pk):
    """Galería de un producto: subir varias fotos a la vez, ordenarlas y quitarlas.
    El producto se busca SIEMPRE en la empresa del usuario."""
    empresa = _empresa(request)
    pe = get_object_or_404(ProductoEmpresa.objects.select_related('producto'), pk=pk, empresa=empresa)
    fotos = TiendaProductoImagen.objects.filter(empresa=empresa, producto=pe.producto)
    if request.method == 'POST':
        accion = request.POST.get('accion')
        if accion == 'subir':
            archivos = request.FILES.getlist('fotos')
            libres = services.MAX_FOTOS_EXTRA - fotos.count()
            if not archivos:
                messages.error(request, 'Selecciona al menos una foto.')
            elif len(archivos) > libres:
                messages.error(request, f'Solo puedes agregar {max(libres, 0)} foto(s) más a este producto '
                                        f'(máximo {services.MAX_FOTOS_EXTRA}).')
            else:
                validas, errores = preparar_fotos(archivos)
                ultimo = fotos.order_by('-orden').first()
                orden = (ultimo.orden + 1) if ultimo else 0
                for archivo in validas:
                    TiendaProductoImagen.objects.create(
                        empresa=empresa, producto=pe.producto, imagen=archivo, orden=orden)
                    orden += 1
                if validas:
                    messages.success(request, f'Se agregaron {len(validas)} foto(s).')
                for error in errores:
                    messages.error(request, error)
        elif accion == 'orden':
            for foto in fotos:
                try:
                    nuevo = max(0, min(int(request.POST.get(f'orden_{foto.pk}', foto.orden)), 999))
                except ValueError:
                    continue
                if nuevo != foto.orden:
                    TiendaProductoImagen.objects.filter(pk=foto.pk).update(orden=nuevo)
            messages.success(request, 'Orden de las fotos actualizado.')
        return redirect('tienda:producto_fotos', pk=pe.pk)
    return _render(request, 'tienda/admin/producto_fotos.html', {
        'titulo': f'Fotos de {pe.producto.nombre}', 'pe': pe, 'producto': pe.producto, 'fotos': fotos,
        'libres': max(services.MAX_FOTOS_EXTRA - fotos.count(), 0), 'maximo': services.MAX_FOTOS_EXTRA,
        'seccion_tienda': 'catalogo',
    })


@login_required
@role_required(*ROLES_PANEL)
@requiere_modulo(services.CODIGO_MODULO)
@require_POST
def producto_foto_eliminar(request, pk, foto_pk):
    empresa = _empresa(request)
    pe = get_object_or_404(ProductoEmpresa.objects.select_related('producto'), pk=pk, empresa=empresa)
    foto = get_object_or_404(TiendaProductoImagen, pk=foto_pk, empresa=empresa, producto=pe.producto)
    foto.imagen.delete(save=False)
    foto.delete()
    messages.success(request, 'Foto eliminada.')
    return redirect('tienda:producto_fotos', pk=pe.pk)


# ------------------------------------------------------------------ pedidos

@login_required
@role_required(*ROLES_PANEL)
@requiere_modulo(services.CODIGO_MODULO)
def pedidos(request):
    empresa = _empresa(request)
    qs = PedidoOnline.objects.filter(empresa=empresa).order_by('-fecha_creacion', '-id')
    estado = request.GET.get('estado') or ''
    if estado in PedidoOnline.Estado.values:
        qs = qs.filter(estado=estado)
    q = (request.GET.get('q') or '').strip()
    if q:
        filtro = Q(cliente_nombre__icontains=q) | Q(cliente_telefono__icontains=q)
        if q.upper().startswith('WEB-'):
            q = q[4:]
        if q.isdigit():
            filtro |= Q(numero=int(q))
        qs = qs.filter(filtro)
    pagina = Paginator(qs, 25).get_page(request.GET.get('page'))
    return _render(request, 'tienda/admin/pedidos.html', {
        'titulo': 'Pedidos online', 'pagina': pagina, 'estado': estado, 'q': q,
        'estados': PedidoOnline.Estado.choices, 'seccion_tienda': 'pedidos',
    })


@login_required
@role_required(*ROLES_PANEL)
@requiere_modulo(services.CODIGO_MODULO)
def pedido_detalle(request, pk):
    from cashregister import services as cashregister_services
    from company.models import PaymentMethod

    empresa = _empresa(request)
    pedido = get_object_or_404(
        PedidoOnline.objects.select_related('venta'), pk=pk, empresa=empresa,
    )
    from . import domicilios_services

    domicilio_abierto = pedido.domicilios.filter(abierto=True).exists()
    reparto = (
        pedido.tipo_entrega == PedidoOnline.Entrega.ENVIO
        and domicilios_services.modulo_activo(empresa)
        and (domicilios_services.configuracion_activa(empresa) or pedido.domicilios.exists())
    )
    siguientes = [
        (valor, PedidoOnline.Estado(valor).label)
        for valor in services.TRANSICIONES[pedido.estado]
        if not (valor == PedidoOnline.Estado.ENVIADO and pedido.tipo_entrega != PedidoOnline.Entrega.ENVIO)
        and not (domicilio_abierto and valor in (PedidoOnline.Estado.ENVIADO, PedidoOnline.Estado.ENTREGADO, PedidoOnline.Estado.CANCELADO))
        and (pedido.medio_pago != services.MEDIO_EN_LINEA or pedido.estado_pago == 'aprobado'
             or valor == PedidoOnline.Estado.CANCELADO)
    ]
    puede_facturar = (
        pedido.estado == PedidoOnline.Estado.ENTREGADO and pedido.venta_id is None
        and (request.user.is_superuser or getattr(request, 'rol_en_empresa', None) in ROLES_FACTURAR)
    )
    metodos = []
    caja_abierta = False
    pago_en_linea = pedido.medio_pago == services.MEDIO_EN_LINEA
    if puede_facturar and pago_en_linea and pedido.estado_pago != 'aprobado':
        puede_facturar = False   # nada que cobrar a mano: el pago en línea no está aprobado
    if puede_facturar:
        metodos = [m for m in PaymentMethod.activos_de(empresa) if m.codigo != 'credito']
        caja_abierta = cashregister_services.caja_abierta_de(request.user, empresa) is not None
    from urllib.parse import urlencode

    guias = list(pedido.guias_envio.defer('contenido_archivo'))
    guia_propia = next((guia for guia in guias if guia.interna), None)
    from django.conf import settings

    portal = settings.CONSULTA_URL_PUBLICA or request.build_absolute_uri(reverse('consulta_general'))
    seguimiento_url = portal.rstrip('/') + '/?' + urlencode({
        'tipo': 'guia', 'codigo': guia_propia.numero if guia_propia else pedido.numero_display,
        'empresa': empresa.slug,
    })
    return _render(request, 'tienda/admin/pedido_detalle.html', {
        'titulo': f'Pedido {pedido.numero_display}', 'pedido': pedido,
        'items': pedido.items.all(), 'eventos': pedido.eventos.select_related('usuario'),
        'siguientes': siguientes, 'puede_facturar': puede_facturar, 'reparto': reparto,
        'metodos_pago': metodos, 'caja_abierta': caja_abierta, 'seccion_tienda': 'pedidos',
        'pagos': pedido.pagos.all(), 'pago_en_linea': pago_en_linea,
        'guias_envio': guias, 'guia_propia': guia_propia, 'seguimiento_url': seguimiento_url,
    })


@login_required
@role_required(*ROLES_PANEL)
@requiere_modulo(services.CODIGO_MODULO)
@require_POST
def pedido_estado(request, pk):
    empresa = _empresa(request)
    pedido = get_object_or_404(PedidoOnline, pk=pk, empresa=empresa)
    try:
        services.cambiar_estado(
            pedido.pk, empresa, request.POST.get('estado', ''), request.user,
            (request.POST.get('nota') or '').strip(),
        )
        messages.success(request, f'Pedido {pedido.numero_display} actualizado.')
    except services.TiendaError as exc:
        messages.error(request, str(exc))
    return redirect('tienda:pedido_detalle', pk=pedido.pk)


@login_required
@role_required(*ROLES_FACTURAR)
@requiere_modulo(services.CODIGO_MODULO)
@require_POST
def pedido_facturar(request, pk):
    empresa = _empresa(request)
    pedido = get_object_or_404(PedidoOnline, pk=pk, empresa=empresa)
    try:
        venta = services.facturar_pedido(pedido.pk, empresa, request.user, request.POST.get('metodo_pago'))
        messages.success(request, f'Venta {venta.numero} registrada para el pedido {pedido.numero_display}.')
    except services.TiendaError as exc:
        messages.error(request, str(exc))
    return redirect('tienda:pedido_detalle', pk=pedido.pk)


# ------------------------------------------------------------------ pagos en línea

@login_required
@role_required(*ROLES_AJUSTES)
@requiere_modulo(services.CODIGO_MODULO)
def pagos_config(request):
    """Configuración del cobro en línea con Wompi (solo admin de la empresa)."""
    empresa = _empresa(request)
    config = TiendaConfig.para_empresa(empresa)
    if request.method == 'POST':
        if request.POST.get('accion') == 'probar':
            ok, mensaje = wompi.probar_conexion(config.wompi_llave_publica)
            (messages.success if ok else messages.error)(request, mensaje)
            return redirect('tienda:pagos')
        form = PagosForm(request.POST, instance=config)
        if form.is_valid():
            form.save()
            messages.success(request, 'Configuración de pagos guardada.')
            return redirect('tienda:pagos')
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = PagosForm(instance=config)
    url_eventos = request.build_absolute_uri(reverse('tienda_publica:wompi_eventos', args=[empresa.slug]))
    return _render(request, 'tienda/admin/pagos.html', {
        'titulo': 'Pagos en línea', 'form': form, 'config': config, 'seccion_tienda': 'pagos',
        'url_eventos': url_eventos, 'ambiente': config.wompi_ambiente,
        'tiene_integridad': bool(config.wompi_secreto_integridad), 'tiene_eventos': bool(config.wompi_secreto_eventos),
        'secretos_ilegibles': bool((config.wompi_secreto_integridad or config.wompi_secreto_eventos)
                                   and not config.wompi_secretos_legibles),
        'pagos': PagoOnline.objects.filter(empresa=empresa).select_related('pedido')[:15],
        'eventos': PagoWebhook.objects.filter(empresa=empresa)[:10],
        'es_https': request.is_secure(),
    })


# ------------------------------------------------------------------ configuración

@login_required
@role_required(*ROLES_AJUSTES)
@requiere_modulo(services.CODIGO_MODULO)
def configuracion(request):
    empresa = _empresa(request)
    config = TiendaConfig.para_empresa(empresa)
    if request.method == 'POST':
        form = ConfiguracionForm(request.POST, instance=config)
        if form.is_valid():
            form.save()
            messages.success(request, 'Configuración de la tienda actualizada.')
            return redirect('tienda:configuracion')
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = ConfiguracionForm(instance=config)
    return _render(request, 'tienda/admin/configuracion.html', {
        'titulo': 'Configuración de la tienda', 'form': form, 'config': config,
        'url_publica': _url_publica(request, empresa), 'seccion_tienda': 'configuracion',
    })
