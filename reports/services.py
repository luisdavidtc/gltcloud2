"""
Capa de consultas y agregaciones del módulo de Reportes.

Principio general de este archivo: **reutilizar, no duplicar**. Cada
función de aquí arma una consulta de solo lectura sobre los modelos
que ya existen en el resto del ERP (Sale/SaleItem, Product, Client,
Proveedor, CashSession/CashMovement, RepairOrder); cuando ya existe
una función equivalente en otra app (ej.
`cashregister.services.calcular_resumen_movimientos`), se llama a esa
función en vez de recalcular lo mismo aquí.

Cada reporte expone una función `filtrar_<reporte>(request, empresa)`
que lee y valida los parámetros de la URL, y una o más funciones de
resumen que reciben el queryset/lista ya filtrada. Este split existe
para que la vista HTML, la exportación a Excel, la exportación a PDF y
el ticket de impresión —cuando aplica— usen exactamente los mismos
datos sin repetir el filtrado en cada uno.

Todas las consultas usan `select_related`/`prefetch_related` sobre
las relaciones que se acceden en listados y tablas, para evitar
problemas N+1.

Auditoría de arquitectura multiempresa: todas las funciones `filtrar_*`,
`resumen_inventario`/`indicadores_dashboard`, y también
`usuarios_vendedores`/`tecnicos`, reciben `empresas` (lista/queryset,
nunca una sola `Empresa`) y filtran con `empresa__in=empresas` — Fase M
(ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md, sección 3):
"Empresa: Todas" pasa `request.user.empresas_accesibles` completo, una
empresa puntual pasa `[esa_empresa]`; nunca cambia el resultado para
quien solo tiene una empresa (la lista trae un solo elemento, igual
que el `empresa=empresa` de antes). Ver `.tenant_utils.
obtener_empresas_filtradas`.
"""

from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum, Value
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from accounts.models import CustomUser
from cashregister import services as cashregister_services
from cashregister.models import CashMovement, CashSession
from clients.models import Client
from inventory.models import Category, Product
from providers.models import Proveedor
from repairs.models import RepairOrder
from sales.models import Sale, SaleItem, SalePayment

from .utils import aplicar_orden_queryset, fecha_unica, ordenar_lista, rango_fechas

CERO = Decimal('0')

DECIMAL_REPORTE = DecimalField(max_digits=14, decimal_places=2)

def usuarios_vendedores(empresas):
    """Usuarios que pueden aparecer en el filtro "Usuario" de los
    reportes de ventas/caja (todos los que tienen o podrían tener
    ventas o sesiones de caja a su nombre: administradores y
    vendedores), acotados a la empresa actual. Se usa `order_by` sobre
    nombre para que el <select> quede alfabético.
    """
    return CustomUser.objects.filter(
        empresa__in=empresas, role__in=[CustomUser.Roles.ADMIN, CustomUser.Roles.VENDEDOR],
    ).order_by('first_name', 'username')


def tecnicos(empresas):
    """Usuarios técnicos de la empresa actual, para el filtro del
    reporte de reparaciones."""
    return CustomUser.objects.filter(empresa__in=empresas, role=CustomUser.Roles.TECNICO).order_by(
        'first_name', 'username',
    )


# ============================================================
# Ventas (comunes a "Ventas del día" y "Ventas por rango")
# ============================================================

CAMPOS_ORDEN_VENTAS = {
    'fecha': 'fecha', 'total': 'total', 'ganancia': 'ganancia',
    'cliente': 'cliente__nombre', 'factura': 'invoice_number',
}


