"""
Tienda pública (sin login), montada en `/tienda/<slug>/`.

Seguridad:
* La empresa se resuelve SOLO por el slug de la URL; `request.empresa`
  (la empresa del usuario ERP que pudiera estar logueado) se ignora aquí.
* Solo se leen `ProductoEmpresa` de esa empresa, visibles y con precio.
  Nunca se exponen costos, stock exacto, ni datos de otros clientes: el
  seguimiento del pedido exige el código UUID no adivinable del pedido.
* Precio y existencias se vuelven a leer de la base de datos al comprar
  (`services.crear_pedido`); el carrito de la sesión solo guarda cantidades.
"""

import json
import uuid
from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from tenants.models import Empresa

from . import analitica, domicilios_services, presentacion, services
from .forms import CheckoutForm
from .models import PedidoOnline, TiendaConfig
from .pagos import wompi

SESSION_KEY = 'tienda_carrito'
STOCK_BAJO = services.STOCK_BAJO


# ------------------------------------------------------------------ helpers

def _tienda(slug, exigir_abierta=True):
    """(empresa, config) o 404. Con `exigir_abierta=False` (seguimiento de un
    pedido ya hecho) basta con que el módulo y la empresa sigan activos."""
    empresa = get_object_or_404(Empresa, slug=slug)
    config = TiendaConfig.objects.filter(empresa=empresa).first()
    if config is None:
        raise Http404
    if exigir_abierta:
        if not services.tienda_disponible(empresa, config):
            raise Http404
        # Las reservas de pagos vencidos no deben seguir ocultando stock a quien navega.
        services.liberar_pedidos_vencidos(empresa)
    elif not (empresa.esta_activa and services.modulo_activo(empresa)):
        raise Http404
    return empresa, config


def _leer_carrito(request, empresa):
    bruto = request.session.get(SESSION_KEY, {}).get(str(empresa.pk), {})
    carrito = {}
    for clave, valor in bruto.items():
        try:
            pid, cant = int(clave), int(valor)
        except (TypeError, ValueError):
            continue
        if cant > 0:
            carrito[pid] = min(cant, services.MAX_UNIDADES_POR_LINEA)
    return carrito


def _guardar_carrito(request, empresa, carrito):
    todos = request.session.get(SESSION_KEY, {})
    todos[str(empresa.pk)] = {str(k): v for k, v in carrito.items() if v > 0}
    request.session[SESSION_KEY] = todos
    request.session.modified = True
    analitica.registrar_carrito(request, empresa, _lineas(empresa, carrito)[2] if carrito else 0)


def _lineas(empresa, carrito):
    """Líneas del carrito con datos frescos de la base. Las cantidades se
    limitan a la existencia actual; los productos que ya no se pueden
    comprar se descartan y se informan en `ajustes`."""
    publicables = {
        pe.producto_id: pe
        for pe in services.productos_publicados(empresa).filter(producto_id__in=list(carrito))
    }
    lineas, ajustes, total = [], [], Decimal('0')
    for pid, cantidad in carrito.items():
        pe = publicables.get(pid)
        if pe is None:
            ajustes.append('Un producto de tu carrito ya no está disponible y fue retirado.')
            continue
        unidades = services.limite_unidades(pe)
        if not unidades:
            ajustes.append(f'Ya no queda una unidad completa de "{pe.producto.nombre}".')
            continue
        if cantidad > unidades:
            cantidad = unidades
            ajustes.append(f'Ajustamos la cantidad de "{pe.producto.nombre}" a las unidades disponibles.')
        subtotal = (pe.precio_venta * cantidad).quantize(Decimal('0.01'))
        total += subtotal
        lineas.append({'pe': pe, 'producto': pe.producto, 'cantidad': cantidad, 'subtotal': subtotal, 'limite': unidades})
    return lineas, ajustes, total


def _diseno_para_tema(config, *, portada=False):
    from .views_editor import portada_publicada, publicado

    if config.tema in ('origen', 'haircare'):
        return portada_publicada(config) if portada else {}

    return publicado(config)


def _base(request, empresa, config, *, documento_visual=None, **extra):
    if documento_visual is None:
        documento_visual = _diseno_para_tema(config)
    carrito = _leer_carrito(request, empresa)
    contexto = {
        'empresa': empresa, 'config': config, 'slug': empresa.slug,
        'carrito_unidades': sum(carrito.values()),
    }
    # Presentación del tema de ESTA empresa (el tema nunca viene de la sesión ni de la URL).
    contexto.update(presentacion.contexto_tema(
        config, empresa, tema_codigo=documento_visual.get('tema'),
    ))
    contexto['diseno_visual'] = documento_visual
    contexto.update(extra)
    return contexto


