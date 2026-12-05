"""
Vistas de la app purchases (Compras).

Incluye:
- Listado de compras con búsqueda, filtros y paginación (`purchase_list`).
- Creación de compra con ítems dinámicos, y edición de compras en
  BORRADOR reutilizando la misma vista (`purchase_create`).
- Anulación de una compra en BORRADOR (`purchase_borrador_anular`) —
  segura porque un borrador nunca tocó inventario ni caja.
- Detalle de una compra ya guardada.
- Endpoints JSON para autocompletado de proveedor y producto (propios
  de esta app: no se reutiliza `sales.views.product_search` a
  propósito, para que `purchases` no dependa de `sales` — ver
  discusión de arquitectura de la Fase 1).

Mismo patrón multiempresa que el resto del proyecto: cada vista
resuelve la empresa actual con `purchases.tenant_utils.obtener_empresa_actual`,
filtra por esa empresa y busca la compra a ver ya filtrada
(`get_object_or_404(Compra, pk=pk, empresa=empresa)`).
"""

import json
import uuid
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from random import randint

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_safe

from accounts.decorators import puede_compartir_catalogo, role_required
from activos.models import Categoria
from activos.services import validar_responsable
from cashregister import services as cashregister_services
from company.openai_config import CifradoNoDisponible, configuracion_ia, credencial_openai
from core.modulos import requiere_modulo
from inventory.cantidades import cantidad_decimal, cantidad_json
from inventory.models import Category, Product, ProductoEmpresa, TipoIVA
from providers.models import Proveedor

from . import services as purchases_services
from .forms import CompraForm, ProductoRapidoForm
from .models import AdjuntoCompra, Compra, CompraReparto, ItemCompra
from .tenant_utils import obtener_empresa_actual
from .views_facturas import (
    buscar_escaneo, datos_escaneo, datos_fila_ocr, registrar_revision, revisar_lineas,
)

# Roles que pueden gestionar compras (mismos que ya reservó
# providers/views.py como ROLES_COMPRAS para este propósito).
ROLES_COMPRAS = ('admin', 'vendedor', 'compras')


def _to_decimal(valor, por_defecto='0'):
    """Convierte un valor a Decimal de forma segura (igual que
    `sales.views._to_decimal`)."""
    try:
        return Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(por_defecto)


# ===================== Endpoints JSON (autocomplete) =====================

@login_required
def provider_search(request):
    """Búsqueda de proveedores para autocompletado (JSON), solo
    proveedores activos de la empresa actual."""
    empresa = obtener_empresa_actual(request)
    q = request.GET.get('q', '').strip()
    proveedores = Proveedor.objects.filter(empresa=empresa, estado=Proveedor.Estado.ACTIVO)
    if q:
        proveedores = proveedores.filter(
            Q(razon_social__icontains=q)
            | Q(nombre_comercial__icontains=q)
            | Q(nit__icontains=q)
            | Q(telefono__icontains=q)
        )
    proveedores = proveedores.order_by('razon_social')[:15]
    data = [
        {
            'id': p.id,
            'nombre': p.nombre_comercial or p.razon_social,
            'documento': p.nit,
            'telefono': p.telefono,
            'ciudad': p.ciudad,
            'condicion_pago_dias': p.condicion_pago_dias,
            'cupo_credito': str(p.cupo_credito),
        }
        for p in proveedores
    ]
    return JsonResponse({'resultados': data})


@login_required
def product_search(request):
    """Busca productos propios con su inventario en la empresa activa."""
    empresa = obtener_empresa_actual(request)
    q = request.GET.get('q', '').strip()
    productos = Product.objects.filter(empresa=empresa).exclude(
        pk__in=ProductoEmpresa.objects.filter(empresa=empresa, activo=False).values('producto_id')
    )
    ids = request.GET.get('ids', '').split(',')[:100]
    if request.GET.get('ids'):
        ids = [int(pk) for pk in ids if pk.isascii() and pk.isdecimal() and len(pk) <= 18]
        productos = productos.filter(pk__in=ids)
    if request.GET.get('codigo_barras_exacto') == '1':
        productos = productos.filter(codigo_barras__iexact=q) if q else productos.none()
    elif q:
        productos = productos.filter(
            Q(nombre__icontains=q)
            | Q(codigo__icontains=q)
            | Q(codigo_barras__icontains=q)
            | Q(marca__icontains=q)
            | Q(modelo__icontains=q)
        )
    productos = productos.order_by(Lower('nombre'), 'pk')
    pagina = None
    if 'page' in request.GET:
        pagina = Paginator(productos, 30).get_page(request.GET.get('page'))
        productos = list(pagina.object_list)
    else:
        productos = list(productos[:100 if request.GET.get('ids') else 15])
    existencias = {
        fila.producto_id: fila
        for fila in ProductoEmpresa.objects.filter(empresa=empresa, producto__in=productos)
    }
    data = []
    for producto in productos:
        inventario = existencias.get(producto.pk)
        data.append(_producto_resultado(producto, inventario))
    respuesta = {'resultados': data}
    if pagina is not None:
        respuesta['pagina_siguiente'] = pagina.next_page_number() if pagina.has_next() else None
    return JsonResponse(respuesta)