def filtrar_ventas(request, empresas, modo='rango'):
    """Filtra Sale (de la empresa dada) según los filtros comunes a los
    reportes de ventas: fecha única o rango, usuario (vendedor), método
    de pago y búsqueda por cliente/vendedor/número de factura.

    `modo='dia'`: usa un único parámetro `fecha` (hoy por defecto).
    `modo='rango'`: usa `desde`/`hasta` (sin valor por defecto, para
    no limitar accidentalmente un reporte pensado para históricos).

    Devuelve (queryset, filtros) — `filtros` es el dict ya normalizado
    que reutilizan la plantilla, el Excel, el PDF y el ticket.
    """
    usuario_id = request.GET.get('usuario', '').strip()
    metodo_pago = request.GET.get('metodo_pago', '').strip()
    busqueda = request.GET.get('q', '').strip()
    orden = request.GET.get('orden', '').strip()

    ventas = Sale.objects.select_related('cliente', 'vendedor').prefetch_related('pagos__metodo_pago').filter(
        empresa__in=empresas, estado=Sale.Estado.COMPLETADA,
    )

    if modo == 'dia':
        fecha = fecha_unica(request, por_defecto_hoy=True)
        desde = hasta = fecha
        if fecha:
            ventas = ventas.filter(fecha__date=fecha)
    else:
        desde, hasta = rango_fechas(request)
        fecha = ''
        if desde:
            ventas = ventas.filter(fecha__date__gte=desde)
        if hasta:
            ventas = ventas.filter(fecha__date__lte=hasta)

    if usuario_id:
        ventas = ventas.filter(vendedor_id=usuario_id)
    if metodo_pago:
        # `metodo_pago` ahora es el pk de un `company.PaymentMethod`
        # (métodos configurables, ver company/models.py): una venta
        # puede tener varias líneas de pago, así que se filtra por las
        # que incluyan ESE método entre sus `SalePayment` y se
        # deduplica con distinct() para no repetirla si tuviera más de
        # un pago con el mismo método.
        ventas = ventas.filter(pagos__metodo_pago_id=metodo_pago).distinct()

    if busqueda:
        condicion = (
            Q(cliente__nombre__icontains=busqueda)
            | Q(cliente__apellido__icontains=busqueda)
            | Q(cliente__documento__icontains=busqueda)
            | Q(vendedor__first_name__icontains=busqueda)
            | Q(vendedor__last_name__icontains=busqueda)
            | Q(vendedor__username__icontains=busqueda)
        )
        if busqueda.isdigit():
            condicion |= Q(invoice_number=int(busqueda))
        ventas = ventas.filter(condicion)

    ventas = aplicar_orden_queryset(ventas, orden, CAMPOS_ORDEN_VENTAS, default=['-fecha'])

    filtros = {
        'fecha': fecha, 'desde': desde, 'hasta': hasta, 'usuario_id': usuario_id,
        'metodo_pago': metodo_pago, 'busqueda': busqueda, 'orden': orden,
    }
    return ventas, filtros


