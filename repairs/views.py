"""
Vistas de la app repairs (Servicio Técnico).

Incluye:
- Creación de orden de servicio con repuestos dinámicos (vía JS).
- Listado con filtros por estado y búsqueda.
- Detalle de orden.
- Actualización de estado con validación de transiciones (workflow).
- Al agregar repuestos del inventario se descuenta stock.

Auditoría de arquitectura multiempresa: cada vista (salvo
`public_order_status`, que es pública y se protege por el token UUID
no adivinable, no por empresa) resuelve la empresa actual con
`repairs.tenant_utils.obtener_empresa_actual`, filtra listados por esa
empresa, asigna esa empresa a las órdenes que crea, y busca la orden a
ver/editar/facturar **ya filtrada por empresa**
(`get_object_or_404(RepairOrder, pk=pk, empresa=empresa)`) — mismo
patrón que `sales`/`cashregister`/`inventory`/`clients`/`providers`.
"""

import base64
from decimal import Decimal, InvalidOperation

from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.decorators import role_required
from cashregister import services as cashregister_services
from company.models import PrintSettings
from core.whatsapp import generar_enlace_whatsapp
from company.utils import generar_qr_data_uri, obtener_configuracion_empresa
from core.modulos import empresa_tiene_modulo, requiere_modulo
from clients.models import Client, ClienteEmpresa
from inventory.models import Product, ProductoEmpresa, TipoIVA
from sales.documentos import normalizar_telefono

from .forms import (
    EquipoForm,
    GarantiaServicioForm,
    RepairEvidenceForm,
    RepairOrderForm,
    RepairStatusForm,
)
from .models import (
    Equipo,
    IVA_POR_DEFECTO,
    GarantiaServicio,
    RepairEvidence,
    RepairIntervention,
    RepairOrder,
    RepairPart,
    TecnicoServicio,
    costo_repuesto,
)
from .firmas import normalizar_firma
from .tenant_utils import obtener_empresa_actual

# Roles que pueden gestionar servicio técnico (vendedor también: crea la orden,
# agrega repuestos y factura; el Dueño puede restringirlo en Roles y privilegios).
ROLES_SERVICIO = ('admin', 'tecnico', 'vendedor')