def _producto_resultado(producto, inventario):
    return {
        'id': producto.pk,
        'nombre': producto.nombre,
        'codigo': producto.codigo,
        'precio_compra': format(inventario.precio_compra, '.2f') if inventario else '0.00',
        'stock': cantidad_json(inventario.stock) if inventario else 0,
        'unidad_medida': producto.unidad_medida,
        'inventariable': producto.inventariable,
        'costo_promedio': format(inventario.costo_promedio, '.2f') if inventario else '0.00',
        'iva_compra': str(producto.impuesto_compra_porcentaje if producto.tipo_iva_compra == TipoIVA.GRAVADO else 0),
        'otro_impuesto': str(producto.impoconsumo_compra_porcentaje if producto.aplica_impoconsumo_compra else 0),
    }


def _guardar_producto_con_codigo_automatico(producto):
    for _ in range(30):
        producto.codigo = str(randint(100000, 999999))
        try:
            with transaction.atomic():
                producto.save(force_insert=True)
            return True
        except IntegrityError:
            if not Product.objects.filter(empresa=producto.empresa, codigo=producto.codigo).exists():
                raise
    return False


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
@require_POST
def producto_rapido(request):
    empresa = obtener_empresa_actual(request)
    form = ProductoRapidoForm(request.POST, empresa=empresa)
    if not form.is_valid():
        return JsonResponse({'errores': form.errors}, status=400)

    producto = form.save(commit=False)
    producto.empresa = empresa
    codigo_manual = bool(producto.codigo)
    try:
        with transaction.atomic():
            if producto.categoria_id is None:
                producto.categoria, _ = Category.obtener_o_crear(
                    empresa=empresa, nombre='Sin categoría',
                )
            if codigo_manual:
                producto.save()
            elif not _guardar_producto_con_codigo_automatico(producto):
                transaction.set_rollback(True)
                return JsonResponse({'errores': {'codigo': [
                    'No se pudo generar un código disponible. Intenta nuevamente o escribe uno.',
                ]}}, status=409)
            producto.categoria.asegurar_disponible_en(empresa)
            inventario = producto.para_empresa(empresa)
            inventario.precio_venta = form.cleaned_data['precio_venta']
            inventario.save(update_fields=['precio_venta'])
    except IntegrityError:
        if not codigo_manual or not Product.objects.filter(empresa=empresa, codigo=producto.codigo).exists():
            raise
        return JsonResponse({'errores': {'codigo': ['Ya existe un producto con este código.']}}, status=409)

    return JsonResponse({'producto': _producto_resultado(producto, inventario)}, status=201)


# ===================== CRUD Compras =====================