def resumen_ventas(ventas):
    """KPIs de un queryset de ventas ya filtrado (ver `filtrar_ventas`):
    total vendido, cantidad de facturas, unidades/productos vendidos,
    utilidad, desglose por método de pago (los métodos configurables
    reales de la empresa, ver `company.models.PaymentMethod`) y
    desglose de IVA por tarifa (19%, Excluido/Exento, etc.).

    Única fuente de verdad de estos cálculos dentro del módulo de
    Reportes: la usan la pantalla, el Excel, el PDF y el ticket de
    Ventas del día / Ventas por rango, para que nunca queden
    desajustados entre sí.
    """
    agregado = ventas.aggregate(
        total_ventas=Coalesce(Sum('total'), Value(CERO, output_field=DECIMAL_REPORTE)),
        utilidad=Coalesce(Sum('ganancia'), Value(CERO, output_field=DECIMAL_REPORTE)),
        cantidad_facturas=Count('id'),
    )

    productos_vendidos = SaleItem.objects.filter(venta__in=ventas).aggregate(
        unidades=Coalesce(Sum('cantidad'), Decimal('0')),
    )['unidades']

    # Desglose por método de pago: se agrupa por SalePayment (no por
    # Sale.metodo_pago) para que una venta con pago mixto (ver
    # sales.models.SalePayment) aparezca repartida en sus métodos reales
    # -ej. mitad efectivo, mitad tarjeta- en vez de perderse entera bajo
    # el genérico "Pago mixto". Se agrupa por el método de pago real
    # (configurable por empresa), no por una lista fija.
    agregado_pagos = (
        SalePayment.objects.filter(venta__in=ventas)
        .values('metodo_pago_id', 'metodo_pago__nombre')
        .order_by('metodo_pago__orden', 'metodo_pago__nombre')
        .annotate(total=Sum('valor'), cantidad=Count('id'))
    )
    desglose_metodo_pago = [
        {
            'clave': fila['metodo_pago_id'],
            'etiqueta': fila['metodo_pago__nombre'],
            'total': fila['total'] or CERO,
            'cantidad': fila['cantidad'],
        }
        for fila in agregado_pagos
    ]

    # Desglose de IVA por tarifa: se arma línea por línea (SaleItem, no
    # a nivel de Sale) porque `iva_porcentaje` es por producto -una
    # misma venta puede mezclar líneas Gravadas al 19% con líneas
    # Excluidas/Exentas al 0%, ver `inventory.models.Product.
    # tipo_iva_venta`- y esa mezcla se pierde si solo se mira el
    # `Sale.iva_valor` ya consolidado.
    #
    # Cada línea se pondera por el factor de descuento GLOBAL de su
    # propia venta (`venta.total / venta.subtotal`), el mismo criterio
    # de prorrateo que usa `Sale.recalcular()` para que el IVA de la
    # venta completa cuadre con su total; así, la suma de este desglose
    # siempre coincide exactamente con la suma de `Sale.iva_valor` de
    # las ventas filtradas, incluso si alguna tuvo descuento.
    acumulado_por_tarifa = {}
    items_con_venta = (
        SaleItem.objects.filter(venta__in=ventas)
        .select_related('venta')
        .only('subtotal', 'iva_porcentaje', 'venta__subtotal', 'venta__total')
    )
    for item in items_con_venta:
        venta = item.venta
        factor = (venta.total / venta.subtotal) if venta.subtotal else Decimal('1')
        tarifa = item.iva_porcentaje or CERO
        acumulado = acumulado_por_tarifa.setdefault(
            tarifa, {'base': CERO, 'iva': CERO, 'bruto': CERO, 'cantidad': 0},
        )
        acumulado['base'] += item.base_gravable * factor
        acumulado['iva'] += item.iva_valor * factor
        acumulado['bruto'] += item.subtotal * factor
        acumulado['cantidad'] += 1

    desglose_iva = [
        {
            'tarifa': tarifa,
            'etiqueta': f'IVA {tarifa.normalize()}%' if tarifa > 0 else 'Excluido / Exento',
            'base': datos['base'].quantize(Decimal('0.01')),
            'iva': datos['iva'].quantize(Decimal('0.01')),
            'total': datos['bruto'].quantize(Decimal('0.01')),
            'cantidad': datos['cantidad'],
        }
        for tarifa, datos in sorted(acumulado_por_tarifa.items(), key=lambda par: -par[0])
    ]
    iva_total = sum((fila['iva'] for fila in desglose_iva), CERO)
    base_gravable_total = sum((fila['base'] for fila in desglose_iva), CERO)

    return {
        'total_ventas': agregado['total_ventas'],
        'cantidad_facturas': agregado['cantidad_facturas'],
        'productos_vendidos': productos_vendidos,
        'utilidad': agregado['utilidad'],
        'desglose_metodo_pago': desglose_metodo_pago,
        'desglose_iva': desglose_iva,
        'iva_total': iva_total,
        'base_gravable_total': base_gravable_total,
    }


# ============================================================
# Productos más vendidos
# ============================================================

def top_productos_vendidos(ventas, limite=20):
    """Ranking de productos más vendidos dentro de un queryset de
    ventas ya filtrado (ver `filtrar_ventas`), ordenado por unidades
    vendidas de mayor a menor. `limite=None` devuelve el listado
    completo (usado en Excel/PDF, donde no se pagina).

    No necesita `empresa` propio: `SaleItem` se filtra por
    `venta__in=ventas`, y `ventas` ya viene filtrado por empresa desde
    `filtrar_ventas`.
    """
    utilidad_item = ExpressionWrapper(
        (F('precio_unitario') - F('precio_compra')) * F('cantidad') - F('descuento'),
        output_field=DECIMAL_REPORTE,
    )
    consulta = (
        SaleItem.objects.filter(venta__in=ventas)
        .values('producto_id', 'producto__nombre', 'producto__codigo', 'producto__categoria__nombre')
        .annotate(
            unidades=Sum('cantidad'),
            total_vendido=Sum('subtotal'),
            utilidad=Sum(utilidad_item),
        )
        .order_by('-unidades', '-total_vendido')
    )
    return consulta[:limite] if limite else consulta


# ============================================================
# Inventario
# ============================================================

CAMPOS_ORDEN_INVENTARIO = {
    'nombre': 'nombre', 'stock': 'stock', 'categoria': 'categoria__nombre', 'precio_venta': 'precio_venta',
}


