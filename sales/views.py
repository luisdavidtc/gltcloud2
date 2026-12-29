"""
Vistas de la app sales (Ventas).

Incluye:
- Creación de venta con formulario dinámico (ítems vía JS).
- Endpoints JSON para autocompletado de clientes y productos.
- Listado con filtros por fecha y estado.
- Detalle de venta.
- Anulación de venta (devuelve stock).

Auditoría de arquitectura multiempresa: cada vista resuelve la empresa
actual con `sales.tenant_utils.obtener_empresa_actual`, filtra listados
y búsquedas por esa empresa, asigna esa empresa a las ventas que crea,
y busca la venta a ver/imprimir/anular **ya filtrada por empresa**
(`get_object_or_404(Sale, pk=pk, empresa=empresa)`) — mismo patrón que
`inventory`/`clients`/`providers` (Entregas 1-2).
"""

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, FilteredRelation, Prefetch, Q, Sum, Value
from django.db.models.functions import Coalesce, Concat, Lower
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.cache import never_cache

from accounts.decorators import role_required
from cashregister import services as cashregister_services
from cashregister.denominations import DENOMINACIONES
from clients.models import Client, ClienteEmpresa
from company.models import InvoiceSettings, PaymentMethod, PrintSettings
from company.utils import generar_codigo_barras_data_uri, generar_qr_data_uri, obtener_configuracion_empresa
from core.modulos import empresa_tiene_modulo, requiere_modulo
from creditos.models import Credito
from inventory.cantidades import cantidad_decimal, cantidad_json
from inventory.models import Category, CategoriaEmpresa, Product, ProductoEmpresa, TipoIVA
from inventory import services as inventory_services
from inventory.services import MENSAJE_CONTEO_ABIERTO, conteo_abierto
from ingresos_egresos import services as ie_services
from ingresos_egresos.services import CODIGO_SALDO_FAVOR
from security.privilegios import tiene_permiso

from .forms import SaleForm
from .models import Sale, SaleItem, SalePayment
from . import historial as historial_ventas
from .tenant_utils import obtener_empresa_actual

# Roles que pueden gestionar ventas
ROLES_VENTAS = ('admin', 'vendedor')


def _to_decimal(valor, por_defecto='0'):
    """Convierte un valor a Decimal de forma segura."""
    try:
        return Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(por_defecto)


# Máximo de métodos de pago distintos que se pueden combinar en una
# misma venta (modal "Confirmar Venta" en el POS).
MAXIMO_PAGOS_POR_VENTA = 3
# Tolerancia para diferencias de redondeo entre lo que sumó el
# navegador (JS, en pesos enteros) y el total recalculado en el
# servidor con Decimal de 2 cifras; por encima de esto se rechaza.
TOLERANCIA_REDONDEO_PAGOS = Decimal('1.00')


def _registrar_efectivo_recibido(venta, recibido):
    if recibido in (None, ''):
        return
    pago = venta.pagos.filter(metodo_pago__codigo='efectivo').first()
    if pago is None:
        raise ValueError('El efectivo recibido requiere un pago en efectivo.')
    try:
        monto = Decimal(recibido)
        if not monto.is_finite() or not pago.valor <= monto < Decimal('1000000000000') or monto.as_tuple().exponent < -2:
            raise ValueError('Ingresa un efectivo recibido válido y suficiente para el pago.')
    except InvalidOperation as exc:
        raise ValueError('Ingresa un efectivo recibido válido.') from exc
    SalePayment.objects.filter(pk=pago.pk).update(efectivo_recibido=monto)


def _crear_pagos_de_venta(venta, empresa, metodos_pago_ids, valores_pago, *, post=None):
    """Valida y crea las líneas de pago (`SalePayment`) de una venta ya
    guardada y recalculada (`venta.total` definitivo), a partir de los
    arrays paralelos `pago_metodo`/`pago_valor` enviados por el modal
    "Confirmar Venta".

    `metodos_pago_ids` trae los `pk` de `company.PaymentMethod` elegidos
    en el modal (los métodos ahora son configurables por empresa desde
    Configuración → Métodos de pago, ya no una lista fija de códigos).

    Reglas (revalidadas en servidor, aunque el modal ya las aplique en
    el navegador):
    - Al menos 1 línea, máximo `MAXIMO_PAGOS_POR_VENTA`.
    - Cada método debe pertenecer a esta empresa y estar activo (nunca
      se confía en el pk enviado por el navegador sin verificarlo).
    - Un mismo método no puede repetirse dos veces en la misma venta.
    - Cada valor debe ser mayor a cero.
    - La suma de los valores debe coincidir con `venta.total` (con una
      pequeña tolerancia de redondeo, ver `TOLERANCIA_REDONDEO_PAGOS`;
      la diferencia, si la hay, se ajusta en la última línea para que
      la suma quede exacta).

    Lanza ValueError con un mensaje claro si algo no cuadra. Devuelve
    la lista de `SalePayment` creados.
    """
    if not metodos_pago_ids:
        raise ValueError('Debes seleccionar al menos un método de pago.')
    if len(metodos_pago_ids) > MAXIMO_PAGOS_POR_VENTA:
        raise ValueError(f'No se pueden combinar más de {MAXIMO_PAGOS_POR_VENTA} métodos de pago.')
    if len(set(metodos_pago_ids)) != len(metodos_pago_ids):
        raise ValueError('No puedes usar el mismo método de pago dos veces en la misma venta.')

    metodos_por_id = {
        str(m.pk): m for m in PaymentMethod.objects.filter(
            pk__in=metodos_pago_ids, company__empresa=empresa, activo=True,
        )
    }

    lineas = []
    for idx, metodo_id in enumerate(metodos_pago_ids):
        metodo = metodos_por_id.get(str(metodo_id))
        if metodo is None:
            raise ValueError('Método de pago inválido o inactivo.')
        valor = _to_decimal(valores_pago[idx]) if idx < len(valores_pago) else Decimal('0')
        if valor <= 0:
            raise ValueError('Cada método de pago debe tener un valor mayor a cero.')
        lineas.append((metodo, valor))

    suma = sum((valor for _, valor in lineas), Decimal('0'))
    diferencia = venta.total - suma
    if abs(diferencia) > TOLERANCIA_REDONDEO_PAGOS:
        raise ValueError(
            f'La suma de los métodos de pago (${suma}) no coincide con el total de la venta (${venta.total}).'
        )
    if diferencia != 0:
        # Ajuste de redondeo: se absorbe en la última línea para que la
        # suma quede exactamente igual a venta.total.
        ultimo_metodo, ultimo_valor = lineas[-1]
        lineas[-1] = (ultimo_metodo, ultimo_valor + diferencia)

    from .convenios import datos_convenio

    return [
        SalePayment.objects.create(
            venta=venta, metodo_pago=metodo, valor=valor,
            **datos_convenio(metodo, empresa, post or {}, mixto=len(lineas) > 1),
        )
        for metodo, valor in lineas
    ]


# ===================== Endpoints JSON (autocomplete) =====================