def _to_decimal(valor, por_defecto='0'):
    try:
        return Decimal(str(valor))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(por_defecto)


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def order_list(request):
    """Lista de órdenes de servicio con filtros por estado y búsqueda
    (solo de la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    estado = request.GET.get('estado', '').strip()
    busqueda = request.GET.get('q', '').strip()

    ordenes = (
        RepairOrder.objects.filter(empresa=empresa)
        .select_related('cliente', 'tecnico', 'tecnico_servicio')
        .defer('firma_cliente')
    )
    agenda = request.GET.get('agenda') == '1'
    if agenda:
        ordenes = ordenes.filter(fecha_entrega_prevista__isnull=False).exclude(
            estado__in=(RepairOrder.Estado.ENTREGADO, RepairOrder.Estado.CANCELADO),
        ).order_by('fecha_entrega_prevista', 'hora_entrega_prevista', 'pk')
    if estado:
        ordenes = ordenes.filter(estado=estado)
    if busqueda:
        ordenes = ordenes.filter(
            Q(numero_orden__icontains=busqueda)
            | Q(cliente__nombre__icontains=busqueda)
            | Q(cliente__apellido__icontains=busqueda)
            | Q(cliente__documento__icontains=busqueda)
            | Q(equipo__icontains=busqueda)
            | Q(imei__icontains=busqueda)
            | Q(marca__icontains=busqueda)
        )

    contexto = {
        'agenda': agenda,
        'ordenes': Paginator(ordenes, 25).get_page(request.GET.get('page')),
        'estado': estado,
        'busqueda': busqueda,
        'estados': RepairOrder.Estado.choices,
        'seccion_activa': 'servicio',
    }
    return render(request, 'repairs/order_list.html', contexto)


@login_required
@role_required(*ROLES_SERVICIO)
def order_create(request):
    """Crear una nueva orden de servicio con repuestos dinámicos (queda
    asignada a la empresa actual; los repuestos del inventario agregados
    también deben pertenecer a esa empresa)."""
    empresa = obtener_empresa_actual(request)
    if request.method == 'POST':
        form = RepairOrderForm(request.POST, empresa=empresa)
        # Repuestos enviados en arrays paralelos
        producto_ids = request.POST.getlist('parte_producto_id')
        descripciones = request.POST.getlist('parte_descripcion')
        cantidades = request.POST.getlist('parte_cantidad')
        precios = request.POST.getlist('parte_precio')

        if form.is_valid():
            try:
                with transaction.atomic():
                    orden = form.save(commit=False)
                    orden.empresa = empresa
                    orden.precios_incluyen_iva = True
                    if not orden.tecnico_servicio_id and not orden.tecnico_id:
                        # Si no se asignó técnico y el usuario es técnico, asignarlo
                        if request.user.role == 'tecnico':
                            orden.tecnico = request.user
                    orden.save()  # genera numero_orden

                    for idx, descripcion in enumerate(descripciones):
                        descripcion = (descripcion or '').strip()
                        cantidad = int(cantidades[idx]) if idx < len(cantidades) and cantidades[idx] else 0
                        if not descripcion or cantidad <= 0:
                            continue

                        prod_id = producto_ids[idx] if idx < len(producto_ids) else ''
                        producto = None
                        disponibilidad = None
                        if prod_id:
                            disponibilidad = ProductoEmpresa.objects.select_for_update().filter(
                                empresa=empresa, producto_id=int(prod_id), activo=True,
                            ).first()
                            if disponibilidad is None:
                                raise ValueError('El producto no está disponible para esta empresa.')
                            producto = disponibilidad.producto
                            if cantidad > disponibilidad.stock:
                                raise ValueError(f'Stock insuficiente para "{producto.nombre}".')

                        precio = _to_decimal(precios[idx]) if idx < len(precios) else Decimal('0')

                        RepairPart.objects.create(
                            orden=orden,
                            producto=producto,
                            descripcion=descripcion,
                            cantidad=cantidad,
                            precio_unitario=precio,
                            costo_unitario=costo_repuesto(producto, disponibilidad) if producto else None,
                        )

                        # Descontar stock si proviene del inventario
                        if disponibilidad:
                            disponibilidad.stock -= cantidad
                            disponibilidad.save(update_fields=['stock'])

                    orden.recalcular()

                    # Fotos del equipo tomadas en el modal "Agregar equipo"
                    # (recepción). Se guardan como RepairEvidence normales,
                    # visibles para el cliente por defecto (sirven como
                    # prueba del estado de entrega), reutilizando el mismo
                    # modelo que ya usa la subida de evidencias en el
                    # detalle de la orden — no se creó un modelo nuevo.
                    for imagen in request.FILES.getlist('fotos_equipo'):
                        RepairEvidence.objects.create(
                            orden=orden,
                            imagen=imagen,
                            visibilidad=RepairEvidence.Visibilidad.CLIENTE,
                            descripcion='Foto de recepción del equipo',
                            subida_por=request.user,
                        )

                request.session['repair_order_created'] = orden.pk
                messages.success(request, f'Orden {orden.numero_orden} creada correctamente.')
                return redirect('repairs:order_detail', pk=orden.pk)
            except ValueError as e:
                messages.error(request, str(e))
        else:
            messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = RepairOrderForm(empresa=empresa)

    tasas_productos = {}
    if request.method == 'POST':
        ids = {pk for pk in producto_ids if pk.isascii() and pk.isdecimal() and len(pk) <= 18}
        tasas_productos = {
            str(pk): str(tasa) for pk, tasa in Product.objects.filter(
                pk__in=ids, disponibilidad__empresa=empresa, disponibilidad__activo=True,
                tipo_iva_venta=TipoIVA.GRAVADO,
            ).values_list('pk', 'impuesto_venta_porcentaje')
        }
    contexto = {
        'form': form,
        'iva_servicio': str(IVA_POR_DEFECTO),
        'titulo': 'Nueva orden de servicio',
        'partes_formulario': [
            {'id': producto_ids[i] if i < len(producto_ids) else '', 'nombre': descripcion,
             'cantidad': cantidades[i] if i < len(cantidades) else '',
             'precio': precios[i] if i < len(precios) else '',
             'iva': tasas_productos.get(producto_ids[i], '0') if i < len(producto_ids) else '0'}
            for i, descripcion in enumerate(descripciones)
        ] if request.method == 'POST' else [],
        'seccion_activa': 'servicio',
    }
    return render(request, 'repairs/order_form.html', contexto)



@login_required
@role_required(*ROLES_SERVICIO)
def client_search(request):
    """Búsqueda de clientes para el formulario de orden de servicio (JSON).

    Independiente del endpoint de ventas para no exigir privilegios de POS.
    """
    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    clientes = Client.objects.filter(
        pk__in=ClienteEmpresa.objects.filter(empresa=empresa, activo=True).values('cliente_id'),
    )
    if q:
        clientes = clientes.filter(
            Q(nombre__icontains=q)
            | Q(apellido__icontains=q)
            | Q(documento__icontains=q)
            | Q(telefono__icontains=q)
            | Q(celular__icontains=q)
        )
    clientes = clientes.order_by('nombre', 'apellido')[:30]
    data = [
        {
            'id': c.id,
            'nombre': c.nombre_completo,
            'documento': c.documento,
            'telefono': c.celular or c.telefono,
        }
        for c in clientes
    ]
    return JsonResponse({'resultados': data})

@login_required
@role_required(*ROLES_SERVICIO)
def equipo_foto_referencia(request):
    """Busca una foto por marca y modelo dentro del inventario activo de la empresa."""
    empresa = obtener_empresa_actual(request)
    marca = request.GET.get('marca', '').strip()
    modelo = request.GET.get('modelo', '').strip()
    if not (0 < len(marca) <= 80 and 0 < len(modelo) <= 80):
        return JsonResponse({'imagen': None})
    producto = Product.objects.filter(
        disponibilidad__empresa=empresa, disponibilidad__activo=True,
        marca__iexact=marca, modelo__iexact=modelo,
    ).exclude(imagen='').order_by('pk').first()
    return JsonResponse({'imagen': producto.imagen.url if producto and producto.imagen else None})


@login_required
@role_required(*ROLES_SERVICIO)
def order_detail(request, pk):
    """Detalle de una orden de servicio (solo si pertenece a la empresa
    actual)."""
    empresa = obtener_empresa_actual(request)
    orden = get_object_or_404(
        RepairOrder.objects.select_related('cliente', 'tecnico', 'tecnico_servicio'), pk=pk, empresa=empresa,
    )
    status_form = RepairStatusForm(orden=orden)
    recien_creada = request.session.get('repair_order_created') == orden.pk
    if recien_creada:
        request.session.pop('repair_order_created', None)

    # QR de consulta pública: contiene el número de orden y la URL pública
    # (ver RepairOrder.get_public_status_url) donde el cliente puede ver el
    # estado actualizado de su reparación sin necesidad de iniciar sesión.
    # Se codifica como una única URL (con el número de orden como parámetro
    # informativo) para que el celular la reconozca como enlace y la abra
    # directamente al escanear, en vez de texto libre no clicable.
    url_publica = request.build_absolute_uri(orden.get_public_status_url())
    qr_contenido = f'{url_publica}?orden={orden.numero_orden}'

    contexto = {
        'orden': orden,
        'repuestos': orden.repuestos.select_related('producto').all(),
        'status_form': status_form,
        'opciones_iva': RepairOrderForm.OPCIONES_IVA,
        'recien_creada': recien_creada,
        'firma_data_uri': 'data:image/png;base64,' + base64.b64encode(orden.firma_cliente).decode('ascii')
        if orden.firma_cliente else '',
        'aviso_whatsapp': generar_enlace_whatsapp(
            normalizar_telefono(orden.cliente.celular or orden.cliente.telefono),
            f'Tu orden de servicio {orden.numero_orden} fue recibida. Consulta el estado y firma aquí: {url_publica}',
        ) if recien_creada else '',

        'url_publica': url_publica,
        'qr_data_uri': generar_qr_data_uri(qr_contenido),
        'evidencia_form': RepairEvidenceForm(),
        'evidencias_cliente': orden.evidencias.filter(visibilidad=RepairEvidence.Visibilidad.CLIENTE),
        'evidencias_internas': orden.evidencias.filter(visibilidad=RepairEvidence.Visibilidad.INTERNA),
        'caja_abierta': cashregister_services.caja_abierta_de(request.user, empresa) is not None,
        'credito_activo': empresa_tiene_modulo(empresa, 'creditos'),
        'tecnicos_servicio': TecnicoServicio.objects.filter(empresa=empresa, activo=True),
        'seccion_activa': 'servicio',
    }
    return render(request, 'repairs/order_detail.html', contexto)


@login_required
@role_required(*ROLES_SERVICIO)
def order_print(request, pk):
    """Recibo de orden de servicio técnico imprimible (ticket o carta).
    Solo si la orden pertenece a la empresa actual.

    Usa los mismos datos de Configuración de Empresa que el comprobante de
    venta (identidad visual, facturación, impresión), más las condiciones
    de garantía de servicio técnico configuradas en la pestaña Facturación.
    """
    empresa_actual = obtener_empresa_actual(request)
    orden = get_object_or_404(
        RepairOrder.objects.select_related('cliente', 'tecnico', 'tecnico_servicio'), pk=pk, empresa=empresa_actual,
    )
    config = obtener_configuracion_empresa(empresa_actual)
    empresa = config['empresa']
    impresion = config['impresion']
    formato = request.GET.get('formato')
    if formato == 'ticket':
        if impresion.tamano_ticket == PrintSettings.TamanoTicket.CARTA:
            impresion.tamano_ticket = PrintSettings.TamanoTicket.MM80
    elif formato in PrintSettings.TamanoTicket.values:
        impresion.tamano_ticket = formato

    # A diferencia del comprobante de venta (donde el QR es decorativo y sí
    # respeta el ajuste "Mostrar QR" de Configuración de Empresa), en la
    # orden de servicio el QR es la única forma que tiene el cliente de
    # consultar el estado y las fotos de su reparación sin tener que llamar
    # o volver a la tienda (ver RepairOrder.get_public_status_url y
    # repairs:public_order_status). Por eso se genera siempre, igual que ya
    # hace order_detail más arriba, y no se apaga con "Mostrar QR".
    url_publica = request.build_absolute_uri(orden.get_public_status_url())
    qr_contenido = f'{url_publica}?orden={orden.numero_orden}'

    contexto = {
        'orden': orden,
        'repuestos': orden.repuestos.select_related('producto').all(),
        'empresa': empresa,
        'branding': config['branding'],
        'facturacion': config['facturacion'],
        'impresion': impresion,
        'imprimir_automaticamente': request.GET.get('imprimir') == '1',
        'qr_data_uri': generar_qr_data_uri(qr_contenido),
        'url_publica': url_publica,
    }
    return render(request, 'repairs/order_print.html', contexto)


@login_required
@role_required(*ROLES_SERVICIO)
@transaction.atomic
def order_update_status(request, pk):
    """Actualizar el estado de una orden validando transiciones lógicas.
    Solo si la orden pertenece a la empresa actual."""
    empresa = obtener_empresa_actual(request)
    orden = get_object_or_404(RepairOrder.objects.select_for_update(), pk=pk, empresa=empresa)
    if request.method == 'POST':
        form = RepairStatusForm(request.POST, orden=orden)
        if form.is_valid():
            nuevo_estado = form.cleaned_data['nuevo_estado']
            nota = form.cleaned_data.get('nota', '').strip()

            if nuevo_estado == orden.estado:
                messages.info(request, 'El estado no cambió.')
                return redirect('repairs:order_detail', pk=orden.pk)

            if not orden.puede_transicionar_a(nuevo_estado):
                messages.error(
                    request,
                    f'Transición no permitida: de "{orden.get_estado_display()}" '
                    f'no se puede pasar al estado seleccionado.'
                )
                return redirect('repairs:order_detail', pk=orden.pk)

            estado_anterior = orden.estado
            orden.estado = nuevo_estado
            if nuevo_estado == RepairOrder.Estado.ENTREGADO:
                orden.fecha_entrega = timezone.now()
            if nota:
                marca_tiempo = timezone.now().strftime('%d/%m/%Y %H:%M')
                linea = f'[{marca_tiempo}] {orden.get_estado_display()}: {nota}'
                orden.observaciones = (orden.observaciones + '\n' + linea).strip() if orden.observaciones else linea

            orden.save(update_fields=['estado', 'fecha_entrega', 'observaciones'])
            RepairIntervention.objects.create(
                orden=orden,
                usuario=request.user,
                estado_anterior=estado_anterior,
                estado_nuevo=nuevo_estado,
                nota=nota or f'Cambio de estado a {orden.get_estado_display()}',
            )
            # Sincronizar estado del equipo registrado
            if orden.equipo_registrado_id:
                eq = orden.equipo_registrado
                if nuevo_estado in (
                    RepairOrder.Estado.RECIBIDO, RepairOrder.Estado.DIAGNOSTICO,
                    RepairOrder.Estado.ESPERANDO_REPUESTOS, RepairOrder.Estado.EN_REPARACION,
                ):
                    eq.estado = Equipo.Estado.EN_REPARACION
                    eq.save(update_fields=['estado', 'actualizado'])
                elif nuevo_estado == RepairOrder.Estado.ENTREGADO:
                    eq.estado = Equipo.Estado.ACTIVO
                    eq.save(update_fields=['estado', 'actualizado'])
                elif nuevo_estado == RepairOrder.Estado.CANCELADO:
                    eq.estado = Equipo.Estado.ACTIVO
                    eq.save(update_fields=['estado', 'actualizado'])
            if nuevo_estado == RepairOrder.Estado.REPARADO and empresa_tiene_modulo(empresa, 'reparaciones'):
                from company.notificaciones_operativas import avisar_servicio_listo

                transaction.on_commit(lambda: avisar_servicio_listo(orden), robust=True)
            messages.success(request, f'Estado actualizado a "{orden.get_estado_display()}".')
        else:
            messages.error(request, 'No se pudo actualizar el estado.')
    return redirect('repairs:order_detail', pk=orden.pk)


@login_required
@role_required(*ROLES_SERVICIO)
def order_invoice(request, pk):
    """Factura la orden de servicio: genera una Venta (módulo Ventas) a
    partir de la mano de obra y los repuestos de la orden, reutilizando
    los modelos Sale/SaleItem existentes (ver RepairOrder.facturar).
    Solo si la orden pertenece a la empresa actual.

    Solo acepta POST. Si la orden ya fue facturada, no se crea una venta
    nueva (RepairOrder.venta es OneToOne y RepairOrder.facturar valida
    explícitamente esta condición dentro de una transacción con bloqueo
    de fila).
    """
    empresa = obtener_empresa_actual(request)
    orden = get_object_or_404(RepairOrder, pk=pk, empresa=empresa)
    if request.method != 'POST':
        return redirect('repairs:order_detail', pk=orden.pk)

    try:
        credito_post = None
        if request.POST.get('forma_pago') == 'credito':
            credito_post = QueryDict('', mutable=True)
            credito_post['fecha_vencimiento'] = request.POST.get('fecha_vencimiento', '')
        venta = orden.facturar(request.user, credito_post=credito_post)
    except ValueError as e:
        messages.error(request, str(e))
        return redirect('repairs:order_detail', pk=orden.pk)

    messages.success(
        request,
        f'Orden {orden.numero_orden} facturada correctamente como venta {venta.numero}.',
    )
    return redirect('sales:sale_detail', pk=venta.pk)


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def order_add_part(request, pk):
    """Agrega un repuesto a una orden ya creada (solo si aún no está facturada).

    Acepta producto del inventario (descuenta stock) o descripción libre.
    Recalcula totales de la orden.
    """
    empresa = obtener_empresa_actual(request)
    orden = get_object_or_404(RepairOrder, pk=pk, empresa=empresa)
    if request.method != 'POST':
        return redirect('repairs:order_detail', pk=orden.pk)

    if orden.venta_id:
        messages.error(request, 'La orden ya fue facturada; no se pueden agregar repuestos.')
        return redirect('repairs:order_detail', pk=orden.pk)

    descripcion = (request.POST.get('descripcion') or '').strip()
    cantidad = int(request.POST.get('cantidad') or 0)
    precio = _to_decimal(request.POST.get('precio') or '0')
    prod_id = (request.POST.get('producto_id') or '').strip()

    if cantidad <= 0:
        messages.error(request, 'La cantidad debe ser mayor a cero.')
        return redirect('repairs:order_detail', pk=orden.pk)

    try:
        with transaction.atomic():
            orden = RepairOrder.objects.select_for_update().get(pk=orden.pk)
            if orden.venta_id:
                raise ValueError('La orden ya fue facturada.')
            producto = None
            pe = None
            if prod_id:
                # Producto debe existir y estar disponible para esta empresa
                # (catálogo propio o compartido vía ProductoEmpresa).
                producto = get_object_or_404(Product, pk=prod_id)
                pe = ProductoEmpresa.objects.select_for_update().filter(
                    producto=producto, empresa=empresa, activo=True,
                ).first()
                if pe is None:
                    raise ValueError('El producto no está disponible para esta empresa.')
                if cantidad > pe.stock:
                    raise ValueError(
                        f'Stock insuficiente para "{producto.nombre}". '
                        f'Disponible: {pe.stock}, solicitado: {cantidad}.'
                    )
                if not descripcion:
                    descripcion = producto.nombre
                if precio <= 0:
                    precio = pe.precio_venta or Decimal('0')

            if not descripcion:
                raise ValueError('Indica la descripción del repuesto o elige un producto.')

            RepairPart.objects.create(
                orden=orden,
                producto=producto,
                descripcion=descripcion,
                cantidad=cantidad,
                precio_unitario=precio,
                costo_unitario=costo_repuesto(producto, pe) if producto else None,
            )

            if pe is not None:
                pe.stock -= cantidad
                pe.save(update_fields=['stock'])

            orden.recalcular()
        messages.success(request, f'Repuesto "{descripcion}" agregado a la orden.')
    except ValueError as e:
        messages.error(request, str(e))

    return redirect('repairs:order_detail', pk=orden.pk)


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def order_remove_part(request, pk, part_pk):
    """Elimina un repuesto de la orden (restaura stock si venía del inventario).

    Solo si la orden aún no está facturada.
    """
    empresa = obtener_empresa_actual(request)
    orden = get_object_or_404(RepairOrder, pk=pk, empresa=empresa)
    if request.method != 'POST':
        return redirect('repairs:order_detail', pk=orden.pk)

    if orden.venta_id:
        messages.error(request, 'La orden ya fue facturada; no se pueden quitar repuestos.')
        return redirect('repairs:order_detail', pk=orden.pk)

    parte = get_object_or_404(RepairPart, pk=part_pk, orden=orden)
    try:
        with transaction.atomic():
            orden = RepairOrder.objects.select_for_update().get(pk=orden.pk)
            if orden.venta_id:
                raise ValueError('La orden ya fue facturada.')
            parte = get_object_or_404(RepairPart, pk=part_pk, orden=orden)
            if parte.producto_id:
                pe = ProductoEmpresa.objects.select_for_update().filter(
                    producto_id=parte.producto_id, empresa=empresa,
                ).first()
                if pe:
                    pe.stock += parte.cantidad
                    pe.save(update_fields=['stock'])
            desc = parte.descripcion
            parte.delete()
            orden.recalcular()
        messages.success(request, f'Repuesto "{desc}" eliminado de la orden.')
    except Exception as e:
        messages.error(request, f'No se pudo eliminar el repuesto: {e}')

    return redirect('repairs:order_detail', pk=orden.pk)


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
@transaction.atomic
def order_update_costs(request, pk):
    """Actualiza los importes y el técnico antes de facturar."""
    empresa = obtener_empresa_actual(request)
    orden = get_object_or_404(RepairOrder.objects.select_for_update(), pk=pk, empresa=empresa)
    if request.method != 'POST':
        return redirect('repairs:order_detail', pk=orden.pk)

    if orden.venta_id:
        messages.error(request, 'La orden ya fue facturada; no se pueden cambiar los costos.')
        return redirect('repairs:order_detail', pk=orden.pk)

    mano_obra = _to_decimal(request.POST.get('mano_obra') or '0')
    if mano_obra < 0:
        messages.error(request, 'La mano de obra no puede ser negativa.')
        return redirect('repairs:order_detail', pk=orden.pk)

    orden.mano_obra = mano_obra
    iva = request.POST.get('iva_porcentaje')
    tipo_iva = request.POST.get('tipo_iva_mano_obra')
    if orden.precios_incluyen_iva and tipo_iva is not None:
        if tipo_iva not in TipoIVA.values:
            messages.error(request, 'Selecciona un tratamiento de IVA válido.')
            return redirect('repairs:order_detail', pk=orden.pk)
        orden.tipo_iva_mano_obra = tipo_iva
    if not orden.precios_incluyen_iva and iva is not None and str(iva).strip() != '':
        iva_val = _to_decimal(iva)
        if iva_val < 0 or iva_val > 100:
            messages.error(request, 'El IVA debe estar entre 0 y 100.')
            return redirect('repairs:order_detail', pk=orden.pk)
        orden.iva_porcentaje = iva_val

    if 'costo_directo' in request.POST:
        campo = forms.DecimalField(required=False, min_value=0, max_digits=14, decimal_places=2)
        try:
            orden.costo_directo = campo.clean(request.POST.get('costo_directo')) or 0
        except forms.ValidationError:
            messages.error(request, 'Indica un costo directo válido.')
            return redirect('repairs:order_detail', pk=orden.pk)
    if 'tecnico_servicio' in request.POST:
        tecnico_id = request.POST['tecnico_servicio']
        if tecnico_id and tecnico_id != str(orden.tecnico_servicio_id):
            orden.tecnico_servicio = get_object_or_404(
                TecnicoServicio, pk=tecnico_id, empresa=empresa, activo=True,
            )
        elif not tecnico_id:
            orden.tecnico_servicio = None
    orden.save(update_fields=['mano_obra', 'iva_porcentaje', 'tipo_iva_mano_obra', 'costo_directo', 'tecnico_servicio'])
    orden.recalcular()
    messages.success(request, 'Costos actualizados correctamente.')
    return redirect('repairs:order_detail', pk=orden.pk)


@login_required
@role_required(*ROLES_SERVICIO)
def evidence_upload(request, pk):
    """Sube una foto de evidencia (cliente o interna) a la orden. Solo si
    la orden pertenece a la empresa actual.

    Solo acepta POST. La foto queda asociada a la orden y marcada según
    el campo 'visibilidad' elegido en el formulario: 'cliente' (también
    se verá en la página pública de consulta) o 'interna' (solo dentro
    del ERP).
    """
    empresa = obtener_empresa_actual(request)
    orden = get_object_or_404(RepairOrder, pk=pk, empresa=empresa)
    if request.method == 'POST':
        form = RepairEvidenceForm(request.POST, request.FILES)
        if form.is_valid():
            evidencia = form.save(commit=False)
            evidencia.orden = orden
            evidencia.subida_por = request.user
            evidencia.save()
            messages.success(request, 'Evidencia fotográfica subida correctamente.')
        else:
            messages.error(request, 'No se pudo subir la evidencia. Verifica el archivo seleccionado.')
    return redirect('repairs:order_detail', pk=orden.pk)


@never_cache
@require_http_methods(['GET', 'HEAD', 'POST'])
def public_order_status(request, token):
    """Página pública de consulta de estado de una orden de servicio.

    A esta vista apunta el QR impreso/mostrado en la orden. No requiere
    login: el cliente la abre desde su teléfono al escanear el código.
    Se busca por `token_publico` (UUID no adivinable) en vez de por pk o
    numero_orden, para que no sea posible enumerar otras órdenes ajenas
    cambiando el valor en la URL. No se filtra por empresa a propósito:
    el aislamiento aquí lo da el token en sí (impredecible), no una
    sesión autenticada con una empresa asociada — es la misma lógica de
    seguridad de antes de esta auditoría, que sigue siendo válida.

    Se muestra únicamente información no sensible (equipo, estado,
    fechas); no se exponen costos, datos del técnico ni observaciones
    internas.
    """
    orden = get_object_or_404(
        RepairOrder.objects.select_related('cliente'), token_publico=token
    )
    error_firma = ''
    if request.method == 'POST':
        if orden.firma_fecha:
            return redirect('repairs:public_order_status', token=token)
        nombre_firma = request.POST.get('firma_nombre', '').strip()
        try:
            if not nombre_firma or len(nombre_firma) > 150 or request.POST.get('acepta_firma') != 'on':
                raise ValueError('Escribe tu nombre y confirma la constancia de recepción.')
            imagen_firma = normalizar_firma(request.POST.get('firma', ''))
        except ValueError as exc:
            error_firma = str(exc)
        else:
            RepairOrder.objects.filter(pk=orden.pk, firma_fecha__isnull=True).update(
                firma_cliente=imagen_firma, firma_nombre=nombre_firma, firma_fecha=timezone.now(),
            )
            return redirect('repairs:public_order_status', token=token)
    config = obtener_configuracion_empresa(orden.empresa)
    contexto = {
        'error_firma': error_firma,
        'orden': orden,
        'empresa': config['empresa'],
        'branding': config['branding'],
        'evidencias': orden.evidencias.filter(visibilidad=RepairEvidence.Visibilidad.CLIENTE),
    }
    respuesta = render(request, 'repairs/public_status.html', contexto, status=400 if error_firma else 200)
    # El POST de la firma necesita conservar su origen para que Django valide CSRF.
    respuesta['Referrer-Policy'] = 'same-origin'
    return respuesta


# ============================================================
# Equipos
# ============================================================

@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def equipo_list(request):
    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    estado = (request.GET.get('estado') or '').strip()
    qs = Equipo.objects.filter(empresa=empresa).select_related('cliente')
    if q:
        qs = qs.filter(
            Q(tipo__icontains=q) | Q(marca__icontains=q) | Q(modelo__icontains=q)
            | Q(numero_serie__icontains=q) | Q(imei__icontains=q)
            | Q(cliente__nombre__icontains=q) | Q(cliente__apellido__icontains=q)
        )
    if estado in dict(Equipo.Estado.choices):
        qs = qs.filter(estado=estado)
    page = Paginator(qs, 25).get_page(request.GET.get('page'))
    return render(request, 'repairs/equipo_list.html', {
        'equipos': page,
        'q': q,
        'estado': estado,
        'estados': Equipo.Estado.choices,
        'seccion_activa': 'servicio',
    })


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def equipo_create(request):
    empresa = obtener_empresa_actual(request)
    if request.method == 'POST':
        form = EquipoForm(request.POST, request.FILES, empresa=empresa)
        if form.is_valid():
            equipo = form.save(commit=False)
            equipo.empresa = empresa
            equipo.save()
            messages.success(request, f'Equipo «{equipo}» registrado.')
            return redirect('repairs:equipo_detail', pk=equipo.pk)
    else:
        form = EquipoForm(empresa=empresa)
        cliente_id = request.GET.get('cliente')
        if cliente_id:
            form.fields['cliente'].initial = cliente_id
    return render(request, 'repairs/equipo_form.html', {
        'form': form, 'titulo': 'Registrar equipo', 'seccion_activa': 'servicio',
    })


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def equipo_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    equipo = get_object_or_404(Equipo.objects.select_related('cliente'), pk=pk, empresa=empresa)
    ordenes = equipo.ordenes.select_related('tecnico').order_by('-fecha_recepcion')[:50]
    garantias = equipo.garantias.order_by('-fecha_vencimiento')
    return render(request, 'repairs/equipo_detail.html', {
        'equipo': equipo,
        'ordenes': ordenes,
        'garantias': garantias,
        'seccion_activa': 'servicio',
    })


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def equipo_edit(request, pk):
    empresa = obtener_empresa_actual(request)
    equipo = get_object_or_404(Equipo, pk=pk, empresa=empresa)
    if request.method == 'POST':
        form = EquipoForm(request.POST, request.FILES, instance=equipo, empresa=empresa)
        if form.is_valid():
            form.save()
            messages.success(request, 'Equipo actualizado.')
            return redirect('repairs:equipo_detail', pk=equipo.pk)
    else:
        form = EquipoForm(instance=equipo, empresa=empresa)
    return render(request, 'repairs/equipo_form.html', {
        'form': form, 'titulo': f'Editar · {equipo}', 'equipo': equipo, 'seccion_activa': 'servicio',
    })


# ============================================================
# Garantías de servicio
# ============================================================

@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def garantia_list(request):
    from datetime import timedelta
    empresa = obtener_empresa_actual(request)
    hoy = timezone.localdate()
    q = (request.GET.get('q') or '').strip()
    filtro = (request.GET.get('filtro') or '').strip()
    qs = GarantiaServicio.objects.filter(empresa=empresa).select_related(
        'cliente', 'equipo', 'orden',
    )
    if q:
        qs = qs.filter(
            Q(cliente__nombre__icontains=q) | Q(cliente__apellido__icontains=q)
            | Q(cobertura__icontains=q) | Q(equipo__numero_serie__icontains=q)
            | Q(equipo__imei__icontains=q)
        )
    if filtro == 'vigentes':
        qs = qs.filter(estado=GarantiaServicio.Estado.ACTIVA, fecha_vencimiento__gte=hoy)
    elif filtro == 'por_vencer':
        qs = qs.filter(
            estado=GarantiaServicio.Estado.ACTIVA,
            fecha_vencimiento__gte=hoy,
            fecha_vencimiento__lte=hoy + timedelta(days=30),
        )
    elif filtro == 'vencidas':
        qs = qs.filter(
            Q(estado=GarantiaServicio.Estado.VENCIDA)
            | Q(estado=GarantiaServicio.Estado.ACTIVA, fecha_vencimiento__lt=hoy)
        )
    elif filtro == 'reclamadas':
        qs = qs.filter(estado=GarantiaServicio.Estado.RECLAMADA)
    page = Paginator(qs, 25).get_page(request.GET.get('page'))
    alertas_vencer = GarantiaServicio.objects.filter(
        empresa=empresa, estado=GarantiaServicio.Estado.ACTIVA,
        fecha_vencimiento__gte=hoy, fecha_vencimiento__lte=hoy + timedelta(days=30),
    ).count()
    alertas_vencidas = GarantiaServicio.objects.filter(
        empresa=empresa, estado=GarantiaServicio.Estado.ACTIVA, fecha_vencimiento__lt=hoy,
    ).count()
    return render(request, 'repairs/garantia_list.html', {
        'garantias': page,
        'q': q,
        'filtro': filtro,
        'alertas_vencer': alertas_vencer,
        'alertas_vencidas': alertas_vencidas,
        'seccion_activa': 'servicio',
    })


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def garantia_create(request):
    import calendar
    from datetime import date
    empresa = obtener_empresa_actual(request)
    if request.method == 'POST':
        form = GarantiaServicioForm(request.POST, empresa=empresa)
        if form.is_valid():
            g = form.save(commit=False)
            g.empresa = empresa
            g.creada_por = request.user
            meses = form.cleaned_data.get('meses')
            if meses and not form.cleaned_data.get('fecha_vencimiento'):
                meses = int(meses)
                ini = g.fecha_inicio
                m = ini.month - 1 + meses
                anio, mes = ini.year + m // 12, m % 12 + 1
                g.fecha_vencimiento = date(anio, mes, min(ini.day, calendar.monthrange(anio, mes)[1]))
            if g.equipo_id and not g.cliente_id:
                g.cliente = g.equipo.cliente
            g.save()
            messages.success(request, 'Garantía registrada.')
            return redirect('repairs:garantia_detail', pk=g.pk)
    else:
        form = GarantiaServicioForm(empresa=empresa, initial={
            'fecha_inicio': timezone.localdate(),
        })
        if request.GET.get('equipo'):
            form.fields['equipo'].initial = request.GET.get('equipo')
        if request.GET.get('orden'):
            form.fields['orden'].initial = request.GET.get('orden')
        if request.GET.get('cliente'):
            form.fields['cliente'].initial = request.GET.get('cliente')
    return render(request, 'repairs/garantia_form.html', {
        'form': form, 'titulo': 'Nueva garantía de servicio', 'seccion_activa': 'servicio',
    })


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def garantia_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    g = get_object_or_404(
        GarantiaServicio.objects.select_related('cliente', 'equipo', 'orden', 'venta', 'creada_por'),
        pk=pk, empresa=empresa,
    )
    return render(request, 'repairs/garantia_detail.html', {
        'garantia': g, 'seccion_activa': 'servicio',
    })


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def garantia_reclamo(request, pk):
    empresa = obtener_empresa_actual(request)
    g = get_object_or_404(GarantiaServicio, pk=pk, empresa=empresa)
    if request.method != 'POST':
        return redirect('repairs:garantia_detail', pk=g.pk)
    accion = (request.POST.get('accion') or 'reclamar').strip()
    detalle = (request.POST.get('detalle') or '').strip()
    if accion == 'reclamar':
        if g.estado != GarantiaServicio.Estado.ACTIVA:
            messages.error(request, 'Solo se puede reclamar una garantía activa.')
        elif not g.vigente:
            messages.error(request, 'La garantía está vencida.')
        elif len(detalle) < 5:
            messages.error(request, 'Describe el reclamo (mínimo 5 caracteres).')
        else:
            g.estado = GarantiaServicio.Estado.RECLAMADA
            g.reclamo_detalle = detalle
            g.reclamo_fecha = timezone.now()
            g.save(update_fields=['estado', 'reclamo_detalle', 'reclamo_fecha', 'actualizada'])
            messages.success(request, 'Reclamo registrado.')
    elif accion == 'aprobar':
        g.estado = GarantiaServicio.Estado.APROBADA
        g.reclamo_resolucion = detalle or 'Reclamo aprobado'
        g.save(update_fields=['estado', 'reclamo_resolucion', 'actualizada'])
        messages.success(request, 'Reclamo aprobado.')
    elif accion == 'rechazar':
        g.estado = GarantiaServicio.Estado.RECHAZADA
        g.reclamo_resolucion = detalle or 'Reclamo rechazado'
        g.save(update_fields=['estado', 'reclamo_resolucion', 'actualizada'])
        messages.info(request, 'Reclamo rechazado.')
    elif accion == 'anular':
        g.estado = GarantiaServicio.Estado.ANULADA
        g.save(update_fields=['estado', 'actualizada'])
        messages.info(request, 'Garantía anulada.')
    return redirect('repairs:garantia_detail', pk=g.pk)


@login_required
@role_required(*ROLES_SERVICIO)
@requiere_modulo('reparaciones')
def historial_list(request):
    """Historial unificado de intervenciones de órdenes de la empresa."""
    empresa = obtener_empresa_actual(request)
    q = (request.GET.get('q') or '').strip()
    qs = RepairIntervention.objects.filter(
        orden__empresa=empresa,
    ).select_related('orden', 'orden__cliente', 'usuario').order_by('-fecha')
    if q:
        qs = qs.filter(
            Q(nota__icontains=q) | Q(orden__numero_orden__icontains=q)
            | Q(orden__cliente__nombre__icontains=q)
        )
    page = Paginator(qs, 40).get_page(request.GET.get('page'))
    return render(request, 'repairs/historial_list.html', {
        'intervenciones': page, 'q': q, 'seccion_activa': 'servicio',
    })