def _disponibilidad(pe):
    return services.disponibilidad(pe)


# ------------------------------------------------------------------ catálogo

@never_cache
def catalogo(request, slug):
    """Portada del tema (sin filtros) o listado con buscador/categorías/paginación.

    La URL no cambia: `/tienda/<slug>/` sigue siendo la entrada de la tienda.
    Los productos salen de `services.productos_publicados`, igual para todos los temas.
    """
    empresa, config = _tienda(slug)
    analitica.registrar_visita(request, empresa)
    from .views_editor import pagina_del_documento, render_diseno

    q = (request.GET.get('q') or '').strip()
    categoria_id = request.GET.get('categoria') or ''
    orden = request.GET.get('orden') or ''
    if orden not in services.ORDENES:
        orden = ''
    es_inicio = not (q or categoria_id or orden or request.GET.get('page') or request.GET.get('ver'))
    documento = _diseno_para_tema(config, portada=es_inicio)
    if documento and es_inicio:
        return render_diseno(request, empresa, config, documento, pagina_del_documento(documento, 'inicio'))
    qs = services.productos_publicados(empresa)
    if q:
        qs = qs.filter(
            Q(producto__nombre__icontains=q) | Q(producto__marca__icontains=q)
            | Q(producto__modelo__icontains=q) | Q(producto__descripcion__icontains=q)
            | Q(producto__codigo__icontains=q) | Q(producto__codigo_barras__icontains=q)
        )
    if categoria_id.isdigit():
        qs = qs.filter(producto__categoria_id=int(categoria_id))
    qs = services.ordenar_productos(qs, orden)
    pagina = Paginator(qs, 12).get_page(request.GET.get('page'))
    presentacion.anotar_productos(pagina, slug)
    base = _base(
        request, empresa, config, documento_visual=documento, pagina=pagina, q=q, orden=orden, ordenes=services.ETIQUETAS_ORDEN,
        categoria_id=int(categoria_id) if categoria_id.isdigit() else None,
    )
    base['categorias'] = base['categorias_menu']
    if es_inicio:
        base.update(
            banners=services.banners_inicio(empresa, config),
            categorias_inicio=services.categorias_inicio(empresa, config),
            productos_destacados=presentacion.anotar_productos(services.destacados(empresa, config), slug),
            productos_novedades=presentacion.anotar_productos(services.novedades(empresa, config), slug),
        )
        if config.tema == 'haircare':
            from .views_editor import contexto_haircare

            base['codigo_haircare'] = contexto_haircare(config, base)
        return render(request, 'tienda/publica/inicio.html', base)
    if categoria_id.isdigit():
        base['categoria_actual'] = next((c for c in base['categorias'] if c.pk == int(categoria_id)), None)
    return render(request, 'tienda/publica/catalogo.html', base)


@never_cache
def producto(request, slug, pk):
    empresa, config = _tienda(slug)
    analitica.registrar_visita(request, empresa)
    pe = get_object_or_404(
        services.productos_publicados(empresa), producto_id=pk,
    )
    familia = pe.producto.producto_base_id or pe.producto_id
    variantes = services.productos_publicados(empresa).filter(
        Q(producto__producto_base_id=familia) | Q(producto_id=familia),
    )[:81]
    pe.disponibilidad = _disponibilidad(pe)
    maximo = services.limite_unidades(pe)
    presentacion.anotar_productos([pe], slug)
    relacionados = presentacion.anotar_productos(services.relacionados(empresa, config, pe), slug)
    return render(request, 'tienda/publica/producto.html', _base(
        request, empresa, config, pe=pe, producto=pe.producto, variantes_publicas=variantes, maximo=maximo, relacionados=relacionados,
        fotos=services.galeria(empresa, pe.producto),
        cantidades=range(1, max(maximo, 1) + 1),
    ))


# ------------------------------------------------------------------ carrito

def carrito(request, slug):
    empresa, config = _tienda(slug)
    analitica.registrar_visita(request, empresa)
    actual = _leer_carrito(request, empresa)
    lineas, ajustes, total = _lineas(empresa, actual)
    nuevo = {l['producto'].pk: l['cantidad'] for l in lineas}
    if nuevo != actual:
        _guardar_carrito(request, empresa, nuevo)
    for aviso in dict.fromkeys(ajustes):
        messages.warning(request, aviso)
    return render(request, 'tienda/publica/carrito.html', _base(
        request, empresa, config, lineas=lineas, total=total,
        carrito_unidades=sum(nuevo.values()),
    ))