@login_required
@never_cache
def client_search(request):
    """Búsqueda de clientes para autocompletado (JSON).

    Incluye clientes propios y los del catálogo maestro compartidos
    (ClienteEmpresa activo) — p. ej. clientes de la matriz habilitados
    en esta sucursal.
    """
    empresa = obtener_empresa_actual(request)
    q = request.GET.get('q', '').strip()
    clientes = Client.objects.filter(
        pk__in=ClienteEmpresa.objects.filter(empresa=empresa, activo=True).values('cliente_id'),
    )
    if 'saldo_cliente' in request.GET:
        if not empresa_tiene_modulo(empresa, 'ventas') or not tiene_permiso(request, 'ventas.crear'):
            return JsonResponse({'error': 'No tienes acceso al saldo del POS.'}, status=403)
        cliente_id = request.GET['saldo_cliente']
        if not cliente_id.isascii() or not cliente_id.isdecimal() or len(cliente_id) > 18:
            return JsonResponse({'error': 'Cliente inválido.'}, status=400)
        cliente = clientes.filter(pk=int(cliente_id)).first()
        if cliente is None:
            return JsonResponse({'error': 'Cliente no disponible en esta empresa.'}, status=404)
        deuda = Credito.objects.filter(
            empresa=empresa, cliente=cliente, estado=Credito.Estado.ACTIVO, saldo_pendiente__gt=0,
        ).aggregate(total=Sum('saldo_pendiente'))['total']
        return JsonResponse({
            'saldo_favor': str(ie_services.saldo_favor(empresa, cliente)),
            'credito_pendiente': format(deuda or Decimal('0'), '.2f'),
        })
    if q:
        clientes = clientes.filter(
            Q(nombre__icontains=q)
            | Q(apellido__icontains=q)
            | Q(documento__icontains=q)
            | Q(telefono__icontains=q)
            | Q(celular__icontains=q)
        )
    clientes = clientes[:15]
    data = [
        {
            'id': c.id,
            'nombre': c.nombre_completo,
            'documento': c.documento,
            'telefono': c.telefono,
            # Cupo real de ESTA empresa (no el heredado del maestro).
            'cupo_disponible': str(c.cupo_disponible_en(empresa)),
            'limite_credito': str(c.para_empresa(empresa).limite_credito),
            # Saldo a favor disponible (ingresos previos no aplicados).
            'saldo_favor': str(ie_services.saldo_favor(empresa, c)),
        }
        for c in clientes
    ]
    return JsonResponse({'resultados': data})


@login_required
def product_search(request):
    """Búsqueda de productos para autocompletado (JSON), solo de la
    empresa actual.

    Compatible hacia atrás: si se llama solo con `?q=`, se comporta
    igual que antes (hasta 15 resultados, mismos campos). Los
    parámetros `categoria`, `page` y `por_pagina` son opcionales y
    nuevos (grilla de productos del rediseño de Remisiones): al
    incluirlos, además de los campos de siempre, la respuesta trae
    `imagen`, `categoria_id`, `categoria_nombre` y datos de paginación.
    """
    empresa = obtener_empresa_actual(request)
    q = request.GET.get('q', '').strip()
    categoria_id = request.GET.get('categoria', '').strip()
    usa_paginacion = 'page' in request.GET or 'por_pagina' in request.GET

    # Productos habilitados en esta empresa (propios o del catálogo maestro
    # compartido vía ProductoEmpresa, p. ej. tras un traslado).
    disponibles = ProductoEmpresa.objects.filter(empresa=empresa, activo=True)
    platos_menu = {}
    if getattr(empresa, 'programa', '') == 'gastronomia' and empresa_tiene_modulo(empresa, 'gastronomia'):
        from gastronomia.models import PlatoMenu
        platos_menu = {
            fila.producto_empresa_id: fila
            for fila in PlatoMenu.objects.filter(
                producto_empresa__empresa=empresa, producto_empresa__activo=True, visible=True,
            ).select_related('producto_empresa__producto')
        }
        disponibles = disponibles.filter(pk__in=platos_menu.keys())
    if request.GET.get('solo_disponibles') == '1':
        disponibles = disponibles.filter(Q(stock__gt=0) | Q(producto__inventariable=False))
    productos = Product.objects.filter(
        pk__in=disponibles.values('producto_id'),
    ).select_related('categoria')
    if request.GET.get('exacto') == '1':
        productos = productos.filter(Q(codigo__iexact=q) | Q(codigo_barras__iexact=q)) if q else productos.none()
    elif q:
        productos = productos.filter(
            Q(nombre__icontains=q)
            | Q(codigo__icontains=q)
            | Q(codigo_barras__icontains=q)
            | Q(marca__icontains=q)
            | Q(modelo__icontains=q)
        )
    if categoria_id:
        productos = productos.filter(categoria_id=categoria_id)
    orden = request.GET.get('orden') if usa_paginacion else None
    if orden == 'modificacion':
        productos = productos.order_by(Coalesce('fecha_modificacion', 'fecha_creacion').desc(), 'pk')
    elif orden == 'stock':
        productos = productos.annotate(
            disponibilidad_pos=FilteredRelation('disponibilidad', condition=Q(disponibilidad__empresa=empresa)),
        ).order_by(F('disponibilidad_pos__stock').desc(), Lower('nombre'), 'pk')
    elif orden == 'nombre':
        productos = productos.order_by(Lower('nombre'), 'pk')
    else:
        productos = productos.order_by('nombre', 'pk')

    total = productos.count()
    if usa_paginacion:
        try:
            por_pagina = max(1, min(int(request.GET.get('por_pagina', 8)), 60))
        except ValueError:
            por_pagina = 8
        try:
            page = max(1, int(request.GET.get('page', 1)))
        except ValueError:
            page = 1
        inicio = (page - 1) * por_pagina
        productos = productos[inicio:inicio + por_pagina]
    else:
        page = 1
        por_pagina = 15
        productos = productos[:15]

    data = []
    mayorista = empresa_tiene_modulo(empresa, 'mayorista')
    for p in productos:
        pe = p.disponibilidad_en(empresa)
        data.append({
            'id': p.id,
            'nombre': p.nombre,
            'codigo': p.codigo,
            'codigo_barras': p.codigo_barras,
            'precio_venta': str(pe.precio_venta),
            'precios_configurados': {
                nombre: str(valor) for nombre, valor in (
                    ('detal', pe.precio_detal), ('mayorista', pe.precio_mayorista),
                    ('personalizado', pe.precio_personalizado),
                ) if valor is not None and (nombre != 'mayorista' or mayorista)
            },
            'precio_compra': str(pe.precio_compra),
            'stock': cantidad_json(pe.stock),
            'inventariable': p.inventariable,
            'unidad_medida': p.unidad_medida,
            'imagen': (
                platos_menu[pe.pk].imagen.url if pe.pk in platos_menu and platos_menu[pe.pk].imagen
                else (p.imagen.url if p.imagen else None)
            ),
            'gastronomia': pe.pk in platos_menu,
            'descripcion_carta': platos_menu[pe.pk].descripcion if pe.pk in platos_menu else '',
            'opciones_carta': platos_menu[pe.pk].opciones if pe.pk in platos_menu else '',
            'categoria_id': p.categoria_id,
            'categoria_nombre': p.categoria.nombre if p.categoria_id else None,
            # IVA incluido en el precio: el precio_venta ya es el precio
            # final. Se envía el % de IVA "congelable" del producto (0 si
            # es Excluido/Exento) para que el POS pueda desglosar la base
            # gravable en el resumen sin sumarlo de nuevo al total.
            'iva_porcentaje': (
                str(p.impuesto_venta_porcentaje) if p.tipo_iva_venta == TipoIVA.GRAVADO else '0'
            ),
        })
    respuesta = {'resultados': data}
    if usa_paginacion:
        respuesta['paginacion'] = {
            'total': total,
            'page': page,
            'por_pagina': por_pagina,
            'paginas': max(1, -(-total // por_pagina)),
        }
    return JsonResponse(respuesta)


# ===================== CRUD Ventas =====================

def _buscar_venta(ventas, consulta, prefijo):
    ventas = ventas.annotate(
        nombre_cliente=Concat('cliente__nombre', Value(' '), 'cliente__apellido'),
        nombre_responsable=Concat('vendedor__first_name', Value(' '), 'vendedor__last_name'),
    )
    criterio = (
        Q(nombre_cliente__icontains=consulta)
        | Q(responsable__nombre__icontains=consulta)
        | Q(nombre_responsable__icontains=consulta)
        | Q(vendedor__username__icontains=consulta)
        | Q(pagos__metodo_pago__nombre__icontains=consulta)
        | Q(pagos__metodo_pago__codigo__icontains=consulta)
    )
    for codigo, etiqueta in Sale.MetodoPago.choices:
        if consulta.casefold() in etiqueta.casefold() or consulta.casefold() == codigo.casefold():
            criterio |= Q(metodo_pago=codigo)

    numero = consulta
    if prefijo and numero.casefold().startswith(prefijo.casefold()):
        numero = numero[len(prefijo):].lstrip(' -')
    if re.fullmatch(r'[0-9]{1,10}', numero) and int(numero) <= 2147483647:
        criterio |= Q(invoice_number=int(numero))
    interno = re.fullmatch(r'V-([0-9]{1,10})', consulta, re.IGNORECASE)
    if interno:
        criterio |= Q(pk=int(interno[1]))

    valor = consulta.removeprefix('$').strip()
    if re.fullmatch(r'(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)(?:,[0-9]{1,2})?', valor):
        valor = valor.replace('.', '').replace(',', '.')
    if re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,2})?', valor):
        criterio |= Q(total=Decimal(valor))
    return ventas.filter(criterio).distinct()