def _guardar_repartos(request, compra, empresa):
    """Guarda el reparto a sucursales que llegó en el POST (`reparto_producto`,
    `reparto_sucursal`, `reparto_cantidad`) como `CompraReparto`, validado
    en backend: solo el admin de la empresa principal puede repartir, la
    sucursal debe ser de `empresa`, el producto debe estar en la compra y
    habilitado en la sucursal, y lo repartido nunca supera lo comprado.
    Reemplaza el reparto anterior (igual que los ítems al editar un
    borrador). Si quien guarda no puede repartir y no mandó nada, no toca
    el reparto existente. Lanza `ValueError` (la vista hace rollback)."""
    productos = request.POST.getlist('reparto_producto')
    sucursales_post = request.POST.getlist('reparto_sucursal')
    cantidades = request.POST.getlist('reparto_cantidad')
    filas = [
        (p.strip(), s.strip(), c.strip())
        for p, s, c in zip(productos, sucursales_post, cantidades)
        if p.strip() or s.strip() or c.strip()
    ]
    if not puede_compartir_catalogo(request):
        if filas:
            raise ValueError('Solo el administrador de la empresa principal puede repartir una compra a sucursales.')
        return

    compra.repartos.all().delete()
    if not filas:
        return

    sucursales = {str(suc.pk): suc for suc in empresa.sucursales.all()}
    comprado = {}
    for item in compra.items.select_related('producto'):
        comprado[item.producto_id] = comprado.get(item.producto_id, 0) + item.cantidad

    unidades = dict(compra.items.values_list('producto_id', 'producto__unidad_medida'))
    acumulado = {}      # producto_id -> total repartido
    por_destino = {}    # (producto_id, sucursal_id) -> cantidad
    for prod_raw, suc_raw, cant_raw in filas:
        try:
            producto_id = int(prod_raw)
            cantidad = cantidad_decimal(cant_raw, unidades.get(producto_id, 'UND'))
        except ValueError:
            raise ValueError('Reparto incompleto: indica producto, sucursal y cantidad en cada fila.')
        sucursal = sucursales.get(suc_raw)
        if sucursal is None:
            raise ValueError('Reparto inválido: elige una sucursal de tu empresa.')
        if cantidad <= 0:
            raise ValueError('La cantidad de cada reparto debe ser mayor que cero.')
        if producto_id not in comprado:
            raise ValueError('Solo puedes repartir productos que estén en la compra.')
        acumulado[producto_id] = acumulado.get(producto_id, 0) + cantidad
        if acumulado[producto_id] > comprado[producto_id]:
            nombre = Product.objects.get(pk=producto_id).nombre
            raise ValueError(
                f'El reparto de "{nombre}" ({acumulado[producto_id]}) supera la cantidad comprada ({comprado[producto_id]}).'
            )
        if not ProductoEmpresa.objects.filter(producto_id=producto_id, empresa=sucursal).exists():
            nombre = Product.objects.get(pk=producto_id).nombre
            raise ValueError(
                f'"{nombre}" no está habilitado en {sucursal}. Compártelo con esa sucursal '
                '(Inventario → editar producto) antes de repartirlo.'
            )
        clave = (producto_id, sucursal.pk)
        por_destino[clave] = por_destino.get(clave, 0) + cantidad

    for (producto_id, sucursal_id), cantidad in por_destino.items():
        CompraReparto.objects.create(
            compra=compra, producto_id=producto_id, empresa_destino_id=sucursal_id, cantidad=cantidad,
        )