@require_POST
def carrito_agregar(request, slug, pk):
    empresa, config = _tienda(slug)
    pe = services.productos_publicados(empresa).filter(producto_id=pk).first()
    if pe is None or not services.limite_unidades(pe):
        messages.error(request, 'Ese producto no está disponible.')
        return redirect('tienda_publica:catalogo', slug=slug)
    try:
        cantidad = max(1, int(request.POST.get('cantidad', 1)))
    except (TypeError, ValueError):
        cantidad = 1
    actual = _leer_carrito(request, empresa)
    nueva = min(actual.get(pe.producto_id, 0) + cantidad, services.limite_unidades(pe))
    actual[pe.producto_id] = nueva
    _guardar_carrito(request, empresa, actual)
    messages.success(request, f'"{pe.producto.nombre}" agregado al carrito.')
    return redirect('tienda_publica:carrito', slug=slug)


@require_POST
def carrito_actualizar(request, slug, pk):
    empresa, config = _tienda(slug)
    actual = _leer_carrito(request, empresa)
    try:
        cantidad = int(request.POST.get('cantidad', 0))
    except (TypeError, ValueError):
        cantidad = 0
    if cantidad <= 0:
        actual.pop(pk, None)
    elif pk in actual:
        actual[pk] = min(cantidad, services.MAX_UNIDADES_POR_LINEA)
    _guardar_carrito(request, empresa, actual)
    return redirect('tienda_publica:carrito', slug=slug)


@require_POST
def carrito_quitar(request, slug, pk):
    empresa, config = _tienda(slug)
    actual = _leer_carrito(request, empresa)
    actual.pop(pk, None)
    _guardar_carrito(request, empresa, actual)
    return redirect('tienda_publica:carrito', slug=slug)


# ------------------------------------------------------------------ checkout

def checkout(request, slug):
    empresa, config = _tienda(slug)
    analitica.registrar_visita(request, empresa)
    actual = _leer_carrito(request, empresa)
    lineas, ajustes, total = _lineas(empresa, actual)
    if not lineas:
        messages.info(request, 'Tu carrito está vacío.')
        return redirect('tienda_publica:catalogo', slug=slug)

    cupon_previo = None
    descuento = 0
    if request.method == 'POST':
        from sales.cupones import aplicar_cupon

        form = CheckoutForm(request.POST, config=config)
        aplicar = request.POST.get('accion') == 'aplicar_cupon'
        if aplicar:
            try:
                cupon_previo, descuento, _, _ = aplicar_cupon(
                    empresa, request.POST.get('cupon_codigo'),
                    [(linea['producto'], linea['subtotal']) for linea in lineas],
                    request.POST.get('cliente_documento', ''),
                )
            except ValueError as exc:
                messages.error(request, str(exc))
        elif form.is_valid():
            datos = form.cleaned_data
            try:
                pedido, creado = services.crear_pedido(
                    empresa, {l['producto'].pk: l['cantidad'] for l in lineas}, datos,
                    clave=datos.get('clave'), enlace_admin=request.build_absolute_uri,
                )
            except services.TiendaError as exc:
                messages.error(request, str(exc))
                return render(request, 'tienda/publica/checkout.html', _base(
                    request, empresa, config, form=form, lineas=lineas, total=total,
                ))
            if creado:
                analitica.vincular_pedido(request, empresa, pedido)
            _guardar_carrito(request, empresa, {})
            if creado and pedido.medio_pago == services.MEDIO_EN_LINEA:
                return _ir_a_pagar(request, empresa, pedido)
            return redirect('tienda_publica:pedido', slug=slug, token=pedido.token)
        elif not aplicar:
            messages.error(request, 'Revisa los datos del formulario.')
    else:
        form = CheckoutForm(config=config, initial={'clave': uuid.uuid4().hex})
    for aviso in dict.fromkeys(ajustes):
        messages.warning(request, aviso)
    return render(request, 'tienda/publica/checkout.html', _base(
        request, empresa, config, form=form, lineas=lineas, total=total - descuento,
        cupon_previo=cupon_previo, descuento_cupon=descuento,
        vista_previa_cupon=request.method == 'POST' and request.POST.get('accion') == 'aplicar_cupon',
    ))


def _url_pedido(request, slug, token):
    return request.build_absolute_uri(reverse('tienda_publica:pedido', args=[slug, token]))


def _ir_a_pagar(request, empresa, pedido):
    """Crea el intento de pago y manda al cliente a la pasarela; si falla vuelve al pedido."""
    try:
        _, url = services.iniciar_pago(pedido.pk, empresa, _url_pedido(request, empresa.slug, pedido.token))
    except services.TiendaError as exc:
        messages.error(request, str(exc))
        return redirect('tienda_publica:pedido', slug=empresa.slug, token=pedido.token)
    return HttpResponseRedirect(url)