@login_required
@role_required(*ROLES_VENTAS)
@requiere_modulo('ventas')
def sale_list(request):
    """Histórico de ventas de la empresa activa."""
    empresa = obtener_empresa_actual(request)
    estado = request.GET.get('estado', '').strip()
    fecha_desde = request.GET.get('desde', '').strip()
    fecha_hasta = request.GET.get('hasta', '').strip()

    consulta = request.GET.get('q', '').strip()[:120]
    prefijo = InvoiceSettings.objects.filter(company__empresa=empresa).values_list(
        'prefijo_facturacion', flat=True,
    ).first() or ''
    ventas = Sale.objects.filter(empresa=empresa).exclude(estado=Sale.Estado.APERTURA).select_related('cliente', 'vendedor', 'responsable').prefetch_related(
        Prefetch('pagos', queryset=SalePayment.objects.select_related('metodo_pago').order_by('pk')),
    ).order_by('-fecha', '-pk')
    if consulta:
        ventas = _buscar_venta(ventas, consulta, prefijo)
    if estado:
        ventas = ventas.filter(estado=estado)
    if fecha_desde:
        ventas = ventas.filter(fecha__date__gte=fecha_desde)
    if fecha_hasta:
        ventas = ventas.filter(fecha__date__lte=fecha_hasta)

    contexto = {
        'ventas': Paginator(ventas, 25).get_page(request.GET.get('page')),
        'estado': estado,
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'estados': Sale.Estado.choices,
        'consulta': consulta,
        'prefijo_factura': prefijo,
        'seccion_activa': 'ventas',
    }
    return render(request, 'sales/sale_list.html', contexto)


def _render_pos(request, template_name, contexto):
    """Renderiza el formulario POS para la empresa activa."""
    empresa = obtener_empresa_actual(request)
    if empresa is None:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("No hay una empresa activa.")
    contexto = dict(contexto)
    # En cobros de salón la caja puede pertenecer a otro cajero y estar
    # asignada al operador actual. El contexto global solo conoce la sesión
    # propia del usuario, así que el POS debe usar la sesión ya autorizada
    # por sale_create para mostrarla y enviar su identificador al confirmar.
    if contexto.get('sesion_caja') is not None:
        contexto['sesion_caja_activa'] = contexto['sesion_caja']
    contexto['titulo'] = 'POS'
    from uuid import uuid4

    if empresa_tiene_modulo(empresa, 'gastronomia'):
        contexto['token_receta_pos'] = request.POST.get('token_receta_pos', '')[:32] or uuid4().hex
    return render(request, template_name, contexto)


@login_required
@role_required(*ROLES_VENTAS)
def validar_cupon_pos(request):
    from django.http import HttpResponseNotAllowed

    from .cupones import aplicar_cupon

    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    empresa = obtener_empresa_actual(request)
    try:
        ids = request.POST.getlist('producto_id')
        productos = {
            str(pe.producto_id): pe.producto for pe in ProductoEmpresa.objects.filter(
                empresa=empresa, producto_id__in=[pk for pk in ids if pk.isascii() and pk.isdecimal() and len(pk) < 19],
                activo=True,
            ).select_related('producto')
        }
        lineas = []
        for pk, cantidad, precio, descuento in zip(
            ids, request.POST.getlist('cantidad'), request.POST.getlist('precio_unitario'),
            request.POST.getlist('descuento_item'),
        ):
            producto = productos.get(pk)
            if producto is None:
                continue
            item = SaleItem(producto=producto, cantidad=cantidad_decimal(cantidad, producto.unidad_medida),
                            precio_unitario=_to_decimal(precio), descuento=_to_decimal(descuento))
            if not all(v.is_finite() for v in (item.cantidad, item.precio_unitario, item.descuento)):
                raise ValueError('Revisa los importes de los productos.')
            if item.cantidad > 0 and item.calcular_subtotal() > 0:
                lineas.append((producto, item.subtotal))
        cliente_pk = request.POST.get('cliente', '')
        cliente = ClienteEmpresa.objects.filter(
            empresa=empresa, cliente_id=cliente_pk, activo=True,
        ).select_related('cliente').first() if cliente_pk.isascii() and cliente_pk.isdecimal() and len(cliente_pk) < 19 else None
        cupon, descuento, productos, _ = aplicar_cupon(
            empresa, request.POST.get('cupon_codigo'), lineas, cliente.cliente.documento if cliente else '',
        )
        if cupon is None:
            raise ValueError('Ingresa el código del cupón.')
    except (ValueError, InvalidOperation) as exc:
        return JsonResponse({'error': str(exc) or 'Revisa los importes.'}, status=400)
    return JsonResponse({'codigo': cupon.codigo, 'descuento': str(descuento), 'productos': productos})