@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
def purchase_create(request, pk=None):
    """Crear una nueva compra, o editar una que sigue en BORRADOR
    (mismo formulario y misma vista: si se recibe `pk`, se carga esa
    compra en lugar de crear una nueva).

    Solo se puede editar mientras está en BORRADOR — una vez
    CONFIRMADA ya movió inventario y caja (o generó una cuenta por
    pagar), así que "editarla" dejaría de ser una edición simple y
    pasaría a requerir lógica de reversa (fuera de alcance de esta
    corrección, igual que anular una compra confirmada).

    A diferencia de `sale_create`, aquí SÍ se puede guardar sin caja
    abierta: una compra a crédito no necesita caja, y una de contado
    puede empezar a armarse en borrador y confirmarse después, cuando
    haya una caja abierta. La caja solo se exige en el momento de
    **confirmar** (no de crear/editar) una compra de contado — ver
    `purchases.services.confirmar_compra`.
    """
    empresa = obtener_empresa_actual(request)
    compra_existente = None
    if pk is not None:
        compra_existente = get_object_or_404(
            Compra, pk=pk, empresa=empresa, estado=Compra.Estado.BORRADOR,
        )

    costos_con_iva = compra_existente is None or compra_existente.costos_incluyen_iva
    if request.method == 'POST':
        modo_iva = request.POST.get('costos_incluyen_iva')
        if compra_existente is None:
            costos_con_iva = modo_iva == '1'
        form = CompraForm(request.POST, request.FILES, instance=compra_existente, empresa=empresa)
        escaneo = buscar_escaneo(request, empresa, compra_existente)
        accion = request.POST.get('accion', 'confirmar')  # 'borrador' o 'confirmar'

        producto_ids = request.POST.getlist('producto_id')
        indices_ocr = request.POST.getlist('ocr_indice')
        verificados_ocr = set(request.POST.getlist('ocr_verificado'))
        cantidades = request.POST.getlist('cantidad')
        costos = request.POST.getlist('costo_unitario')
        descuentos = request.POST.getlist('descuento_item')
        tasas_iva = request.POST.getlist('iva_item')
        tasas_otro = request.POST.getlist('otro_impuesto_item')
        destinos_activo = request.POST.getlist('activo_item')
        campos_activo = ('categoria_activo', 'serie_activo', 'ubicacion_activo', 'responsable_activo')
        datos_activos = {campo: request.POST.getlist(campo) for campo in campos_activo}

        def datos_de_activo(idx):
            return {campo: valores[idx].strip() if idx < len(valores) else ''
                    for campo, valores in datos_activos.items()}

        if not producto_ids:
            messages.error(request, 'Debes agregar al menos un producto a la compra.')
        elif form.is_valid():
            try:
                with transaction.atomic():
                    if compra_existente is None and modo_iva not in (None, '0', '1'):
                        raise ValueError('Selecciona si el precio incluye IVA.')
                    referencia = form.cleaned_data['referencia_compra']
                    if compra_existente is None and referencia:
                        type(empresa).objects.select_for_update().get(pk=empresa.pk)
                        anterior = Compra.objects.filter(empresa=empresa, referencia_operacion=referencia).first()
                        if anterior:
                            if anterior.creado_por_id != request.user.pk:
                                raise ValueError('La referencia de compra ya fue utilizada.')
                            return redirect('purchases:purchase_detail', pk=anterior.pk)
                    if compra_existente is not None and not Compra.objects.select_for_update().filter(
                        pk=pk, empresa=empresa, estado=Compra.Estado.BORRADOR,
                    ).exists():
                        raise ValueError('La compra ya no está en borrador.')
                    escaneo = buscar_escaneo(request, empresa, compra_existente, bloquear=True)
                    lineas_ocr = revisar_lineas(request, escaneo, producto_ids, accion != 'borrador')
                    compra = form.save(commit=False)
                    compra.empresa = empresa
                    if compra_existente is None:
                        compra.creado_por = request.user
                        compra.referencia_operacion = referencia
                    compra.estado = Compra.Estado.BORRADOR
                    compra.descuento_valor = Decimal('0')
                    if compra_existente is None:
                        compra.costos_incluyen_iva = modo_iva == '1'
                    compra.save()

                    # Edición: se reemplazan los ítems por los que llegaron
                    # en este POST (más simple y menos propenso a errores
                    # que intentar "diferenciar" fila por fila).
                    if compra_existente is not None:
                        compra.items.all().delete()

                    revision = []
                    for idx, prod_id in enumerate(producto_ids):
                        metadatos = None
                        if idx in lineas_ocr:
                            indice, verificado = lineas_ocr[idx]
                            metadatos = datos_fila_ocr(escaneo, indice, verificado)
                            if not prod_id:
                                revision.append({
                                    **metadatos, 'posicion': idx,
                                    'cantidad': cantidades[idx] if idx < len(cantidades) else '',
                                    'costo_unitario': costos[idx] if idx < len(costos) else '',
                                    'descuento': descuentos[idx] if idx < len(descuentos) else '',
                                    'iva_compra': tasas_iva[idx] if idx < len(tasas_iva) else '',
                                })
                        if not prod_id:
                            continue
                        # Filtrado por empresa: evita que se pueda armar una
                        # compra con un producto de otra empresa aunque se
                        # manipule el `producto_id` enviado en el formulario.
                        producto = get_object_or_404(
                            Product.objects.filter(empresa=empresa).exclude(
                                pk__in=ProductoEmpresa.objects.filter(empresa=empresa, activo=False).values('producto_id')
                            ), pk=prod_id,
                        )
                        cantidad = cantidad_decimal(
                            cantidades[idx] if idx < len(cantidades) else 0, producto.unidad_medida,
                        )
                        if cantidad <= 0:
                            if metadatos:
                                raise ValueError(f'Revisa la cantidad de {producto.nombre}.')
                            continue
                        if metadatos and (idx >= len(costos) or not costos[idx]):
                            raise ValueError(f'Indica el costo unitario de {producto.nombre}.')

                        if idx < len(costos):
                            costo = _to_decimal(costos[idx])
                        else:
                            costo = ProductoEmpresa.objects.filter(
                                empresa=empresa, producto=producto,
                            ).values_list('precio_compra', flat=True).first() or Decimal('0')
                        desc = _to_decimal(descuentos[idx]) if idx < len(descuentos) else Decimal('0')
                        try:
                            iva = Decimal(tasas_iva[idx]) if idx < len(tasas_iva) and tasas_iva[idx] else None
                            otro = Decimal(tasas_otro[idx]) if idx < len(tasas_otro) and tasas_otro[idx] else Decimal('0')
                            if any(not tasa.is_finite() or not 0 <= tasa <= 100 or tasa != tasa.quantize(Decimal('0.01'))
                                   for tasa in (iva, otro) if tasa is not None):
                                raise ValueError
                        except (InvalidOperation, ValueError):
                            raise ValueError(f'Revisa las tasas de impuesto de {producto.nombre}.') from None

                        factor = compra.factor_iva
                        if compra_existente is None and modo_iva is not None:
                            if idx >= len(tasas_iva):
                                iva = (producto.impuesto_compra_porcentaje
                                       if producto.tipo_iva_compra == TipoIVA.GRAVADO else Decimal('0'))
                            if idx >= len(tasas_otro) and producto.aplica_impoconsumo_compra:
                                otro = producto.impoconsumo_compra_porcentaje
                            tasa = iva if iva is not None else compra.iva_porcentaje
                            factor = 1 + (tasa + otro) / 100
                        if idx >= len(costos) and compra.costos_incluyen_iva:
                            costo = (costo * factor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

                        if (
                            not costo.is_finite() or not desc.is_finite() or costo < 0 or not 0 <= desc <= costo * cantidad
                        ):
                            raise ValueError(f'Revisa el costo y el descuento de {producto.nombre}.')

                        destino = destinos_activo[idx] if idx < len(destinos_activo) else '0'
                        opciones = {}
                        if destino == '1':
                            activo = datos_de_activo(idx)
                            categoria = Categoria.objects.filter(empresa=empresa, pk=(
                                activo['categoria_activo'] if activo['categoria_activo'].isdigit() else None
                            )).first()
                            if not categoria or cantidad != 1:
                                raise ValueError('Selecciona una categoría y usa una unidad por línea de activo fijo.')
                            serie = activo['serie_activo'].upper()
                            ubicacion = activo['ubicacion_activo']
                            if len(serie) > 100 or len(ubicacion) > 150:
                                raise ValueError('La serie debe tener hasta 100 caracteres y la ubicación hasta 150.')
                            responsable = None
                            if activo['responsable_activo']:
                                responsable = get_user_model().objects.filter(username=activo['responsable_activo']).first()
                                if not responsable:
                                    raise ValueError('El usuario responsable no existe.')
                                validar_responsable(empresa, responsable)
                            opciones = dict(categoria_activo=categoria, serie_activo=serie,
                                            ubicacion_activo=ubicacion, responsable_activo=responsable)
                        item = ItemCompra.objects.create(
                            compra=compra,
                            confianza_ocr=metadatos['confianza_ocr'] if metadatos else None,
                            producto=producto,
                            cantidad=cantidad,
                            costo_unitario=costo,
                            descuento=desc,
                            iva_porcentaje=iva, otro_impuesto_porcentaje=otro,
                            es_activo_fijo=destino == '1', es_gasto=destino == '2', **opciones,
                        )
                        if metadatos:
                            revision.append({
                                **metadatos, 'posicion': idx, 'item_id': item.pk, 'producto_id': producto.pk,
                                'cantidad': str(cantidad), 'costo_unitario': str(costo),
                                'descuento': str(desc), 'iva_compra': str(iva) if iva is not None else '',
                                'otro_impuesto': str(otro),
                            })

                    compra.recalcular()
                    _guardar_repartos(request, compra, empresa)

                    if accion == 'borrador':
                        purchases_services.guardar_borrador(compra)
                        messages.success(request, f'Compra {compra.numero} guardada como borrador.')
                    else:
                        sesion_caja = None
                        if compra.forma_pago == Compra.FormaPago.CONTADO and not compra.paga_con_cuenta:
                            sesion_caja = cashregister_services.caja_abierta_de(request.user, empresa)
                            if sesion_caja is None:
                                raise ValueError(
                                    'Debes abrir una caja antes de confirmar una compra de contado. '
                                    'Puedes guardarla como borrador y confirmarla luego.'
                                )
                        purchases_services.confirmar_compra(compra, sesion_caja=sesion_caja, usuario=request.user)
                        messages.success(request, f'Compra {compra.numero} confirmada correctamente.')
                        n_traslados = compra.transferencias.count()
                        if n_traslados:
                            messages.info(
                                request,
                                f'Se enviaron {n_traslados} traslado(s) pendientes a tus sucursales; '
                                'el stock entra a cada una cuando confirme la recepción.',
                            )
                    if escaneo:
                        registrar_revision(request, escaneo, compra, revision)
                    archivo = form.cleaned_data['adjunto']
                    if archivo:
                        AdjuntoCompra.objects.create(
                            compra=compra, archivo=archivo, subido_por=request.user,
                            tipo=AdjuntoCompra.Tipo.PDF if archivo.name.lower().endswith('.pdf') else AdjuntoCompra.Tipo.IMAGEN,
                        )

                if compra.estado == Compra.Estado.CONFIRMADA:
                    detalle = reverse('purchases:purchase_detail', kwargs={'pk': compra.pk})
                    return redirect(f'{detalle}?comprobante=1')
                return redirect('purchases:purchase_detail', pk=compra.pk)
            except ValueError as e:
                messages.error(request, str(e))
        else:
            messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = CompraForm(instance=compra_existente, empresa=empresa)
        escaneo = buscar_escaneo(request, empresa, compra_existente)

    # Datos iniciales para hidratar el carrito y el proveedor seleccionado
    # en el JS cuando se está editando un borrador (en creación, van vacíos).
    items_iniciales = []
    proveedor_inicial = None
    proveedor_elegido = compra_existente.proveedor if compra_existente is not None else None
    if request.method == 'POST' and producto_ids:
        ids = {int(pk) for pk in producto_ids if pk.isascii() and pk.isdigit() and len(pk) < 19}
        productos = Product.objects.filter(empresa=empresa, pk__in=ids).in_bulk()
        por_id = {str(pk): producto for pk, producto in productos.items()}
        indices_validos = {str(i) for i in range(len(escaneo.extraccion['productos']))} if escaneo else set()
        for idx, pk in enumerate(producto_ids):
            producto = por_id.get(pk)
            metadatos = {}
            if escaneo and idx < len(indices_ocr):
                indice = indices_ocr[idx]
                if indice in indices_validos:
                    metadatos = datos_fila_ocr(escaneo, int(indice), indice in verificados_ocr)
            if not producto and not metadatos:
                continue
            datos_producto = _producto_resultado(producto, None) if producto else {}
            usa_tarifas_producto = compra_existente is None and modo_iva is not None
            items_iniciales.append({
                **datos_producto, **metadatos,
                'cantidad': cantidades[idx] if idx < len(cantidades) else '1',
                'costo_unitario': costos[idx] if idx < len(costos) else '0',
                'descuento': descuentos[idx] if idx < len(descuentos) else '0',
                'iva_compra': tasas_iva[idx] if idx < len(tasas_iva) else (
                    datos_producto.get('iva_compra', '') if usa_tarifas_producto else ''
                ),
                'otro_impuesto': tasas_otro[idx] if idx < len(tasas_otro) else (
                    datos_producto.get('otro_impuesto', '0') if usa_tarifas_producto else '0'
                ),
                'es_activo_fijo': idx < len(destinos_activo) and destinos_activo[idx] == '1',
                'es_gasto': idx < len(destinos_activo) and destinos_activo[idx] == '2',
                **datos_de_activo(idx),
                'imagen': producto.imagen.url if producto and producto.imagen else None,
            })
        proveedor_id = request.POST.get('proveedor', '')
        if proveedor_id.isascii() and proveedor_id.isdigit() and len(proveedor_id) < 19:
            proveedor_elegido = Proveedor.objects.filter(empresa=empresa, pk=proveedor_id).first()
    elif compra_existente is not None:
        revision = escaneo.revisiones[-1]['productos'] if escaneo and escaneo.revisiones else []
        revisados = {fila['item_id']: fila for fila in revision if 'item_id' in fila}
        for item in compra_existente.items.select_related('producto', 'responsable_activo').order_by('pk'):
            items_iniciales.append({
                **revisados.get(item.pk, {}),
                'id': item.producto_id,
                'nombre': item.producto.nombre,
                'codigo': item.producto.codigo,
                'cantidad': cantidad_json(item.cantidad),
                'unidad_medida': item.producto.unidad_medida,
                'inventariable': item.producto.inventariable,
                'costo_unitario': str(item.costo_unitario),
                'descuento': str(item.descuento),
                'iva_compra': str(item.iva_porcentaje) if item.iva_porcentaje is not None else '',
                'otro_impuesto': str(item.otro_impuesto_porcentaje),
                'es_activo_fijo': item.es_activo_fijo,
                'es_gasto': item.es_gasto,
                'categoria_activo': item.categoria_activo_id,
                'serie_activo': item.serie_activo,
                'ubicacion_activo': item.ubicacion_activo,
                'responsable_activo': item.responsable_activo.username if item.responsable_activo_id else '',
                'imagen': item.producto.imagen.url if item.producto.imagen else None,
            })
        for fila in revision:
            if 'item_id' not in fila:
                items_iniciales.insert(fila['posicion'], fila)
    if proveedor_elegido:
        prov = proveedor_elegido
        proveedor_inicial = {
            'id': prov.id,
            'nombre': prov.nombre_comercial or prov.razon_social,
            'documento': prov.nit,
            'condicion_pago_dias': prov.condicion_pago_dias,
            'cupo_credito': str(prov.cupo_credito),
        }

    estado_escaneo = 'desactivado'
    if compra_existente is None:
        config_ia = configuracion_ia(empresa)
        if config_ia.escaneo_activo:
            try:
                estado_escaneo = 'listo' if credencial_openai(config_ia).llave else 'sin_llave'
            except CifradoNoDisponible:
                estado_escaneo = 'error_cifrado'
    contexto = {
        'estado_escaneo': estado_escaneo,
        'form': form,
        'titulo': f'Editar compra {compra_existente.numero}' if compra_existente else 'Nueva compra',
        'seccion_activa': 'compras',
        'compra_existente': compra_existente,
        'costos_con_iva': costos_con_iva,
        'producto_rapido_form': ProductoRapidoForm(empresa=empresa, auto_id='rapido_%s'),
        'compra_inicial': {'items': items_iniciales, 'proveedor': proveedor_inicial,
                           'escaneo': datos_escaneo(escaneo)},
        'categorias_activos': Categoria.objects.filter(empresa=empresa),
        'responsable_activo_predeterminado': get_user_model().objects.filter(
            empresa=empresa, is_active=True, es_dueno=True, role='admin',
        ).order_by('pk').values_list('username', flat=True).first() or '',
    }
    sucursales = list(empresa.sucursales.order_by('nombre_comercial'))
    if sucursales and puede_compartir_catalogo(request):
        contexto['puede_repartir'] = True
        contexto['reparto_datos'] = {
            'sucursales': [{'id': suc.pk, 'nombre': suc.nombre_comercial} for suc in sucursales],
            'iniciales': [
                {
                    'producto_id': r.producto_id, 'producto': r.producto.nombre,
                    'sucursal_id': r.empresa_destino_id, 'cantidad': cantidad_json(r.cantidad),
                    'unidad_medida': r.producto.unidad_medida,
                }
                for r in (compra_existente.repartos.select_related('producto') if compra_existente else [])
            ],
        }
    return render(request, 'purchases/purchase_form.html', contexto)


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
def purchase_borrador_anular(request, pk):
    """Anula (cancela) una compra que sigue en BORRADOR.

    Solo aplica a borradores: como nunca tocaron inventario ni caja
    (eso ocurre únicamente al confirmar, ver
    `purchases.services.confirmar_compra`), anular un borrador es una
    operación segura, sin nada que revertir. Anular una compra ya
    CONFIRMADA es una operación distinta y más delicada (exige
    reversar stock/caja/cuenta por pagar, simétrico a
    `cashregister.services.reversar_venta_en_caja`) y queda fuera de
    esta corrección, para no exceder el alcance ya aprobado de la v1.
    """
    empresa = obtener_empresa_actual(request)
    compra = get_object_or_404(
        Compra, pk=pk, empresa=empresa, estado=Compra.Estado.BORRADOR,
    )
    if request.method == 'POST':
        actualizado = Compra.objects.filter(pk=pk, empresa=empresa, estado=Compra.Estado.BORRADOR).update(
            estado=Compra.Estado.ANULADA, anulado_por=request.user, fecha_anulacion=timezone.now(),
        )
        if not actualizado:
            messages.error(request, 'La compra ya no está en borrador.')
            return redirect('purchases:purchase_detail', pk=pk)
        messages.success(request, f'Compra {compra.numero} anulada.')
        return redirect('purchases:purchase_list')
    return redirect('purchases:purchase_detail', pk=compra.pk)


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
@require_safe
def purchase_pdf(request, pk):
    from .pdf_compra import generar_comprobante

    compra = get_object_or_404(
        Compra.objects.select_related('empresa', 'proveedor', 'creado_por').prefetch_related('items__producto'),
        pk=pk, empresa=obtener_empresa_actual(request), estado=Compra.Estado.CONFIRMADA,
    )
    respuesta = FileResponse(
        generar_comprobante(compra), filename=f'compra-{compra.numero}.pdf', content_type='application/pdf',
    )
    respuesta['Cache-Control'] = 'private, no-store'
    return respuesta


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
def purchase_detail(request, pk):
    """Detalle de una compra (filtrada por empresa actual)."""
    empresa = obtener_empresa_actual(request)
    compra = get_object_or_404(
        Compra.objects.select_related('proveedor', 'creado_por', 'sesion_caja').prefetch_related('items__producto', 'adjuntos'),
        pk=pk, empresa=empresa,
    )
    contexto = {
        'compra': compra,
        'repartos': compra.repartos.select_related('producto', 'empresa_destino'),
        'traslados': compra.transferencias.select_related('producto', 'empresa_destino').order_by('id'),
        'titulo': f'Compra {compra.numero}',
        'seccion_activa': 'compras',
        'puede_anular_confirmada': request.user.rol_en(empresa) == 'admin' and compra.estado == Compra.Estado.CONFIRMADA,
    }
    cuenta = getattr(compra, 'cuenta_por_pagar', None)
    if cuenta:
        from security.privilegios import tiene_permiso
        from .views_gestion import AbonoForm

        contexto['abonos'] = cuenta.abonos.select_related('metodo', 'usuario', 'reversa')
        contexto['puede_reversar_abono'] = request.user.rol_en(empresa) == 'admin'
        if cuenta.saldo_pendiente > 0 and tiene_permiso(request, 'compras.editar'):
            contexto['form_abono'] = AbonoForm(
                empresa=empresa, usuario=request.user, initial={'referencia': uuid.uuid4()},
            )
    return render(request, 'purchases/purchase_detail.html', contexto)


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
def purchase_list(request):
    """Historial de compras: búsqueda por proveedor/número, filtros por
    fecha y estado, paginado. Es la pantalla principal del módulo (el
    botón "Compras" del menú abre esto)."""
    empresa = obtener_empresa_actual(request)
    compras = Compra.objects.filter(empresa=empresa).exclude(estado=Compra.Estado.APERTURA).select_related('proveedor', 'creado_por')

    q = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', '').strip()
    fecha_desde = request.GET.get('fecha_desde', '').strip()
    fecha_hasta = request.GET.get('fecha_hasta', '').strip()

    if q:
        filtro = (
            Q(proveedor__razon_social__icontains=q)
            | Q(proveedor__nombre_comercial__icontains=q)
            | Q(numero_factura_proveedor__icontains=q)
        )
        # Permite buscar también por número interno de compra
        # ("C-00007", "7", etc.) — `numero` es una property calculada
        # a partir del pk, no una columna de la base de datos.
        digitos = ''.join(c for c in q if c.isdigit())
        if digitos:
            filtro |= Q(pk=int(digitos))
        compras = compras.filter(filtro)

    if estado:
        compras = compras.filter(estado=estado)
    if fecha_desde:
        compras = compras.filter(fecha__date__gte=fecha_desde)
    if fecha_hasta:
        compras = compras.filter(fecha__date__lte=fecha_hasta)

    compras = compras.order_by('-fecha')

    paginator = Paginator(compras, 20)
    pagina = paginator.get_page(request.GET.get('page'))

    contexto = {
        'compras': pagina,
        'q': q,
        'estado_filtro': estado,
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'estados': Compra.Estado.choices,
        'titulo': 'Historial de compras',
        'seccion_activa': 'compras',
    }
    return render(request, 'purchases/purchase_list.html', contexto)