def filtrar_inventario(request, empresas):
    """Filtra Product (de la empresa dada) por búsqueda, categoría y
    estado de stock (bajo/agotado/normal), reutilizando el mismo
    criterio de `Product.stock_bajo` (stock <= stock_minimo) que ya usa
    el Dashboard e Inventario, sin redefinirlo."""
    busqueda = request.GET.get('q', '').strip()
    categoria_id = request.GET.get('categoria', '').strip()
    estado_stock = request.GET.get('estado_stock', '').strip()
    orden = request.GET.get('orden', '').strip()

    productos = Product.objects.select_related('categoria').filter(empresa__in=empresas)
    if busqueda:
        productos = productos.filter(
            Q(nombre__icontains=busqueda)
            | Q(codigo__icontains=busqueda)
            | Q(codigo_barras__icontains=busqueda)
            | Q(marca__icontains=busqueda)
            | Q(modelo__icontains=busqueda)
        )
    if categoria_id:
        productos = productos.filter(categoria_id=categoria_id)
    if estado_stock == 'agotado':
        productos = productos.filter(stock=0)
    elif estado_stock == 'bajo':
        productos = productos.filter(stock__gt=0, stock__lte=F('stock_minimo'))
    elif estado_stock == 'normal':
        productos = productos.filter(stock__gt=F('stock_minimo'))

    productos = aplicar_orden_queryset(productos, orden, CAMPOS_ORDEN_INVENTARIO, default=['nombre'])

    filtros = {
        'busqueda': busqueda, 'categoria_id': categoria_id, 'estado_stock': estado_stock, 'orden': orden,
    }
    return productos, filtros


def resumen_inventario(empresas):
    """Indicadores generales de inventario (de la empresa dada): total
    de productos, unidades en stock, valor del inventario (a precio de
    compra y de venta), productos con bajo stock y productos agotados.
    Se calcula sobre el catálogo completo de esa empresa (sin los
    filtros de búsqueda de pantalla), para que el resumen no cambie
    según lo que el usuario esté buscando en ese momento."""
    valor_compra = ExpressionWrapper(F('stock') * F('precio_compra'), output_field=DECIMAL_REPORTE)
    valor_venta = ExpressionWrapper(F('stock') * F('precio_venta'), output_field=DECIMAL_REPORTE)
    agregado = Product.objects.filter(empresa__in=empresas).aggregate(
        total_productos=Count('id'),
        unidades_totales=Coalesce(Sum('stock'), Decimal('0')),
        valor_inventario_compra=Coalesce(Sum(valor_compra), Value(CERO, output_field=DECIMAL_REPORTE)),
        valor_inventario_venta=Coalesce(Sum(valor_venta), Value(CERO, output_field=DECIMAL_REPORTE)),
        agotados=Count('id', filter=Q(stock=0)),
        bajo_stock=Count('id', filter=Q(stock__gt=0, stock__lte=F('stock_minimo'))),
    )
    return agregado


# ============================================================
# Clientes
# ============================================================

CAMPOS_ORDEN_CLIENTES = {
    'nombre': 'nombre', 'total_compras': 'total_compras', 'cantidad_compras': 'cantidad_compras',
    'fecha_registro': 'fecha_registro',
}


def filtrar_clientes(request, empresas):
    """Clientes de la empresa dada, con el total y la cantidad de
    compras completadas en el rango de fechas indicado (todo el
    histórico si no se filtra), para armar el ranking de "clientes con
    más compras". Nota sobre deuda: el ERP actual no registra ventas a
    crédito ni cuentas por cobrar (`Sale` no tiene ese concepto — ver
    sales/models.py), así que ese dato no se puede calcular sin
    inventar un modelo nuevo; el reporte lo señala explícitamente en
    vez de mostrar un valor inventado.
    """
    busqueda = request.GET.get('q', '').strip()
    desde, hasta = rango_fechas(request)
    orden = request.GET.get('orden', '').strip()

    condicion_compras = Q(ventas__estado=Sale.Estado.COMPLETADA)
    if desde:
        condicion_compras &= Q(ventas__fecha__date__gte=desde)
    if hasta:
        condicion_compras &= Q(ventas__fecha__date__lte=hasta)

    clientes = Client.objects.filter(empresa__in=empresas).annotate(
        total_compras=Coalesce(Sum('ventas__total', filter=condicion_compras), Value(CERO, output_field=DECIMAL_REPORTE)),
        cantidad_compras=Coalesce(Count('ventas', filter=condicion_compras), 0),
    )
    if busqueda:
        clientes = clientes.filter(
            Q(nombre__icontains=busqueda) | Q(apellido__icontains=busqueda) | Q(documento__icontains=busqueda)
        )

    clientes = aplicar_orden_queryset(clientes, orden, CAMPOS_ORDEN_CLIENTES, default=['-total_compras'])

    filtros = {'busqueda': busqueda, 'desde': desde, 'hasta': hasta, 'orden': orden}
    return clientes, filtros