@login_required
@role_required(*ROLES_VENTAS, 'cajero', 'mesero')
def sale_create(request):
    """Crear una nueva venta con ítems dinámicos (queda asignada a la
    empresa actual; los productos agregados también deben pertenecer a
    esa empresa).

    Exige una caja abierta del usuario en la empresa actual: sin eso no
    se muestra el formulario (ni se permite guardar aunque alguien
    fuerce el POST), y la venta queda asociada a esa sesión
    (`Sale.sesion_caja`)."""
    # Los documentos no se envían al flujo de cobro, ni afectan caja o stock.
    if request.method == 'POST' and request.POST.get('tipo_documento'):
        if request.POST.get('cuenta_salon_id'):
            raise PermissionDenied('El cobro de una cuenta solo puede completar una venta del POS.')
        from .pos_documentos import guardar_documento_pos
        return guardar_documento_pos(request)
    empresa = obtener_empresa_actual(request)

    # En modo cuenta, meseros con permiso individual y cajeros pueden entrar
    # al POS únicamente desde una cuenta reservada. No se amplía su acceso al
    # POS libre ni a las demás acciones de ventas.
    cuenta_id = request.GET.get('cuenta_salon') if request.method == 'GET' else request.POST.get('cuenta_salon_id')
    cuenta_token = request.GET.get('token', '') if request.method == 'GET' else request.POST.get('cuenta_salon_token', '')
    cuenta_checkout = None
    lineas_cuenta = []
    if cuenta_id:
        if not str(cuenta_id).isascii() or not str(cuenta_id).isdecimal() or len(str(cuenta_id)) > 18:
            raise PermissionDenied
        from gastronomia.cobro_salon import puede_cobrar_cuenta
        from gastronomia.models import LineaSalon, PedidoSalon
        if not puede_cobrar_cuenta(request, empresa):
            raise PermissionDenied
        cuenta_checkout = get_object_or_404(
            PedidoSalon.objects.select_related('mesa__zona', 'mesero'), pk=cuenta_id, empresa=empresa,
        )
        if cuenta_checkout.estado == PedidoSalon.Estado.CERRADO:
            venta_id = cuenta_checkout.lineas.filter(venta__isnull=False).values_list('venta_id', flat=True).first()
            if venta_id:
                return redirect('gastronomia:comprobante_cobro', pk=cuenta_checkout.pk)
            raise PermissionDenied('La cuenta ya se cerró.')
        if (cuenta_checkout.cobro_usuario_id != request.user.pk or not cuenta_checkout.cobro_hasta
                or cuenta_checkout.cobro_hasta <= timezone.now() or not cuenta_token
                or cuenta_token != cuenta_checkout.cobro_token):
            raise PermissionDenied('La reserva de cobro venció. Vuelve a la cuenta para abrir el POS de nuevo.')
        lineas_cuenta = list(cuenta_checkout.lineas.filter(
            anulada__isnull=True, venta__isnull=True,
        ).select_related('plato__producto_empresa__producto').order_by('pk'))
        if not lineas_cuenta:
            raise PermissionDenied('La cuenta no tiene platos pendientes de cobro.')
    else:
        rol_actual = getattr(request, 'rol_en_empresa', None) or request.user.role
        if rol_actual in ('cajero', 'mesero') or not tiene_permiso(request, 'ventas.crear'):
            raise PermissionDenied('Este acceso solo permite cobrar desde una cuenta de salón.')

    from gastronomia.consumo_venta import ConfirmarFaltantes, consumir_receta
    from gastronomia.models import DescuentoPorReceta, SolicitudVentaReceta

    consumo_gastronomico = request.method == 'POST' and empresa_tiene_modulo(empresa, 'gastronomia')
    confirmar_faltantes = False
    token_receta = request.POST.get('token_receta_pos', '')[:32] if consumo_gastronomico else ''
    avisos_receta = []
    if conteo_abierto(empresa) is not None:
        messages.error(request, MENSAJE_CONTEO_ABIERTO)
        return redirect('sales:sale_list')
    sesion_caja = (
        cashregister_services.caja_abierta_para_operador(request.user, empresa)
        if cuenta_checkout else cashregister_services.caja_abierta_de(request.user, empresa)
    )
    if sesion_caja is None:
        if cuenta_checkout:
            cuenta_checkout.cobro_usuario = None
            cuenta_checkout.cobro_hasta = None
            cuenta_checkout.save(update_fields=('cobro_usuario', 'cobro_hasta'))
            messages.error(request, 'Abre una caja para cobrar esta cuenta.')
            return redirect('gastronomia:cuenta_salon', pk=cuenta_checkout.pk)
        return _render_pos(request, 'sales/sale_form.html', {
            'sin_caja_abierta': True,
            'titulo': 'Nueva venta',
            'seccion_activa': 'ventas',
        })

    if request.method == 'POST':
        form = SaleForm(request.POST, empresa=empresa)
        # Recolectar ítems enviados en arrays paralelos
        producto_ids = request.POST.getlist('producto_id')
        cantidades = request.POST.getlist('cantidad')
        precios = request.POST.getlist('precio_unitario')
        tipos_precio = request.POST.getlist('tipo_precio')
        if 'mayorista' in tipos_precio and not empresa_tiene_modulo(empresa, 'mayorista'):
            raise PermissionDenied('Tarifa mayorista no habilitada para esta empresa.')
        descuentos = request.POST.getlist('descuento_item')

        if cuenta_checkout:
            if len(producto_ids) != len(lineas_cuenta):
                form.add_error(None, 'El detalle de la cuenta cambió. Vuelve a la cuenta y abre el POS de nuevo.')
            else:
                for idx, linea in enumerate(lineas_cuenta):
                    try:
                        cantidad_post = Decimal(cantidades[idx])
                        precio_post = Decimal(precios[idx])
                        descuento_post = Decimal(descuentos[idx] or '0')
                    except (IndexError, InvalidOperation, TypeError):
                        form.add_error(None, 'No se pudo validar el detalle de la cuenta.')
                        break
                    if (producto_ids[idx] != str(linea.plato.producto_empresa.producto_id)
                            or cantidad_post != Decimal(linea.cantidad)
                            or precio_post != linea.precio or descuento_post != 0):
                        form.add_error(None, 'El detalle o el precio de la cuenta fue alterado. Vuelve a la cuenta para corregirlo.')
                        break
            if not form.errors:
                form.cleaned_data['descuento_porcentaje'] = Decimal('0')
                observaciones = 'Cuenta de salón #{} · Mesa {} · Mesero: {}{}'.format(
                    cuenta_checkout.pk, cuenta_checkout.mesa.nombre if cuenta_checkout.mesa else 'Sin mesa',
                    cuenta_checkout.mesero.get_full_name() or cuenta_checkout.mesero.username,
                    '\n' + '\n'.join(f'{linea.nombre}: {linea.indicaciones}' for linea in lineas_cuenta if linea.indicaciones)
                    if any(linea.indicaciones for linea in lineas_cuenta) else '',
                )
                if 'observaciones' in request.POST:
                    post_cuenta = request.POST.copy()
                    post_cuenta['observaciones'] = observaciones
                    post_cuenta['descuento_porcentaje'] = '0'
                    post_cuenta['cupon_codigo'] = ''
                    post_cuenta['venta_credito'] = '0'
                    request.POST = post_cuenta
                    form = SaleForm(request.POST, empresa=empresa)
                    form.is_valid()

        if not producto_ids:
            messages.error(request, 'Debes agregar al menos un producto a la venta.')
            return _render_pos(request, 'sales/sale_form.html', {
                'form': form, 'titulo': 'Nueva venta', 'seccion_activa': 'ventas',
                'sesion_caja': sesion_caja,
                'categorias': Category.objects.filter(
                    pk__in=CategoriaEmpresa.objects.filter(empresa=empresa, activo=True).values('categoria_id'),
                ).order_by('nombre'),
                'metodos_pago': sesion_caja.filtrar_metodos(PaymentMethod.activos_de(empresa, incluir_convenios=True)),
            })

        if form.is_valid():
            try:
                with transaction.atomic():
                    # Se vuelve a verificar aquí (no solo arriba) por si la
                    # caja se cerró desde otra pestaña/dispositivo entre el
                    # GET que mostró el formulario y este POST.
                    sesion_caja = (
                        cashregister_services.caja_abierta_para_operador(request.user, empresa)
                        if cuenta_checkout else cashregister_services.caja_abierta_de(request.user, empresa)
                    )
                    if sesion_caja is None:
                        raise ValueError('Debe abrir una caja antes de realizar ventas.')
                    sesion_mostrada = request.POST.get('sesion_caja_pos')
                    if sesion_mostrada is not None and sesion_mostrada != str(sesion_caja.pk):
                        messages.error(request, 'La caja del POS cambió. Revisa la caja activa antes de registrar la venta.')
                        return redirect('sales:sale_create')

                    pedido_checkout_locked = None
                    if cuenta_checkout:
                        from gastronomia.models import PedidoSalon
                        pedido_checkout_locked = PedidoSalon.objects.select_for_update().select_related('mesa').get(
                            pk=cuenta_checkout.pk, empresa=empresa,
                        )
                        if (pedido_checkout_locked.cobro_usuario_id != request.user.pk
                                or not cuenta_token or cuenta_token != pedido_checkout_locked.cobro_token
                                or not pedido_checkout_locked.cobro_hasta
                                or pedido_checkout_locked.cobro_hasta <= timezone.now()
                                or pedido_checkout_locked.estado not in ('abierto', 'cuenta')):
                            raise ValueError('La reserva de cobro venció o la cuenta ya fue procesada. Vuelve al salón.')
                        lineas_actuales = list(pedido_checkout_locked.lineas.filter(
                            anulada__isnull=True, venta__isnull=True,
                        ).order_by('pk').values_list('pk', flat=True))
                        if lineas_actuales != [linea.pk for linea in lineas_cuenta]:
                            raise ValueError('La cuenta cambió mientras se cobraba. Vuelve a revisarla.')

                    from .cupones import aplicar_cupon

                    if consumo_gastronomico:
                        type(empresa).objects.select_for_update().get(pk=empresa.pk)
                    if token_receta:
                        previa = SolicitudVentaReceta.objects.filter(
                            empresa=empresa, usuario=request.user, token=token_receta,
                        ).first()
                        if previa:
                            return redirect('sales:sale_detail', pk=previa.venta_id)

                    venta = form.save(commit=False)
                    venta.empresa = empresa
                    venta.vendedor = request.user
                    venta.sesion_caja = sesion_caja
                    venta.estado = Sale.Estado.COMPLETADA
                    venta._cobro_cuenta = bool(cuenta_checkout)
                    venta.save()
                    if token_receta:
                        SolicitudVentaReceta.objects.create(
                            empresa=empresa, usuario=request.user, token=token_receta, venta=venta,
                        )
                    # Asigna el consecutivo de facturación al confirmar la venta.
                    # select_for_update() dentro del método bloquea la fila de
                    # InvoiceSettings para que dos ventas concurrentes nunca
                    # reciban el mismo número.
                    venta.asignar_numero_factura()

                    for idx, prod_id in enumerate(producto_ids):
                        if not prod_id:
                            continue
                        # Producto habilitado en esta empresa (propio o del
                        # catálogo maestro compartido vía ProductoEmpresa).
                        pe = ProductoEmpresa.objects.select_for_update().select_related('producto').filter(
                            producto_id=prod_id, empresa=empresa, activo=True,
                        ).first()
                        if pe is None:
                            raise ValueError(
                                'Uno de los productos no está disponible en esta sucursal '
                                '(o fue archivado). Recarga la página e inténtalo de nuevo.'
                            )
                        producto = pe.producto
                        cantidad = cantidad_decimal(
                            cantidades[idx] if idx < len(cantidades) else 0, producto.unidad_medida,
                        )
                        if cantidad <= 0:
                            if request.POST.get('origen') == 'pos':
                                raise ValueError(f'Indica una cantidad mayor que cero para "{producto.nombre}".')
                            continue

                        # Validar stock disponible (stock real por empresa).
                        producto_empresa = pe
                        por_receta = consumo_gastronomico and DescuentoPorReceta.objects.filter(
                            producto_empresa=producto_empresa,
                        ).exists()
                        if not por_receta and producto.inventariable and cantidad > producto_empresa.stock:
                            raise ValueError(
                                f'Stock insuficiente para "{producto.nombre}". '
                                f'Disponible: {producto_empresa.stock}, solicitado: {cantidad}.'
                            )

                        precio = _to_decimal(precios[idx]) if idx < len(precios) else producto_empresa.precio_venta
                        if tipos_precio:
                            if idx >= len(tipos_precio):
                                raise ValueError('Falta el tipo de precio de un producto.')
                            modo = tipos_precio[idx]
                            if modo == 'personalizado':
                                if idx >= len(precios):
                                    raise ValueError('Ingresa el precio personalizado.')
                                try:
                                    precio = Decimal(precios[idx])
                                except InvalidOperation as exc:
                                    raise ValueError('Ingresa un precio personalizado válido.') from exc
                                if (not precio.is_finite() or not 0 <= precio < Decimal('10000000000')
                                        or precio.as_tuple().exponent < -2):
                                    raise ValueError('Ingresa un precio personalizado válido.')
                            else:
                                catalogo = {
                                    'venta': pe.precio_venta, 'detal': pe.precio_detal,
                                    'mayorista': pe.precio_mayorista,
                                }
                                precio = catalogo.get(modo)
                                if precio is None:
                                    raise ValueError('El precio seleccionado no está disponible.')
                        desc = _to_decimal(descuentos[idx]) if idx < len(descuentos) else Decimal('0')

                        # IVA incluido en el precio: el % de IVA de la línea se
                        # toma del producto (0 si es Excluido/Exento) y queda
                        # "congelado" en el ítem, para que la venta no cambie
                        # si luego se edita la clasificación tributaria del
                        # producto. `precio` ya es el precio final (con IVA
                        # incluido); no se suma nada aparte.
                        iva_pct_item = (
                            producto.impuesto_venta_porcentaje
                            if producto.tipo_iva_venta == TipoIVA.GRAVADO
                            else Decimal('0')
                        )

                        item = SaleItem(
                            venta=venta,
                            producto=producto,
                            cantidad=cantidad,
                            precio_unitario=precio,
                            precio_compra=producto_empresa.precio_compra,
                            descuento=desc,
                            iva_porcentaje=iva_pct_item,
                            movio_inventario=producto.inventariable and not por_receta,
                        )
                        item.save()

                        # Descontar stock (real, por empresa)
                        if por_receta:
                            avisos_receta.extend(consumir_receta(
                                item, producto_empresa, request.user,
                                confirmado=request.POST.get('confirmar_stock_receta') == 'on',
                            ))
                        elif producto.inventariable:
                            producto_empresa.stock -= cantidad
                            producto_empresa.save(update_fields=['stock'])
                            inventory_services.registrar_movimiento_pe(
                                producto_empresa, -cantidad, 'venta', usuario=request.user,
                                costo=producto_empresa.costo_promedio, documento=venta.numero,
                                detalle='Venta', clave=f'venta:{item.pk}',
                            )

                    # Recalcular totales en el servidor (fuente de verdad)
                    items = list(venta.items.select_related('producto'))
                    cupon, descuento, productos, documento = aplicar_cupon(
                        empresa, request.POST.get('cupon_codigo'),
                        [(item.producto, item.subtotal) for item in items],
                        venta.cliente.documento, redimir=True,
                    )
                    if cupon is not None:
                        venta.cupon_codigo = cupon.codigo
                        venta.cupon_documento = documento
                        venta.cupon_productos = productos
                        venta.descuento_porcentaje = 0
                        venta.descuento_valor = descuento
                    venta.recalcular()
                    if cupon is not None:
                        venta.save(update_fields=['cupon_codigo', 'cupon_documento', 'cupon_productos', 'descuento_porcentaje'])
                    base_cupon = sum(item.subtotal for item in items if item.producto_id in productos)
                    factor = (1 - descuento / base_cupon if base_cupon else
                              venta.total / venta.subtotal if venta.subtotal > 0 else Decimal('0'))
                    bajo_costo = []
                    for item in items:
                        costo = item.precio_compra * item.cantidad
                        factor_item = 1 if cupon is not None and item.producto_id not in productos else factor
                        neto = (item.subtotal * factor_item).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                        if costo > 0 and neto < costo:
                            bajo_costo.append(item.producto.nombre)
                    if bajo_costo:
                        nombres = ', '.join(dict.fromkeys(bajo_costo))
                        raise ValueError(f'Venta bloqueada por precio inferior al costo: {nombres}. Ajusta el precio o los descuentos.')
                    if cupon is not None and venta.total <= 0:
                        raise ValueError('Agrega productos con valor antes de redimir el cupón.')

                    if pedido_checkout_locked:
                        pedido_checkout_locked.lineas.filter(
                            anulada__isnull=True, venta__isnull=True,
                        ).update(venta=venta)

                    # Venta a crédito (interruptor del modal "Confirmar Venta"):
                    # los métodos de pago pasan a ser el ABONO INICIAL
                    # (opcional) y el saldo queda como cuenta por cobrar
                    # (`creditos.Credito`, visible de inmediato en Créditos
                    # activos). Todo ocurre en esta misma transacción: si algo
                    # falla, la venta completa se revierte. Ver
                    # creditos.services.registrar_venta_financiada.
                    es_credito = request.POST.get('venta_credito') == '1'
                    if es_credito:
                        from creditos import services as creditos_services
                        creditos_services.registrar_venta_financiada(
                            venta, empresa, request.user, request.POST,
                        )
                    else:
                        # Pagos (uno a tres métodos, ver modal "Confirmar
                        # Venta"): llegan en arrays paralelos, igual que los
                        # ítems. Se validan y se crean ANTES de tocar caja o
                        # cupo de crédito, porque ambos dependen de ellos
                        # (`venta.monto_pagado_con`).
                        metodos_pago_ids = request.POST.getlist('pago_metodo')
                        valores_pago = request.POST.getlist('pago_valor')
                        if cuenta_checkout:
                            try:
                                total_pago_cuenta = sum((Decimal(valor) for valor in valores_pago), Decimal('0'))
                            except (InvalidOperation, TypeError):
                                raise ValueError('Verifica los valores de pago de la cuenta.')
                            if total_pago_cuenta != venta.total:
                                raise ValueError('El pago debe coincidir exactamente con el total de la cuenta.')
                        pagos_creados = _crear_pagos_de_venta(
                            venta, empresa, metodos_pago_ids, valores_pago, post=request.POST,
                        )

                        venta.metodo_pago = (
                            pagos_creados[0].metodo_pago.codigo if len(pagos_creados) == 1
                            else Sale.MetodoPago.MIXTO
                        )
                        venta.save(update_fields=['metodo_pago'])

                        # Método de pago Crédito: valida cupo disponible del
                        # cliente ANTES de confirmar (el modal ya valida esto
                        # en el navegador, pero se revalida aquí como fuente
                        # de verdad) y, si alcanza, aumenta su saldo utilizado.
                        # En un pago mixto solo se valida/descuenta la porción
                        # que efectivamente se asignó a Crédito, no el total.
                        monto_credito = venta.monto_pagado_con('credito')
                        if monto_credito > 0:
                            cliente = venta.cliente
                            if not cliente.tiene_cupo(monto_credito):
                                raise ValueError(
                                    f'{cliente.nombre_completo} no tiene cupo de crédito suficiente. '
                                    f'Disponible: {cliente.cupo_disponible}, requerido: {monto_credito}.'
                                )
                            cliente.saldo_utilizado = (cliente.saldo_utilizado or Decimal('0')) + monto_credito
                            cliente.save(update_fields=['saldo_utilizado'])

                        # Pago con saldo a favor del cliente: debita el libro
                        # de saldo (MovimientoSaldoFavor tipo USO). El dinero
                        # ya entró cuando se registró el ingreso original;
                        # aquí solo se aplica. Valida disponibilidad y deja
                        # trazabilidad. No genera movimiento de caja.
                        monto_saldo_favor = venta.monto_pagado_con(CODIGO_SALDO_FAVOR)
                        if monto_saldo_favor > 0:
                            if not venta.cliente_id:
                                raise ValueError('Para usar saldo a favor debe seleccionar un cliente.')
                            ie_services.usar_saldo_favor_en_venta(
                                empresa, request.user, venta.cliente, monto_saldo_favor, venta,
                                referencia=f'V{venta.pk}',
                            )

                    # Si el vendedor tiene una caja abierta y la venta tuvo
                    # una porción pagada en efectivo (total o parcial en
                    # un pago mixto), la suma automáticamente al saldo de
                    # esa caja (ver cashregister.services). Para el resto
                    # de métodos de pago no se genera movimiento; igual
                    # aparecerán en el cierre vía
                    # CashSession.ventas_del_periodo.
                    _registrar_efectivo_recibido(venta, request.POST.get('efectivo_recibido'))
                    if pedido_checkout_locked:
                        pedido_checkout_locked.estado = PedidoSalon.Estado.CERRADO
                        pedido_checkout_locked.cerrado = timezone.now()
                        pedido_checkout_locked.cobro_usuario = None
                        pedido_checkout_locked.cobro_hasta = None
                        pedido_checkout_locked.cobro_token = ''
                        pedido_checkout_locked.save(update_fields=(
                            'estado', 'cerrado', 'cobro_usuario', 'cobro_hasta', 'cobro_token',
                        ))
                        from gastronomia.operacion_salon import auditar
                        auditar(
                            request, pedido_checkout_locked, 'Cobró cuenta de salón desde POS',
                            venta=venta.pk, mesero=pedido_checkout_locked.mesero_id,
                            cajero=request.user.pk, sesion_caja=sesion_caja.pk,
                        )
                        if pedido_checkout_locked.mesa_id:
                            pedido_checkout_locked.mesa.por_limpiar = True
                            pedido_checkout_locked.mesa.save(update_fields=('por_limpiar',))
                    cashregister_services.registrar_venta_en_caja(
                        venta, usuario_caja=request.user if cuenta_checkout else None,
                    )

                for aviso in dict.fromkeys(avisos_receta):
                    messages.warning(request, aviso)
                if es_credito:
                    messages.success(
                        request,
                        f'Venta {venta.numero} registrada a crédito. Saldo pendiente: '
                        f'${venta.credito.saldo_pendiente:,.0f} (ya aparece en Créditos activos).',
                    )
                else:
                    messages.success(request, f'Venta {venta.numero} registrada correctamente.')
                if cuenta_checkout:
                    return redirect('gastronomia:comprobante_cobro', pk=cuenta_checkout.pk)
                if request.POST.get('origen') == 'pos':
                    if request.POST.get('enviar_factura_correo') == '1':
                        from .views_acciones import enviar_factura_pos_al_cliente

                        transaction.on_commit(lambda: enviar_factura_pos_al_cliente(request, venta), robust=True)
                    request.session['pos_venta_exitosa'] = venta.pk
                    return redirect('sales:sale_create')
                return redirect('sales:sale_detail', pk=venta.pk)
            except ConfirmarFaltantes as e:
                confirmar_faltantes = True
                messages.warning(request, str(e))
            except ValueError as e:
                messages.error(request, str(e))
        else:
            messages.error(request, 'Corrige los errores del formulario.')
    else:
        initial = {}
        if cuenta_checkout:
            initial['observaciones'] = 'Cuenta de salón #{} · Mesa {} · Mesero: {}'.format(
                cuenta_checkout.pk, cuenta_checkout.mesa.nombre if cuenta_checkout.mesa else 'Sin mesa',
                cuenta_checkout.mesero.get_full_name() or cuenta_checkout.mesero.username,
            )
            initial['descuento_porcentaje'] = 0
        form = SaleForm(empresa=empresa, initial=initial)

    # Cliente predeterminado ("Cliente Mostrador"): se ofrece ya
    # preseleccionado en un formulario nuevo (GET) para agilizar ventas
    # de mostrador sin datos del comprador; el vendedor puede quitarlo y
    # buscar otro cliente normalmente. No aplica si el formulario viene
    # de un POST (ya sea inválido o sin productos): ahí se respeta
    # siempre el cliente que el vendedor ya había elegido.
    cliente_mostrador = None
    if request.method == 'GET':
        cliente_mostrador, _creado = Client.objects.get_or_create(
            empresa=empresa, documento='CF-000000',
            defaults={'nombre': 'Cliente', 'apellido': 'Mostrador'},
        )

    metodos = PaymentMethod.activos_de(empresa, incluir_convenios=True)
    if sesion_caja is not None:
        metodos = sesion_caja.filtrar_metodos(metodos)
    venta_exitosa = None
    if request.method == 'GET':
        venta_id = request.session.pop('pos_venta_exitosa', None)
        if venta_id:
            venta_exitosa = Sale.objects.select_related('cliente').filter(
                pk=venta_id, empresa=empresa, vendedor=request.user, estado=Sale.Estado.COMPLETADA,
            ).first()
    whatsapp_manual = ''
    agradecimiento_whatsapp = ''
    whatsapp_automatico = False
    if venta_exitosa:
        from django.conf import settings
        from . import documentos, whatsapp

        whatsapp_automatico = whatsapp.disponible() and bool(settings.WHATSAPP_CLOUD_INVOICE_TEMPLATE)
        agradecimiento_whatsapp = (
            f'Hola, te compartimos el comprobante {venta_exitosa.numero}. '
            f'¡Gracias por tu compra en {empresa.nombre_comercial}!'
        )
        cliente = venta_exitosa.cliente
        telefono = documentos.normalizar_telefono(cliente.celular) or documentos.normalizar_telefono(cliente.telefono)
        if telefono:
            from urllib.parse import urlencode

            whatsapp_manual = f'https://wa.me/{telefono}?' + urlencode({'text': agradecimiento_whatsapp})
    contexto = {
        'venta_exitosa': venta_exitosa,
        'confirmar_faltantes_receta': confirmar_faltantes,
        'denominaciones_cierre_pos': DENOMINACIONES,
        'imprimir_pos': PrintSettings.objects.filter(
            company__empresa=empresa, auto_imprimir_pos=True,
        ).exists() if venta_exitosa else False,
        'whatsapp_manual': whatsapp_manual,
        'agradecimiento_whatsapp': agradecimiento_whatsapp,
        'whatsapp_automatico': whatsapp_automatico,
        'form': form,
        'titulo': 'Nueva venta',
        'seccion_activa': 'ventas',
        'categorias': Category.objects.filter(
                    pk__in=CategoriaEmpresa.objects.filter(empresa=empresa, activo=True).values('categoria_id'),
                ).order_by('nombre'),
        'cliente_mostrador': cliente_mostrador,
        'metodos_pago': metodos,
        'sesion_caja': sesion_caja,
        'codigo_saldo_favor': CODIGO_SALDO_FAVOR,
        'cuenta_checkout': cuenta_checkout,
        'pos_cuenta_lineas': ([{
            'id': linea.plato.producto_empresa.producto_id,
            'nombre': linea.nombre,
            'codigo': linea.plato.producto_empresa.producto.codigo or '',
            'unidad_medida': linea.plato.producto_empresa.producto.unidad_medida or 'UND',
            'precio_venta': str(linea.precio),
            'precio_compra': str(linea.plato.producto_empresa.precio_compra),
            'stock': str(linea.plato.producto_empresa.stock),
            'inventariable': linea.plato.producto_empresa.producto.inventariable,
            'imagen': linea.plato.producto_empresa.producto.imagen.url if linea.plato.producto_empresa.producto.imagen else None,
            'cantidad': linea.cantidad,
            'indicaciones': linea.indicaciones,
        } for linea in lineas_cuenta] if cuenta_checkout else []),
    }
    return _render_pos(request, 'sales/sale_form.html', contexto)