def pedido(request, slug, token):
    empresa, config = _tienda(slug, exigir_abierta=False)
    services.liberar_pedidos_vencidos(empresa)
    pedido_obj = get_object_or_404(PedidoOnline, token=token, empresa=empresa)
    transaccion = request.GET.get('id') or ''
    if (
        transaccion and pedido_obj.medio_pago == services.MEDIO_EN_LINEA and pedido_obj.estado_pago != 'aprobado'
        and config.wompi_configurado and wompi.id_transaccion_valido(transaccion)
    ):
        # El cliente vuelve de la pasarela: se confirma con Wompi, no con lo que diga la URL.
        if services.sincronizar_pago(empresa, config, pedido_obj, transaccion) == 'no_disponible':
            messages.info(request, 'Estamos confirmando tu pago con el banco. Actualiza esta página en un momento.')
        pedido_obj.refresh_from_db()
    ahora_ok = not pedido_obj.pago_vence_en or pedido_obj.pago_vence_en >= timezone.now()
    puede_pagar = (
        pedido_obj.medio_pago == services.MEDIO_EN_LINEA and pedido_obj.estado == PedidoOnline.Estado.PENDIENTE
        and pedido_obj.estado_pago in ('pendiente', 'rechazado', 'anulado') and ahora_ok
        and config.pago_en_linea_disponible
    )
    respuesta = render(request, 'tienda/publica/pedido.html', _base(
        request, empresa, config, pedido=pedido_obj, items=pedido_obj.items.all(), puede_pagar=puede_pagar,
        reparto=domicilios_services.seguimiento_publico(pedido_obj),
    ))
    respuesta['Cache-Control'] = 'private, no-store'
    respuesta['Referrer-Policy'] = 'same-origin'
    return respuesta


def pedido_reparto(request, slug, token):
    """Fragmento con el estado del reparto; la página del pedido lo consulta cada 30 s."""
    empresa, config = _tienda(slug, exigir_abierta=False)
    if not domicilios_services.modulo_activo(empresa):
        raise Http404
    pedido_obj = get_object_or_404(PedidoOnline, token=token, empresa=empresa)
    respuesta = render(request, 'tienda/publica/_reparto.html', _base(
        request, empresa, config, pedido=pedido_obj, reparto=domicilios_services.seguimiento_publico(pedido_obj),
    ))
    respuesta['Cache-Control'] = 'no-store'
    respuesta['Referrer-Policy'] = 'same-origin'
    return respuesta


@require_POST
def pedido_pagar(request, slug, token):
    """Reintentar (o iniciar) el pago en línea de un pedido pendiente."""
    empresa, _ = _tienda(slug, exigir_abierta=False)
    pedido_obj = get_object_or_404(PedidoOnline, token=token, empresa=empresa)
    return _ir_a_pagar(request, empresa, pedido_obj)


@csrf_exempt
@require_POST
def wompi_eventos(request, slug):
    """Webhook de Wompi para la tienda de UNA empresa. Se valida con el secreto de
    eventos de esa empresa; sin firma válida no cambia nada. (CSRF no aplica: lo
    envía el servidor de Wompi; la autenticidad la da la firma.)"""
    empresa, config = _tienda(slug, exigir_abierta=False)
    if not config.wompi_configurado:
        raise Http404
    if len(request.body) > 64 * 1024:
        return JsonResponse({'ok': False}, status=413)
    try:
        evento = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False}, status=400)
    if not services.procesar_evento_wompi(empresa, config, evento, request.headers.get('X-Event-Checksum')):
        return JsonResponse({'ok': False}, status=400)
    return JsonResponse({'ok': True})


def seguimiento(request, slug):
    """Formulario para ir a un pedido con su código de seguimiento (UUID).
    No revela si un código existe en otra empresa: solo busca en ESTA tienda."""
    empresa, config = _tienda(slug, exigir_abierta=False)
    codigo = (request.GET.get('codigo') or '').strip()
    if codigo:
        try:
            token = uuid.UUID(codigo)
        except ValueError:
            token = None
        if token and PedidoOnline.objects.filter(token=token, empresa=empresa).exists():
            return redirect('tienda_publica:pedido', slug=slug, token=token)
        messages.error(request, 'No encontramos un pedido con ese código. Revisa que esté completo.')
    return render(request, 'tienda/publica/seguimiento.html', _base(request, empresa, config, codigo=codigo))