def historial_compras_cliente(cliente, limite=None):
    """Historial de compras completadas de un cliente puntual (usado en
    el detalle expandible de cada fila del reporte de Clientes).

    No necesita `empresa` propio: `cliente` ya viene de un queryset
    filtrado por empresa (la vista lo busca con
    `get_object_or_404(Client, pk=pk, empresa=empresa)`), y sus ventas
    (`cliente.ventas`) pertenecen por definición a la misma empresa que
    el cliente (la relación `Sale.cliente` no cruza empresas: un
    cliente de la empresa A no puede tener ventas registradas para la
    empresa B, porque `SaleForm`/`sale_create` ya validan que el
    cliente elegido pertenezca a la empresa de la venta).
    """
    ventas = (
        cliente.ventas.filter(estado=Sale.Estado.COMPLETADA)
        .select_related('vendedor')
        .prefetch_related('items__producto', 'pagos__metodo_pago')
        .order_by('-fecha')
    )
    return ventas[:limite] if limite else ventas


# ============================================================
# Proveedores y compras
# ============================================================

def filtrar_proveedores(request, empresas):
    """Listado de proveedores de la empresa dada, con los mismos
    filtros que `providers.views.provider_list` (búsqueda, estado,
    ciudad), para que el reporte muestre exactamente el mismo universo
    de proveedores que el módulo de Proveedores.

    Nota sobre "compras realizadas": el módulo de Compras todavía no
    existe en este ERP (no hay modelo `Compra`; ver
    `providers.models.Proveedor.puede_eliminarse`, que ya deja
    preparado el `related_name='compras'` para cuando se implemente en
    una fase posterior). Este reporte no inventa ese modelo: lista los
    proveedores existentes y deja explícito que las compras se
    incorporarán aquí automáticamente en cuanto exista `Compra`, sin
    tener que rehacer el reporte.
    """
    busqueda = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', '').strip()
    ciudad = request.GET.get('ciudad', '').strip()
    orden = request.GET.get('orden', '').strip()

    proveedores = Proveedor.objects.filter(empresa__in=empresas)
    if busqueda:
        proveedores = proveedores.filter(
            Q(razon_social__icontains=busqueda)
            | Q(nombre_comercial__icontains=busqueda)
            | Q(nit__icontains=busqueda)
            | Q(persona_contacto__icontains=busqueda)
        )
    if estado in dict(Proveedor.Estado.choices):
        proveedores = proveedores.filter(estado=estado)
    if ciudad:
        proveedores = proveedores.filter(ciudad__icontains=ciudad)

    campos_orden = {'razon_social': 'razon_social', 'ciudad': 'ciudad', 'estado': 'estado'}
    proveedores = aplicar_orden_queryset(proveedores, orden, campos_orden, default=['razon_social'])

    filtros = {'busqueda': busqueda, 'estado': estado, 'ciudad': ciudad, 'orden': orden}
    return proveedores, filtros


# ============================================================
# Caja
# ============================================================