@login_required
@role_required(*ROLES_VENTAS)
def sale_detail(request, pk):
    """Detalle de una venta (solo si pertenece a la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    venta = get_object_or_404(
        Sale.objects.select_related('cliente', 'vendedor', 'responsable').prefetch_related('pagos__metodo_pago'), pk=pk, empresa=empresa,
    )
    if venta.estado == Sale.Estado.APERTURA:
        return redirect('creditos:credito_detail', pk=venta.credito.pk)
    config = obtener_configuracion_empresa(empresa)
    contexto = {
        'venta': venta,
        'items': venta.items.select_related('producto', 'consumo_receta__version').all(),
        'facturacion': config['facturacion'],
        'ventas_cfg': config['ventas_cfg'],
        # Venta generada desde una orden de servicio técnico: se facturan
        # los ítems reales (el/los repuestos, y la mano de obra solo si la
        # orden la tiene), NO un concepto agrupado "Servicio técnico - ...".
        'agrupar_servicio_tecnico': False,
        'seccion_activa': 'ventas',
        'envios': venta.envios.select_related('usuario')[:10],
    }
    return render(request, 'sales/sale_detail.html', contexto)


@login_required
@role_required(*ROLES_VENTAS)
@xframe_options_sameorigin
def sale_print(request, pk):
    """Comprobante de venta imprimible (ticket térmico o factura tamaño carta).

    Usa los datos de Configuración de Empresa (identidad visual, facturación,
    ventas e impresión) de la empresa actual para armar el documento, sin
    depender del layout general del ERP.

    El formato normalmente lo define Configuración → Impresión
    (`PrintSettings.tamano_ticket`), pero puede pedirse explícitamente
    con `?formato=carta`, `?formato=80mm` o `?formato=58mm` -por
    ejemplo, desde los botones "Imprimir" del detalle de venta, para
    poder sacar la misma factura en carta o en ticket sin tener que ir
    a cambiar la configuración de la empresa cada vez. Un valor fuera
    de esos tres se ignora y se usa el tamaño configurado como
    siempre; nunca se guarda, solo cambia esta impresión puntual.
    """
    empresa_actual = obtener_empresa_actual(request)
    venta = get_object_or_404(
        Sale.objects.exclude(estado=Sale.Estado.APERTURA)
        .select_related('cliente', 'vendedor', 'responsable', 'sesion_caja__caja', 'sesion_caja__usuario', 'credito')
        .prefetch_related('pagos__metodo_pago'),
        pk=pk, empresa=empresa_actual,
    )
    config = obtener_configuracion_empresa(empresa_actual)
    empresa = config['empresa']
    impresion = config['impresion']

    formato_solicitado = request.GET.get('formato', '').strip()
    if formato_solicitado in PrintSettings.TamanoTicket.values:
        impresion.tamano_ticket = formato_solicitado
    elif formato_solicitado == 'ticket' and impresion.tamano_ticket == PrintSettings.TamanoTicket.CARTA:
        impresion.tamano_ticket = PrintSettings.TamanoTicket.MM80

    prefijo = config['facturacion'].prefijo_facturacion
    referencia = '-'.join(filter(None, (prefijo, str(venta.numero_factura)))) if venta.numero_factura else venta.numero
    pagos = list(venta.pagos.all())
    credito = getattr(venta, 'credito', None)
    financiados = ('credito', 'plan_separe')
    total_pagado = sum((p.valor for p in pagos if p.metodo_pago.codigo not in financiados), Decimal('0'))
    saldo_pendiente = credito.saldo_pendiente if credito else sum(
        (p.valor for p in pagos if p.metodo_pago.codigo in financiados), Decimal('0'),
    )
    if not pagos and not credito:
        if venta.metodo_pago == Sale.MetodoPago.CREDITO:
            saldo_pendiente = venta.total
        elif venta.metodo_pago == Sale.MetodoPago.MIXTO:
            total_pagado = None
        else:
            total_pagado = venta.total
    margenes = impresion.margenes.split(',')
    if len(margenes) != 4 or not all(m.strip().isascii() and m.strip().isdecimal() and len(m.strip()) <= 2 for m in margenes):
        margenes = ['5'] * 4
    superior, inferior, izquierda, derecha = (min(int(m), 12) for m in margenes)

    # Base gravable (subtotal sin IVA) SOLO para mostrarla en el
    # comprobante: `Sale.recalcular()` nunca la guarda como campo propio
    # porque no la necesita para ningún cálculo (ver sales/models.py,
    # Sale.recalcular) -- el precio de cada ítem ya incluye el IVA, y
    # `iva_valor` es un desglose informativo de lo que ya está adentro
    # de `total`. Por construcción, base_gravable + iva_valor = total
    # siempre cuadra exacto, sin importar descuentos.
    base_gravable = venta.total - venta.iva_valor

    qr_contenido = None
    if impresion.mostrar_qr:
        qr_contenido = (
            f'Factura {referencia} | {empresa.nombre_comercial or empresa.razon_social} '
            f'| NIT {empresa.nit} | Total: {empresa.simbolo_moneda}{venta.total} '
            f'| Fecha: {venta.fecha:%d/%m/%Y %H:%M}'
        )

    contexto = {
        'venta': venta,
        'base_gravable': base_gravable,
        'referencia_ticket': referencia,
        'pagos_ticket': pagos,
        'total_pagado_ticket': total_pagado,
        'saldo_pendiente_ticket': saldo_pendiente,
        'fuente_ticket': max(7, min(12, impresion.fuente_ticket)),
        'margen_ticket': (
            '12px' if impresion.tamano_ticket == PrintSettings.TamanoTicket.MM80
            and superior == inferior == izquierda == derecha == 5
            else f'{superior}mm {derecha}mm {inferior}mm {izquierda}mm'
        ),
        'imprimir_automaticamente': request.GET.get('imprimir') == '1',
        'items': venta.items.select_related('producto').all(),
        'agrupar_servicio_tecnico': False,
        'empresa': empresa,
        'branding': config['branding'],
        'facturacion': config['facturacion'],
        'ventas_cfg': config['ventas_cfg'],
        'impresion': impresion,
        'qr_data_uri': generar_qr_data_uri(qr_contenido),
        # Código de barras con la referencia de la venta (mismo dato que
        # ya se usa para el QR), para que el cliente pueda solicitar más
        # adelante la factura electrónica citando/escaneando esta
        # referencia -- no implica un portal de autofactura automático,
        # ver nota en sale_print.html.
        'barcode_data_uri': generar_codigo_barras_data_uri(referencia) if impresion.mostrar_codigo_barras else None,
    }
    return render(request, 'sales/sale_print.html', contexto)


@login_required
@role_required(*ROLES_VENTAS)
def sale_void(request, pk):
    """Anular una venta y devolver el stock (solo si pertenece a la
    empresa actual)."""
    empresa = obtener_empresa_actual(request)
    venta = get_object_or_404(Sale.objects.exclude(estado=Sale.Estado.APERTURA), pk=pk, empresa=empresa)
    if request.method == 'POST':
        if conteo_abierto(empresa) is not None:
            messages.error(request, MENSAJE_CONTEO_ABIERTO)
            return redirect('sales:sale_detail', pk=venta.pk)
        if venta.estado == Sale.Estado.ANULADA:
            messages.warning(request, 'La venta ya está anulada.')
            return redirect('sales:sale_detail', pk=venta.pk)

        # Operación sensible: exige motivo y confirmación explícita.
        motivo = request.POST.get('motivo', '').strip()
        if len(motivo) < 5 or request.POST.get('confirmar') != 'on':
            messages.error(request, 'Para anular indica el motivo (mínimo 5 caracteres) y confirma la operación.')
            return render(request, 'sales/sale_confirm_void.html',
                          {'venta': venta, 'seccion_activa': 'ventas', 'motivo': motivo})

        # Venta a crédito con abonos posteriores: ese dinero ya entró a caja o
        # a un método de pago; se debe devolver al cliente antes de anular.
        credito = getattr(venta, 'credito', None)
        if credito is not None and credito.abonos.exists():
            messages.error(
                request,
                f'No se puede anular {venta.numero}: su crédito ya tiene abonos posteriores. '
                'Devuelve esos pagos al cliente antes de anular la venta.',
            )
            return redirect('sales:sale_detail', pk=venta.pk)

        with transaction.atomic():
            venta = Sale.objects.select_for_update().get(pk=venta.pk, empresa=empresa)
            if venta.estado == Sale.Estado.ANULADA:
                messages.warning(request, 'La venta ya está anulada.')
                return redirect('sales:sale_detail', pk=venta.pk)
            if venta.pagos.filter(extracto_convenio__isnull=False).exists():
                messages.error(request, 'Deshaz el cruce del recaudo del convenio en Contabilidad antes de anular la venta.')
                return redirect('sales:sale_detail', pk=venta.pk)
            if venta.notas.exists():
                messages.error(request, 'No se puede anular una venta con notas crédito/débito emitidas.')
                return redirect('sales:sale_detail', pk=venta.pk)
            antes = historial_ventas.estado_actual(venta)
            # Si la venta fue generada automáticamente al facturar una
            # reparación (ver RepairOrder.facturar), sus repuestos ya
            # fueron descontados del stock al usarse en la orden de
            # servicio (no al facturar). Devolver stock aquí duplicaría
            # esa devolución incorrectamente, así que se omite.
            if not hasattr(venta, 'orden_servicio'):
                # Devolver stock de cada ítem (stock real, por empresa)
                for item in venta.items.filter(movio_inventario=True).select_related('producto'):
                    producto_empresa = item.producto.para_empresa(empresa)
                    producto_empresa.stock += item.cantidad
                    producto_empresa.save(update_fields=['stock'])
                    inventory_services.registrar_movimiento_pe(
                        producto_empresa, item.cantidad, 'anulacion_venta', usuario=request.user,
                        costo=producto_empresa.costo_promedio, documento=venta.numero,
                        detalle='Anulación de venta: las unidades regresan al inventario',
                        clave=f'anulacion:{item.pk}',
                    )
            from gastronomia.consumo_venta import revertir_recetas

            revertir_recetas(venta, request.user)
            venta.estado = Sale.Estado.ANULADA
            venta.motivo_anulacion = motivo
            venta.anulada_por = request.user
            venta.fecha_anulacion = timezone.now()
            venta.save(update_fields=['estado', 'motivo_anulacion', 'anulada_por', 'fecha_anulacion'])
            historial_ventas.registrar(
                venta, 'anulacion', request.user, motivo=motivo, anterior=antes,
                nuevo={'estado': venta.estado}, referencia=venta.numero)

            # Si la venta tuvo una porción pagada a Crédito (total o
            # parcial, en un pago mixto), revierte esa porción del cupo
            # utilizado del cliente (nunca queda negativo, por si ya se
            # había ajustado manualmente desde otro lado).
            # Una venta a crédito con cuenta por cobrar (módulo Créditos) se
            # cierra aparte: devuelve solo su saldo pendiente al cupo y queda
            # anulada en Créditos activos.
            if credito is not None:
                from creditos import services as creditos_services
                creditos_services.anular_credito_de_venta(venta, empresa)
            monto_credito = venta.monto_pagado_con('credito') if credito is None else 0
            if monto_credito > 0:
                cliente = venta.cliente
                cliente.saldo_utilizado = max(
                    Decimal('0'), (cliente.saldo_utilizado or Decimal('0')) - monto_credito,
                )
                cliente.save(update_fields=['saldo_utilizado'])

            # Si la venta en efectivo había sumado automáticamente al
            # saldo de su caja (ver registrar_venta_en_caja) y esa caja
            # sigue abierta, se registra un ajuste negativo que la
            # compensa; no aplica si la caja ya está cerrada o si la
            # venta no se pagó en efectivo.
            cashregister_services.reversar_venta_en_caja(venta)

        messages.success(request, f'Venta {venta.numero} anulada y stock devuelto.')
        return redirect('sales:sale_detail', pk=venta.pk)

    contexto = {'venta': venta, 'seccion_activa': 'ventas'}
    return render(request, 'sales/sale_confirm_void.html', contexto)
