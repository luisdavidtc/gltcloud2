"""
Vistas de la app inventory: CRUD de productos y categorías.

Entrega 1 del plan multiempresa (ver /tenants/ROADMAP.md): cada vista
resuelve la empresa actual con `inventory.tenant_utils.obtener_empresa_actual`
y:
  1. Filtra toda consulta de listado por esa empresa (`empresa=empresa`).
  2. Al crear, asigna esa empresa al nuevo registro.
  3. Al editar/eliminar/ver el detalle, busca el objeto **ya filtrado por
     empresa** (`get_object_or_404(Product, pk=pk, empresa=empresa)`), no
     solo por pk — así, aunque alguien adivine o cambie el número de un
     producto en la URL, es imposible acceder a uno de otra empresa: la
     consulta simplemente no lo encuentra y devuelve 404, igual que si no
     existiera.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.db.models import F, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from decimal import Decimal, InvalidOperation

from accounts.decorators import puede_compartir_catalogo
from core.modulos import requiere_modulo
from tenants.models import Alcance, Empresa
from . import services as inventory_services
from .forms import CategoryForm, ProductForm
from .import_utils import aplicar_importacion, generar_plantilla, leer_archivo_importacion
from .models import Category, CargoAdicionalCompra, Product, ProductoEmpresa
from .tenant_utils import obtener_empresa_actual


def _resolver_empresas_a_compartir(request, alcance, empresas_seleccionadas):
    """Fase N (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md,
    sección 3): a qué empresas debe quedar disponible un producto/
    categoría según el `alcance` elegido — SIEMPRE validado en el
    backend, nunca confiando en qué mostró el formulario (sección 9,
    Seguridad, del plan). Si quien guarda no puede compartir catálogo
    (`puede_compartir_catalogo`), el resultado es siempre solo la
    empresa activa, sin importar qué se haya mandado por POST.
    """
    empresa_activa = request.empresa
    if not puede_compartir_catalogo(request):
        return [empresa_activa]

    if alcance == Alcance.TODAS:
        return list(Empresa.objects.all())
    if alcance == Alcance.SELECCIONADAS:
        # A diferencia del selector de empresa activa (que sí se limita
        # a empresas_accesibles del usuario), compartir un producto es
        # una decisión de catálogo de la Empresa Principal sobre TODO
        # el grupo — no depende de si este admin en particular tiene
        # también acceso de sesión (EmpresaAcceso) a esa sucursal.
        seleccionadas = list(empresas_seleccionadas)
        if empresa_activa not in seleccionadas:
            seleccionadas.append(empresa_activa)
        return seleccionadas
    return [empresa_activa]


def _guardar_cargos_adicionales_compra(request, producto):
    """Reemplaza los cargos adicionales de compra del producto a partir de
    los arrays `cargo_nombres[]` / `cargo_porcentajes[]` del formulario
    (mismo patrón de filas dinámicas que ya usa sales/views.py con
    `producto_ids[]`/`cantidades[]`). Se borran y se vuelven a crear en
    cada guardado: es una lista abierta sin identidad propia más allá de
    "pertenece a este producto", así que no hace falta conciliar altas/
    bajas/ediciones fila por fila.
    """
    nombres = request.POST.getlist('cargo_nombres[]')
    porcentajes = request.POST.getlist('cargo_porcentajes[]')

    producto.cargos_adicionales_compra.all().delete()
    nuevos = []
    for idx, nombre in enumerate(nombres):
        nombre = (nombre or '').strip()
        if not nombre:
            continue
        try:
            porcentaje = Decimal(porcentajes[idx].replace(',', '.')) if idx < len(porcentajes) and porcentajes[idx] else Decimal('0')
        except (InvalidOperation, IndexError):
            porcentaje = Decimal('0')
        nuevos.append(CargoAdicionalCompra(producto=producto, nombre=nombre, porcentaje=porcentaje))
    if nuevos:
        CargoAdicionalCompra.objects.bulk_create(nuevos)


# ===================== Productos =====================

@login_required
@requiere_modulo('inventario')
def product_list(request):
    """Lista de productos disponibles en la empresa actual.

    Incluye tanto los creados por esta empresa como los del catálogo
    maestro compartido que ya tienen `ProductoEmpresa` (p. ej. tras un
    traslado automático). El stock/precio se leen siempre de
    ProductoEmpresa. Editar/eliminar el maestro sigue siendo solo de la
    empresa creadora; archivar es por empresa.
    """
    empresa = obtener_empresa_actual(request)
    busqueda = request.GET.get('q', '').strip()
    categoria_id = request.GET.get('categoria', '').strip()
    solo_stock_bajo = request.GET.get('stock_bajo', '') == '1'
    ver_archivados = request.GET.get('archivados', '') == '1'
    color_variante = request.GET.get('color', '').strip()[:80]
    talla_variante = request.GET.get('talla', '').strip()[:80]
    variantes_sin_stock = request.GET.get('variantes_sin_stock') == '1'
    solo_variantes = request.GET.get('variantes') == '1'

    # Fuente de verdad de disponibilidad: ProductoEmpresa de esta empresa.
    disponibles_ids = ProductoEmpresa.objects.filter(empresa=empresa).values('producto_id')
    productos = Product.objects.select_related('categoria').filter(pk__in=disponibles_ids)
    platos_de_carta = ProductoEmpresa.objects.filter(
        empresa=empresa, plato_menu__isnull=False,
    ).values('producto_id')
    productos = productos.exclude(pk__in=platos_de_carta)

    # Archivar = desactivar el producto SOLO en esta empresa (ProductoEmpresa.activo).
    archivados_ids = ProductoEmpresa.objects.filter(
        empresa=empresa, activo=False,
    ).values('producto_id')
    if ver_archivados:
        productos = productos.filter(pk__in=archivados_ids)
    else:
        productos = productos.exclude(pk__in=archivados_ids)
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
    if solo_stock_bajo:
        productos = productos.filter(
            inventariable=True, disponibilidad__empresa=empresa,
            disponibilidad__stock__lte=F('disponibilidad__stock_minimo'),
        )

    if color_variante:
        productos = productos.filter(atributos_variante__color__iexact=color_variante)
    if talla_variante:
        productos = productos.filter(atributos_variante__talla__iexact=talla_variante)
    if solo_variantes or variantes_sin_stock:
        productos = productos.filter(producto_base__isnull=False)
    if variantes_sin_stock:
        productos = productos.filter(disponibilidad__empresa=empresa, disponibilidad__stock__lte=0)

    productos = productos.distinct().order_by('nombre')
    paginador = Paginator(productos, 25)
    pagina = paginador.get_page(request.GET.get('page'))

    from .models import ExistenciaBodega

    ubicaciones = {}
    ids_variantes = [p.pk for p in pagina.object_list if p.producto_base_id]
    for fila in ExistenciaBodega.objects.filter(
        empresa=empresa, producto_id__in=ids_variantes, stock__gt=0,
    ).select_related('bodega').order_by('bodega__nombre'):
        ubicaciones.setdefault(fila.producto_id, []).append(fila)
    # Fase N: stock/precio reales están en ProductoEmpresa.
    for p in pagina.object_list:
        p.ubicaciones_variante = ubicaciones.get(p.pk, ())
        pe = p.disponibilidad_en(empresa)
        p.stock_real = pe.stock
        p.stock_minimo_real = pe.stock_minimo
        p.precio_venta_real = pe.precio_venta
        p.precio_compra_real = pe.precio_compra
        p.stock_bajo_real = pe.stock <= pe.stock_minimo
        # Solo la empresa creadora edita/elimina el maestro.
        p.es_propio = (p.empresa_id == empresa.pk)

    # Categorías disponibles en esta empresa (propias + compartidas).
    from .models import CategoriaEmpresa
    categorias = Category.objects.filter(
        pk__in=CategoriaEmpresa.objects.filter(empresa=empresa, activo=True).values('categoria_id')
    ).order_by('nombre')

    contexto = {
        'productos': pagina,
        'categorias': categorias,
        'busqueda': busqueda,
        'categoria_id': categoria_id,
        'solo_stock_bajo': solo_stock_bajo,
        'ver_archivados': ver_archivados,
        'color_variante': color_variante,
        'talla_variante': talla_variante,
        'solo_variantes': solo_variantes,
        'variantes_sin_stock': variantes_sin_stock,
        'seccion_activa': 'inventario',
    }
    return render(request, 'inventory/product_list.html', contexto)


def _aplicar_visibilidad_tienda(empresa, producto_empresa, form):
    """Copia "Visible en tienda online" del formulario al `ProductoEmpresa`.

    Solo actúa si el módulo `tienda_online` está activo para la empresa: con
    el módulo apagado el interruptor ni se muestra en el formulario, y un
    POST sin ese campo no debe borrar una visibilidad ya configurada
    (desactivar el módulo no elimina configuraciones existentes)."""
    from core.modulos import empresa_tiene_modulo

    if empresa_tiene_modulo(empresa, 'tienda_online'):
        producto_empresa.visible_en_tienda = bool(form.cleaned_data.get('visible_en_tienda'))


def _contexto_variantes(form, empresa):
    from .models import UnidadMedida
    from .variantes import CARACTERISTICAS, MAX_VARIANTES, valores

    filas = []
    if form.instance.pk and not form.instance.producto_base_id:
        filas = [valores(p) for p in form.instance.variantes.filter(empresa=empresa).order_by('pk')]
    if form.is_bound:
        try:
            import json
            recibidas = json.loads(form.data.get('variantes_json', 'null'))
            if isinstance(recibidas, list) and all(isinstance(fila, dict) for fila in recibidas):
                filas = recibidas[:MAX_VARIANTES]
        except (ValueError, RecursionError):
            pass
    return {'filas': filas, 'caracteristicas': CARACTERISTICAS, 'limite': MAX_VARIANTES,
            'unidades': list(UnidadMedida.values)}


def _guardar_variantes_formulario(request, form, producto, empresa):
    from core.modulos import empresa_tiene_modulo
    from .variantes import guardar_variantes

    guardar_variantes(
        producto, empresa, form.cleaned_data.get('variantes', []), request.user,
        tienda_activa=empresa_tiene_modulo(empresa, 'tienda_online'),
    )


@login_required
@transaction.atomic
def product_create(request):
    """Crear un nuevo producto (queda asignado a la empresa actual como
    empresa creadora — Fase N: además puede compartirse con otras
    empresas según `alcance`, ver `_resolver_empresas_a_compartir`)."""
    from accounting.perfiles import guardar_perfil_producto, perfil_para_inventario, resolver_perfil

    empresa = obtener_empresa_actual(request)
    perfil_contable = perfil_para_inventario(request, empresa)
    empresas_disponibles = Empresa.objects.exclude(pk=empresa.pk)
    if request.method == 'POST':
        form = ProductForm(request.POST, request.FILES, empresa=empresa, empresas_disponibles=empresas_disponibles)
        perfil_valido = perfil_contable is None or not perfil_contable.is_bound or perfil_contable.is_valid()
        if form.is_valid() and perfil_valido:
            producto = form.save(commit=False)
            producto.empresa = empresa
            if puede_compartir_catalogo(request):
                producto.alcance = form.cleaned_data['alcance'] or Alcance.PROPIO
            else:
                producto.alcance = Alcance.PROPIO
            with transaction.atomic():
                if producto.categoria_id is None:
                    producto.categoria, _ = Category.obtener_o_crear(
                        empresa=empresa, nombre='Sin categoría',
                    )
                producto.save()
            _guardar_cargos_adicionales_compra(request, producto)

            empresas_destino = _resolver_empresas_a_compartir(
                request, producto.alcance, form.cleaned_data['empresas_seleccionadas'],
            )
            producto.compartir_con(empresas_destino)
            pe = producto.para_empresa(empresa)
            pe.stock = form.cleaned_data['stock']
            pe.stock_minimo = form.cleaned_data['stock_minimo']
            pe.precio_compra = form.cleaned_data['precio_compra']
            pe.precio_venta = form.cleaned_data['precio_venta']
            pe.precio_detal = form.cleaned_data['precio_detal']
            if 'precio_mayorista' in form.cleaned_data:
                pe.precio_mayorista = form.cleaned_data['precio_mayorista']
            pe.precio_personalizado = form.cleaned_data['precio_personalizado']
            pe.costo_promedio = form.cleaned_data['precio_compra']
            _aplicar_visibilidad_tienda(empresa, pe, form)
            pe.save()
            _guardar_variantes_formulario(request, form, producto, empresa)
            guardar_perfil_producto(perfil_contable, producto)

            if len(empresas_destino) > 1:
                messages.success(
                    request,
                    f'Producto creado y compartido con {len(empresas_destino)} empresas. '
                    'Ajusta el stock y precio de cada una desde "Inventario por empresa".',
                )
            else:
                messages.success(request, 'Producto creado correctamente.')
            return redirect('inventory:product_list')
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = ProductForm(empresa=empresa, empresas_disponibles=empresas_disponibles)
    from gastronomia.models import VersionReceta

    receta = VersionReceta.objects.filter(
        producto_empresa__empresa=empresa, producto_empresa__producto=producto,
    ).first()
    contexto = {
        'form': form,
        'receta_gastronomica': receta,
        'perfil_contable': perfil_contable,
        'perfil_efectivo': resolver_perfil(empresa, form.instance) if perfil_contable is not None else None,
        'titulo': 'Nuevo producto',
        'variantes_ui': _contexto_variantes(form, empresa),
        'seccion_activa': 'inventario',
        'cargos_adicionales_existentes': [],
        'puede_compartir_catalogo': puede_compartir_catalogo(request),
    }
    return render(request, 'inventory/product_form.html', contexto)


@login_required
@transaction.atomic
def product_update(request, pk):
    """Editar un producto existente (solo si pertenece a la empresa
    actual como empresa creadora — compartir/dejar de compartir el
    maestro sigue siendo exclusivo de quien lo creó; una empresa que
    solo lo tiene disponible por compartición ajusta su propio stock/
    precio desde "Inventario por empresa", no desde aquí)."""
    from accounting.perfiles import guardar_perfil_producto, perfil_para_inventario, resolver_perfil

    empresa = obtener_empresa_actual(request)
    productos = Product.objects.select_for_update() if request.method == 'POST' else Product.objects.all()
    producto = get_object_or_404(productos, pk=pk, empresa=empresa)
    perfil_contable = perfil_para_inventario(request, empresa, producto)
    empresas_disponibles = Empresa.objects.exclude(pk=empresa.pk)
    if request.method == 'POST':
        form = ProductForm(
            request.POST, request.FILES, instance=producto, empresa=empresa,
            empresas_disponibles=empresas_disponibles,
        )
        perfil_valido = perfil_contable is None or not perfil_contable.is_bound or perfil_contable.is_valid()
        if form.is_valid() and perfil_valido:
            producto = form.save(commit=False)
            if puede_compartir_catalogo(request):
                producto.alcance = form.cleaned_data['alcance'] or Alcance.PROPIO
            if producto.producto_base_id and 'unidad_medida' in producto.atributos_variante:
                producto.atributos_variante['unidad_medida'] = producto.unidad_medida
            producto.save()
            _guardar_cargos_adicionales_compra(request, producto)

            empresas_destino = _resolver_empresas_a_compartir(
                request, producto.alcance, form.cleaned_data['empresas_seleccionadas'],
            )
            producto.compartir_con(empresas_destino)
            pe = producto.para_empresa(empresa)
            stock_previo = pe.stock
            pe.stock = form.cleaned_data['stock']
            pe.stock_minimo = form.cleaned_data['stock_minimo']
            pe.precio_compra = form.cleaned_data['precio_compra']
            pe.precio_venta = form.cleaned_data['precio_venta']
            pe.precio_detal = form.cleaned_data['precio_detal']
            if 'precio_mayorista' in form.cleaned_data:
                pe.precio_mayorista = form.cleaned_data['precio_mayorista']
            pe.precio_personalizado = form.cleaned_data['precio_personalizado']
            _aplicar_visibilidad_tienda(empresa, pe, form)
            pe.save()
            # Un cambio de stock hecho desde el formulario también queda en el
            # historial (para cambios controlados usa Ajustes de inventario).
            inventory_services.registrar_movimiento_pe(
                pe, pe.stock - stock_previo, 'producto', usuario=request.user,
                detalle='Stock modificado desde la edición del producto',
            )

            _guardar_variantes_formulario(request, form, producto, empresa)
            guardar_perfil_producto(perfil_contable, producto)
            messages.success(request, 'Producto actualizado correctamente.')
            return redirect('inventory:product_list')
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = ProductForm(instance=producto, empresa=empresa, empresas_disponibles=empresas_disponibles)
    contexto = {
        'form': form,
        'perfil_contable': perfil_contable,
        'perfil_efectivo': resolver_perfil(empresa, form.instance) if perfil_contable is not None else None,
        'variantes_ui': _contexto_variantes(form, empresa),
        'titulo': f'Editar producto: {producto.nombre}',
        'seccion_activa': 'inventario',
        'cargos_adicionales_existentes': list(
            producto.cargos_adicionales_compra.values('nombre', 'porcentaje')
        ),
        'puede_compartir_catalogo': puede_compartir_catalogo(request),
    }
    return render(request, 'inventory/product_form.html', contexto)


@login_required
def product_delete(request, pk):
    """Eliminar un producto (solo si pertenece a la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    producto = get_object_or_404(Product, pk=pk, empresa=empresa)
    if request.method == 'POST':
        try:
            producto.delete()
        except ProtectedError as exc:
            # El producto ya tiene historial (ventas, cotizaciones, conteos,
            # pedidos online, compras, traslados...). Django lo protege con
            # on_delete=PROTECT para no dejar documentos sin su producto, así
            # que en vez de romper la página se explica el motivo al usuario.
            conteo = {}
            for obj in exc.protected_objects:
                nombre = obj._meta.verbose_name_plural
                conteo[str(nombre)] = conteo.get(str(nombre), 0) + 1
            detalle = ', '.join(f'{n} ({c})' for n, c in conteo.items())
            messages.error(
                request,
                f'No se puede eliminar "{producto.nombre}" porque ya tiene '
                f'movimientos o documentos asociados: {detalle}. '
                'Se conserva para mantener el historial. Puedes archivarlo '
                'para que deje de aparecer en inventario, ventas y compras.'
            )
            return redirect('inventory:product_list')
        messages.success(request, 'Producto eliminado correctamente.')
        return redirect('inventory:product_list')
    contexto = {'producto': producto, 'seccion_activa': 'inventario'}
    return render(request, 'inventory/product_confirm_delete.html', contexto)


@login_required
def product_toggle_activo(request, pk):
    """Archiva o restaura un producto en la empresa actual (solo POST).

    No borra nada: cambia `ProductoEmpresa.activo`. Funciona tanto para
    productos propios como para los del catálogo maestro compartido
    (traslados, compartición). El historial queda intacto.
    """
    empresa = obtener_empresa_actual(request)
    # Debe estar disponible en esta empresa (propia o compartida).
    pe = get_object_or_404(ProductoEmpresa, producto_id=pk, empresa=empresa)
    producto = pe.producto
    if request.method != 'POST':
        return redirect('inventory:product_list')
    if pe.activo:
        from gastronomia.models import DescuentoPorReceta

        if DescuentoPorReceta.objects.filter(producto_empresa=pe).exists():
            messages.warning(request, 'Cambia el descuento a Producto directo antes de archivar un producto que consume por receta.')
            return redirect('inventory:product_list')
    pe.activo = not pe.activo
    pe.save(update_fields=['activo'])
    if pe.activo:
        messages.success(request, f'Producto "{producto.nombre}" restaurado.')
        return redirect(f"{reverse('inventory:product_list')}?archivados=1")
    messages.success(
        request,
        f'Producto "{producto.nombre}" archivado. Ya no aparece en inventario, ventas ni compras; '
        'puedes restaurarlo desde "Ver archivados".'
    )
    return redirect('inventory:product_list')


# ===================== Categorías =====================

@login_required
def category_list(request):
    """Lista de categorías (solo de la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    categorias = Category.objects.filter(empresa=empresa)
    paginador = Paginator(categorias, 25)
    pagina = paginador.get_page(request.GET.get('page'))
    contexto = {'categorias': pagina, 'seccion_activa': 'inventario'}
    return render(request, 'inventory/category_list.html', contexto)


@login_required
def category_create(request):
    """Crear una nueva categoría (queda asignada a la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    if request.method == 'POST':
        form = CategoryForm(request.POST, empresa=empresa)
        if form.is_valid():
            categoria = form.save(commit=False)
            categoria.empresa = empresa
            categoria.save()
            messages.success(request, 'Categoría creada correctamente.')
            return redirect('inventory:category_list')
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = CategoryForm(empresa=empresa)
    contexto = {'form': form, 'titulo': 'Nueva categoría', 'seccion_activa': 'inventario'}
    return render(request, 'inventory/category_form.html', contexto)


@login_required
def category_update(request, pk):
    """Editar una categoría existente (solo si pertenece a la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    categoria = get_object_or_404(Category, pk=pk, empresa=empresa)
    if request.method == 'POST':
        form = CategoryForm(request.POST, instance=categoria, empresa=empresa)
        if form.is_valid():
            form.save()
            messages.success(request, 'Categoría actualizada correctamente.')
            return redirect('inventory:category_list')
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = CategoryForm(instance=categoria, empresa=empresa)
    contexto = {
        'form': form,
        'titulo': f'Editar categoría: {categoria.nombre}',
        'seccion_activa': 'inventario',
    }
    return render(request, 'inventory/category_form.html', contexto)


@login_required
def category_delete(request, pk):
    """Eliminar una categoría (solo si pertenece a la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    categoria = get_object_or_404(Category, pk=pk, empresa=empresa)
    if request.method == 'POST':
        if categoria.productos.exists():
            messages.error(request, 'No se puede eliminar: la categoría tiene productos asociados.')
            return redirect('inventory:category_list')
        categoria.delete()
        messages.success(request, 'Categoría eliminada correctamente.')
        return redirect('inventory:category_list')
    contexto = {'categoria': categoria, 'seccion_activa': 'inventario'}
    return render(request, 'inventory/category_confirm_delete.html', contexto)


# ===================== Importación masiva desde Excel =====================

MAX_TAMANO_ARCHIVO_MB = 5


@login_required
def product_import_template(request):
    """Descarga la plantilla .xlsx con las columnas esperadas y una fila
    de ejemplo (Cambio 1: "descargar plantilla Excel")."""
    libro = generar_plantilla()
    respuesta = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    respuesta['Content-Disposition'] = 'attachment; filename="plantilla_importar_productos.xlsx"'
    libro.save(respuesta)
    return respuesta


@login_required
def product_import(request):
    """Importación masiva de productos desde un archivo .xlsx.

    GET: muestra el formulario de carga.
    POST: valida el archivo completo (columnas, tipos de dato, duplicados
    dentro del propio archivo) sin tocar la base de datos; si hay algún
    error, se muestra la lista completa (con el número de fila de cada
    uno) y no se importa nada. Si todo es válido, se crean/actualizan los
    productos dentro de una transacción y se muestra un resumen.
    """
    empresa = obtener_empresa_actual(request)
    resultado = None
    resumen = None

    if request.method == 'POST':
        if empresa is None:
            # Guarda de integridad multiempresa: sin esto, `aplicar_importacion`
            # terminaría intentando crear productos/categorías con
            # empresa_id=NULL, lo que la base de datos rechaza (Category y
            # Product ya no aceptan ese campo vacío desde la Entrega 1 del
            # plan multiempresa). Se corta acá, con un mensaje claro, antes
            # de siquiera leer el archivo.
            messages.error(
                request,
                'No se pudo determinar la empresa actual: no hay ninguna Empresa '
                'configurada en el sistema. Contacta al administrador antes de importar.',
            )
            return render(request, 'inventory/product_import.html', {
                'resultado': None, 'resumen': None,
                'max_tamano_mb': MAX_TAMANO_ARCHIVO_MB, 'seccion_activa': 'inventario',
            })

        archivo = request.FILES.get('archivo')
        if not archivo:
            messages.error(request, 'Selecciona un archivo .xlsx para importar.')
        elif not archivo.name.lower().endswith('.xlsx'):
            messages.error(request, 'El archivo debe tener extensión .xlsx (Excel).')
        elif archivo.size > MAX_TAMANO_ARCHIVO_MB * 1024 * 1024:
            messages.error(request, f'El archivo supera el máximo de {MAX_TAMANO_ARCHIVO_MB} MB.')
        else:
            resultado = leer_archivo_importacion(archivo)
            if not resultado.error_encabezados and not resultado.errores and resultado.filas:
                try:
                    resumen = aplicar_importacion(resultado.filas, empresa, usuario=request.user)
                except (ValueError, IntegrityError) as exc:
                    # Red de seguridad: si por cualquier motivo no anticipado
                    # la base de datos rechaza una fila (ej. una restricción
                    # que esta validación no cubrió), no se muestra un error
                    # crudo de servidor — se informa y no queda nada a medias
                    # gracias a que aplicar_importacion corre en una
                    # transacción atómica (todo se revierte).
                    messages.error(request, f'No se pudo completar la importación: {exc}')
                    resultado = None
                else:
                    messages.success(
                        request,
                        f'Importación completada: {resumen["creados"]} producto(s) creado(s), '
                        f'{resumen["actualizados"]} actualizado(s)'
                        + (f', {resumen["categorias_creadas"]} categoría(s) nueva(s).' if resumen['categorias_creadas'] else '.'),
                    )
                    resultado = None  # ya no hay nada pendiente de mostrar como "errores"
            elif not resultado.error_encabezados and not resultado.errores and not resultado.filas:
                messages.warning(request, 'El archivo no tiene ninguna fila con datos para importar.')

    contexto = {
        'resultado': resultado,
        'resumen': resumen,
        'max_tamano_mb': MAX_TAMANO_ARCHIVO_MB,
        'seccion_activa': 'inventario',
    }
    return render(request, 'inventory/product_import.html', contexto)