def filtrar_caja(request, empresas):
    """Sesiones de caja (aperturas/cierres) de la empresa dada, en el
    rango de fechas y usuario indicados, cada una con su resumen de
    ingresos/egresos y saldo calculado por
    `cashregister.services.calcular_resumen_movimientos` -misma fuente
    de verdad que usa el propio módulo de Caja al abrir, cerrar o
    exportar una sesión-, para que el reporte nunca calcule un saldo
    distinto al que vería el usuario dentro de Caja.

    Devuelve (filas, resumen_total, filtros): `filas` es una lista de
    dicts {sesion, saldo_inicial, total_ingresos, total_egresos,
    saldo_actual}, ya que el cálculo por sesión requiere traer sus
    movimientos a Python (no es una sola agregación SQL), tal como ya
    lo hace `cashregister.services`.
    """
    desde, hasta = rango_fechas(request)
    usuario_id = request.GET.get('usuario', '').strip()
    estado = request.GET.get('estado', '').strip()
    orden = request.GET.get('orden', '').strip()

    sesiones = CashSession.objects.select_related('usuario').prefetch_related('movimientos').filter(empresa__in=empresas)
    if desde:
        sesiones = sesiones.filter(fecha_apertura__date__gte=desde)
    if hasta:
        sesiones = sesiones.filter(fecha_apertura__date__lte=hasta)
    if usuario_id:
        sesiones = sesiones.filter(usuario_id=usuario_id)
    if estado in dict(CashSession.Estado.choices):
        sesiones = sesiones.filter(estado=estado)
    sesiones = sesiones.order_by('-fecha_apertura')

    filas = []
    total_ingresos = total_egresos = total_saldo_inicial = total_saldo_final = CERO
    for sesion in sesiones:
        resumen, _movimientos = cashregister_services.calcular_resumen_movimientos(sesion)
        filas.append({
            'sesion': sesion,
            'saldo_inicial': resumen['saldo_inicial'],
            'total_ingresos': resumen['total_ingresos'],
            'total_egresos': resumen['total_egresos'],
            'saldo_actual': resumen['saldo_actual'],
        })
        total_ingresos += resumen['total_ingresos']
        total_egresos += resumen['total_egresos']
        total_saldo_inicial += resumen['saldo_inicial']
        total_saldo_final += resumen['saldo_actual']

    campos_orden = {
        'fecha': 'sesion.fecha_apertura', 'usuario': 'sesion.usuario.username',
        'saldo_inicial': 'saldo_inicial', 'saldo_actual': 'saldo_actual',
    }
    # ordenar_lista solo soporta un nivel de atributo/clave; para
    # "sesion.xxx" se resuelve manualmente antes de delegar.
    if orden:
        descendente = orden.startswith('-')
        clave = orden[1:] if descendente else orden
        ruta = campos_orden.get(clave)
        if ruta:
            partes = ruta.split('.')

            def _extraer(fila, partes=partes):
                valor = fila
                for parte in partes:
                    valor = valor[parte] if isinstance(valor, dict) else getattr(valor, parte, None)
                return valor

            filas.sort(key=lambda f: (_extraer(f) is None, _extraer(f)), reverse=descendente)

    resumen_total = {
        'cantidad_sesiones': len(filas),
        'total_saldo_inicial': total_saldo_inicial,
        'total_ingresos': total_ingresos,
        'total_egresos': total_egresos,
        'total_saldo_final': total_saldo_final,
    }
    filtros = {'desde': desde, 'hasta': hasta, 'usuario_id': usuario_id, 'estado': estado, 'orden': orden}
    return filas, resumen_total, filtros


# ============================================================
# Gastos
# ============================================================

def filtrar_gastos(request, empresas):
    """Movimientos de caja de tipo GASTO en el rango de fechas y
    usuario indicados, restringidos a sesiones de la empresa dada
    (`CashMovement` no tiene su propio campo `empresa`: se filtra a
    través de `sesion__empresa`, igual que el resto del ERP accede a
    ese modelo siempre por su `CashSession` padre). `CashMovement`
    tampoco tiene un campo de categoría propio (ver
    cashregister/models.py); el campo más cercano a una "categoría de
    gasto" es `concepto` (texto corto con el que el usuario registra el
    gasto, ej. "Arriendo", "Servicios públicos"), así que se usa como
    agrupador en `resumen_gastos_por_categoria` en vez de crear un
    campo/modelo nuevo que duplicaría lo que ya existe.
    """
    desde, hasta = rango_fechas(request)
    usuario_id = request.GET.get('usuario', '').strip()
    categoria = request.GET.get('categoria', '').strip()
    orden = request.GET.get('orden', '').strip()

    gastos = CashMovement.objects.select_related('usuario', 'sesion').filter(
        sesion__empresa__in=empresas, tipo=CashMovement.Tipo.GASTO,
    )
    if desde:
        gastos = gastos.filter(fecha_hora__date__gte=desde)
    if hasta:
        gastos = gastos.filter(fecha_hora__date__lte=hasta)
    if usuario_id:
        gastos = gastos.filter(usuario_id=usuario_id)
    if categoria:
        gastos = gastos.filter(concepto__icontains=categoria)

    campos_orden = {'fecha': 'fecha_hora', 'valor': 'valor', 'concepto': 'concepto'}
    gastos = aplicar_orden_queryset(gastos, orden, campos_orden, default=['-fecha_hora'])

    filtros = {'desde': desde, 'hasta': hasta, 'usuario_id': usuario_id, 'categoria': categoria, 'orden': orden}
    return gastos, filtros


def resumen_gastos_por_categoria(gastos):
    """Agrupa un queryset de gastos ya filtrado (ver `filtrar_gastos`)
    por concepto/categoría, con el total y la cantidad de cada uno,
    ordenado de mayor a menor total."""
    return (
        gastos.values('concepto')
        .order_by()
        .annotate(total=Sum('valor'), cantidad=Count('id'))
        .order_by('-total')
    )


# ============================================================
# Reparaciones / Servicio técnico
# ============================================================

CAMPOS_ORDEN_REPARACIONES = {
    'fecha': 'fecha_recepcion', 'total': 'total', 'estado': 'estado', 'cliente': 'cliente__nombre',
}


def filtrar_reparaciones(request, empresas):
    """Órdenes de servicio técnico de la empresa dada, en el rango de
    fechas de recepción, estado y técnico indicados, con búsqueda por
    número de orden, cliente o IMEI."""
    desde, hasta = rango_fechas(request)
    estado = request.GET.get('estado', '').strip()
    tecnico_id = request.GET.get('tecnico', '').strip()
    busqueda = request.GET.get('q', '').strip()
    orden = request.GET.get('orden', '').strip()

    ordenes = RepairOrder.objects.select_related('cliente', 'tecnico').prefetch_related(
        'repuestos__producto',
    ).filter(empresa__in=empresas)
    if desde:
        ordenes = ordenes.filter(fecha_recepcion__date__gte=desde)
    if hasta:
        ordenes = ordenes.filter(fecha_recepcion__date__lte=hasta)
    if estado in dict(RepairOrder.Estado.choices):
        ordenes = ordenes.filter(estado=estado)
    if tecnico_id:
        ordenes = ordenes.filter(tecnico_id=tecnico_id)
    if busqueda:
        ordenes = ordenes.filter(
            Q(numero_orden__icontains=busqueda)
            | Q(cliente__nombre__icontains=busqueda)
            | Q(cliente__apellido__icontains=busqueda)
            | Q(cliente__documento__icontains=busqueda)
            | Q(imei__icontains=busqueda)
        )

    ordenes = aplicar_orden_queryset(ordenes, orden, CAMPOS_ORDEN_REPARACIONES, default=['-fecha_recepcion'])

    filtros = {
        'desde': desde, 'hasta': hasta, 'estado': estado, 'tecnico_id': tecnico_id,
        'busqueda': busqueda, 'orden': orden,
    }
    return ordenes, filtros


def resumen_reparaciones(ordenes):
    """Conteos generales del reporte de reparaciones (ingresadas,
    entregadas, pendientes) y desglose por técnico, sobre el queryset
    ya filtrado (ver `filtrar_reparaciones`)."""
    agregado = ordenes.aggregate(
        total=Count('id'),
        entregadas=Count('id', filter=Q(estado=RepairOrder.Estado.ENTREGADO)),
    )
    total = agregado['total'] or 0
    entregadas = agregado['entregadas'] or 0

    por_tecnico = (
        ordenes.exclude(tecnico__isnull=True)
        # `.order_by()` sin argumentos limpia el ordenamiento heredado de
        # `ordenes` (aplicado por `aplicar_orden_queryset`) antes de
        # agrupar: si no se limpia, Django arrastra esa columna al
        # GROUP BY y descuadra el conteo por técnico.
        .order_by()
        .values('tecnico_id', 'tecnico__first_name', 'tecnico__last_name', 'tecnico__username')
        .annotate(
            cantidad=Count('id'),
            entregadas=Count('id', filter=Q(estado=RepairOrder.Estado.ENTREGADO)),
        )
        .order_by('-cantidad')
    )
    sin_tecnico = ordenes.filter(tecnico__isnull=True).count()

    return {
        'total': total,
        'entregadas': entregadas,
        'pendientes': total - entregadas,
        'por_tecnico': list(por_tecnico),
        'sin_tecnico': sin_tecnico,
    }


# ============================================================
# Dashboard de indicadores
# ============================================================

def indicadores_dashboard(empresas):
    """Datos del Dashboard de Reportes (de la empresa dada): ventas de
    hoy/semana/mes, utilidad, productos más vendidos del mes y series
    para los gráficos (ventas/utilidad de los últimos 30 días y ventas
    por método de pago del mes). Todo se resuelve con agregaciones
    sobre la base de datos (una consulta por serie, no una por día), y
    reutiliza `resumen_ventas`/`top_productos_vendidos` en vez de
    reescribir esos cálculos para el dashboard.
    """
    hoy = timezone.localdate()
    inicio_semana = hoy - timedelta(days=hoy.weekday())
    inicio_mes = hoy.replace(day=1)
    hace_29_dias = hoy - timedelta(days=29)

    completadas = Sale.objects.filter(empresa__in=empresas, estado=Sale.Estado.COMPLETADA)
    ventas_mes_qs = completadas.filter(fecha__date__gte=inicio_mes)

    totales = completadas.aggregate(
        ventas_dia=Coalesce(Sum('total', filter=Q(fecha__date=hoy)), Value(CERO, output_field=DECIMAL_REPORTE)),
        ventas_semana=Coalesce(
            Sum('total', filter=Q(fecha__date__gte=inicio_semana)), Value(CERO, output_field=DECIMAL_REPORTE),
        ),
        ventas_mes=Coalesce(
            Sum('total', filter=Q(fecha__date__gte=inicio_mes)), Value(CERO, output_field=DECIMAL_REPORTE),
        ),
        utilidad_dia=Coalesce(Sum('ganancia', filter=Q(fecha__date=hoy)), Value(CERO, output_field=DECIMAL_REPORTE)),
        utilidad_mes=Coalesce(
            Sum('ganancia', filter=Q(fecha__date__gte=inicio_mes)), Value(CERO, output_field=DECIMAL_REPORTE),
        ),
        facturas_mes=Count('id', filter=Q(fecha__date__gte=inicio_mes)),
    )

    top_mes = list(top_productos_vendidos(ventas_mes_qs, limite=5))

    # Serie diaria (últimos 30 días) en una sola consulta agrupada,
    # en vez de 30 consultas sueltas (una por día).
    por_dia = (
        completadas.filter(fecha__date__gte=hace_29_dias)
        .annotate(dia=TruncDate('fecha'))
        .values('dia')
        .order_by('dia')
        .annotate(total=Sum('total'), utilidad=Sum('ganancia'))
    )
    mapa_por_dia = {fila['dia']: fila for fila in por_dia}

    etiquetas, serie_ventas, serie_utilidad = [], [], []
    for i in range(29, -1, -1):
        dia = hoy - timedelta(days=i)
        fila = mapa_por_dia.get(dia)
        etiquetas.append(dia.strftime('%d/%m'))
        serie_ventas.append(float(fila['total']) if fila and fila['total'] else 0.0)
        serie_utilidad.append(float(fila['utilidad']) if fila and fila['utilidad'] else 0.0)

    resumen_metodo_pago_mes = resumen_ventas(ventas_mes_qs)['desglose_metodo_pago']

    equipos_en_reparacion = RepairOrder.objects.filter(empresa__in=empresas).exclude(
        estado=RepairOrder.Estado.ENTREGADO,
    ).count()
    productos_bajo_stock = Product.objects.filter(
        empresa__in=empresas, stock__gt=0, stock__lte=F('stock_minimo'),
    ).count()
    productos_agotados = Product.objects.filter(empresa__in=empresas, stock=0).count()

    return {
        'ventas_dia': totales['ventas_dia'],
        'ventas_semana': totales['ventas_semana'],
        'ventas_mes': totales['ventas_mes'],
        'utilidad_dia': totales['utilidad_dia'],
        'utilidad_mes': totales['utilidad_mes'],
        'facturas_mes': totales['facturas_mes'],
        'top_productos_mes': top_mes,
        'etiquetas_30_dias': etiquetas,
        'serie_ventas_30_dias': serie_ventas,
        'serie_utilidad_30_dias': serie_utilidad,
        'desglose_metodo_pago_mes': resumen_metodo_pago_mes,
        'equipos_en_reparacion': equipos_en_reparacion,
        'productos_bajo_stock': productos_bajo_stock,
        'productos_agotados': productos_agotados,
    }
