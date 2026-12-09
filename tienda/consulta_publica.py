"""Consulta verificada de documentos del cliente en la tienda de su empresa."""
import os
import re
from uuid import UUID, uuid4
from datetime import timedelta
from ipaddress import ip_address

from django import forms
from django.db.models import F
from django.db.models.functions import Upper
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from company.models import InvoiceSettings
from core.modulos import empresa_tiene_modulo
from repairs.models import RepairOrder
from sales.models import Sale
from tenants.models import Empresa

from .guias_models import GuiaEnvio
from .guias_servicio import predeterminados, recaudo
from .models import ConsultaPublicaLimite, EventoDomicilio, PedidoOnline

VENTANA = 900
CLAVE_SESION = 'tienda_consulta_documento'
ERROR = 'No encontramos un documento que coincida con esos datos.'


class ConsultaForm(forms.Form):
    tipo = forms.ChoiceField(label='Tipo de documento')
    codigo = forms.CharField(label='Código o número', max_length=180, widget=forms.TextInput(attrs={
        'autocomplete': 'off', 'class': 'form-control',
    }))
    verificacion = forms.CharField(label='Documento o teléfono completo registrado', max_length=40,
                                  widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'off'}))

    def __init__(self, *args, servicio=False, **kwargs):
        super().__init__(*args, **kwargs)
        opciones = [('auto', 'Detectar por código'), ('guia', 'Guía o pedido'), ('factura', 'Factura o comprobante')]
        if servicio:
            opciones.append(('servicio', 'Orden de servicio'))
        self.fields['tipo'].choices = opciones
        self.fields['tipo'].widget.attrs['class'] = 'form-select'


class ConsultaGeneralForm(ConsultaForm):
    empresa = forms.SlugField(
        label='Identificador de la tienda (opcional)', max_length=80, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off'}),
    )


def _identidad(valor):
    return re.sub(r'[.\s-]', '', valor or '').upper()


def _verificar(documento, telefonos, entrada):
    valor = _identidad(entrada)
    ident = _identidad(documento)
    if ident and ident != 'CF000000' and constant_time_compare(ident, valor):
        return True
    if not re.fullmatch(r'\+?[0-9]{8,15}', valor):
        return False
    digitos = valor.lstrip('+')
    for telefono in telefonos:
        registrado = re.sub(r'[^0-9]', '', telefono or '')
        variantes = {registrado}
        if registrado.startswith('57') and len(registrado) == 12:
            variantes.add(registrado[2:])
        if len(registrado) == 10:
            variantes.add('57' + registrado)
        if any(len(n) >= 8 and constant_time_compare(n, digitos) for n in variantes):
            return True
    return False


def _ip(request):
    # Vercel sobrescribe esta cabecera al reenviar las solicitudes.
    valor = request.META.get('HTTP_X_VERCEL_FORWARDED_FOR', '') if os.getenv('VERCEL') else ''
    try:
        return str(ip_address(valor.split(',')[0].strip() or request.META.get('REMOTE_ADDR', '')))
    except ValueError:
        return 'desconocida'


def _limite(clave, maximo):
    ahora = timezone.now()
    ventana = int(ahora.timestamp()) // VENTANA
    llave = salted_hmac('tienda.consulta.limite', f'{ventana}:{clave}', algorithm='sha256').hexdigest()
    registro, creado = ConsultaPublicaLimite.objects.get_or_create(clave=llave, defaults={
        'vence': ahora + timedelta(seconds=VENTANA * 2),
    })
    if creado and llave.startswith('00'):
        ConsultaPublicaLimite.objects.filter(vence__lt=ahora).delete()
    return bool(ConsultaPublicaLimite.objects.filter(pk=registro.pk, intentos__lt=maximo).update(intentos=F('intentos') + 1))


def _venta(empresa):
    ventas = Sale.objects.filter(estado__in=(Sale.Estado.COMPLETADA, Sale.Estado.ANULADA)).select_related('cliente', 'empresa')
    return ventas.filter(empresa=empresa) if empresa else ventas


def _pedidos(empresa, codigo):
    pedidos = PedidoOnline.objects.select_related('venta', 'empresa')
    base = GuiaEnvio.objects.select_related('pedido__empresa', 'pedido__venta').defer('contenido_archivo')
    if empresa:
        pedidos = pedidos.filter(empresa=empresa)
        base = base.filter(pedido__empresa=empresa)
    if re.fullmatch(r'[0-9]{12}', codigo):
        guia = base.filter(codigo_interno=codigo, interna=True).first()
        if guia:
            yield guia.pedido, guia
    if re.fullmatch(r'GUIA-[0-9]{1,18}', codigo):
        llave = int(codigo[5:])
        guia = base.filter(pk=llave, interna=True).first()
        if guia:
            yield guia.pedido, guia
    for guia in base.filter(interna=False, datos__numero__iexact=codigo)[:101]:
        yield guia.pedido, guia
    if re.fullmatch(r'WEB-[0-9]{1,9}', codigo):
        for pedido in pedidos.filter(numero=int(codigo[4:]))[:101]:
            yield pedido, pedido.guias_envio.order_by('-interna', '-id').defer('contenido_archivo').first()
        return
    else:
        try:
            token = UUID(codigo)
        except ValueError:
            return
        pedido = pedidos.filter(token=token).first()
    if pedido:
        yield pedido, pedido.guias_envio.order_by('-interna', '-id').defer('contenido_archivo').first()


def _prefijo_factura(empresa):
    return InvoiceSettings.objects.filter(company__empresa=empresa).values_list('prefijo_facturacion', flat=True).first()


def _facturas(empresa, codigo):
    ventas = _venta(empresa)
    if re.fullmatch(r'V-[0-9]{1,18}', codigo):
        return ventas.filter(pk=int(codigo[2:]))
    if re.fullmatch(r'[0-9]{1,9}', codigo):
        return ventas.filter(invoice_number=int(codigo))
    prefijo, separador, numero = codigo.rpartition('-')
    if not separador or not prefijo or not re.fullmatch(r'[0-9]{1,9}', numero):
        return ventas.none()
    if empresa:
        return ventas.filter(invoice_number=int(numero)) if (_prefijo_factura(empresa) or '').upper() == prefijo else ventas.none()
    emisores = InvoiceSettings.objects.annotate(prefijo_normalizado=Upper('prefijo_facturacion')).filter(
        prefijo_normalizado=prefijo,
    ).values('company__empresa_id')
    return ventas.filter(invoice_number=int(numero), empresa_id__in=emisores)


def _habilitado(empresa, tipo):
    modulos = {'guia': 'tienda_online', 'factura': 'ventas', 'servicio': 'reparaciones'}
    return empresa.esta_activa and empresa_tiene_modulo(empresa, modulos[tipo])


def _buscar(empresa, tipo, codigo, verificacion, servicio, *, general=False):
    if tipo == 'guia':
        candidatos = _pedidos(empresa, codigo)
    elif tipo == 'factura':
        candidatos = ((venta, None) for venta in _facturas(empresa, codigo)[:101])
    elif tipo == 'servicio' and servicio:
        ordenes = RepairOrder.objects.filter(numero_orden__iexact=codigo).select_related('cliente', 'empresa', 'venta')
        if empresa:
            ordenes = ordenes.filter(empresa=empresa)
        candidatos = ((orden, None) for orden in ordenes[:101])
    else:
        return None
    vistos = set()
    verificados = []
    for posicion, (documento, guia) in enumerate(candidatos):
        if posicion == 100:
            return None
        if documento.pk in vistos:
            continue
        vistos.add(documento.pk)
        if empresa is None and not _habilitado(documento.empresa, tipo):
            continue
        if not general and not _limite(f'doc:{documento.empresa_id}:{tipo}:{documento.pk}', 12):
            continue
        if tipo == 'guia':
            identidad, telefonos = documento.cliente_documento, (documento.cliente_telefono,)
        else:
            cliente = documento.cliente
            identidad, telefonos = cliente.documento, (cliente.celular, cliente.telefono)
        if _verificar(identidad, telefonos, verificacion):
            verificados.append((documento, guia))
    return verificados[0] if len(verificados) == 1 else None


def _historial(eventos, opciones):
    etiquetas = dict(opciones)
    return [(fecha, etiquetas[estado]) for fecha, estado in eventos if estado in etiquetas]


def _estado_venta(venta):
    if not venta or venta.estado != Sale.Estado.COMPLETADA:
        return 'Sin pago confirmado'
    credito = getattr(venta, 'credito', None)
    if credito and credito.saldo_pendiente > 0:
        return 'Saldo pendiente'
    if not credito and (venta.metodo_pago == 'credito' or venta.pagos.filter(metodo_pago__codigo='credito').exists()):
        return 'Pago a crédito'
    return 'Pagado'


def _resumen(tipo, obj, guia=None):
    if tipo == 'guia':
        datos = {**predeterminados(obj), **(guia.datos if guia else {})}
        pago, monto = recaudo(obj, datos)
        eventos = _historial(
            obj.eventos.exclude(estado_anterior=F('estado_nuevo')).values_list('fecha', 'estado_nuevo'),
            PedidoOnline.Estado.choices,
        )
        eventos += _historial(
            EventoDomicilio.objects.filter(servicio__pedido=obj)
            .exclude(estado__in=['rechazado', 'cancelado', 'reasignado', 'incidencia'])
            .values_list('creado', 'estado'),
            EventoDomicilio._meta.get_field('estado').choices,
        )
        ultimo = obj.domicilios.order_by('-creado', '-pk').first()
        estado = obj.get_estado_display()
        if obj.estado in (obj.Estado.LISTO, obj.Estado.ENVIADO) and ultimo and ultimo.abierto:
            estado = ultimo.get_estado_display()
        transportadora = ('Domiciliario propio' if guia and guia.interna else datos.get('transportadora'))
        return {
            'titulo': 'Seguimiento de entrega', 'codigo': (guia.numero if guia else '') or obj.numero_display,
            'estado': estado, 'eventos': sorted(eventos), 'pago': pago,
            'origen': datos.get('envia_ciudad'), 'destino': datos.get('recibe_ciudad'),
            'transportadora': transportadora, 'total': obj.total, 'monto_recaudo': monto,
            'lineas': [(i.nombre, i.cantidad, i.subtotal) for i in obj.items.all()],
            'descuento': obj.subtotal - obj.total, 'moneda': obj.empresa.moneda,
        }
    if tipo == 'factura':
        prefijo = _prefijo_factura(obj.empresa)
        codigo = f'{prefijo}-{obj.numero_factura}' if prefijo and obj.numero_factura else obj.numero_factura or obj.numero
        eventos = [(obj.fecha, 'Comprobante emitido')]
        if obj.fecha_anulacion:
            eventos.append((obj.fecha_anulacion, 'Venta anulada'))
        return {
            'titulo': 'Facturación y comprobante de venta', 'codigo': codigo,
            'estado': obj.get_estado_display(), 'eventos': eventos, 'pago': _estado_venta(obj),
            'total': obj.total, 'descuento': obj.descuento_valor, 'iva': obj.iva_valor,
            'lineas': [(i.producto.nombre, i.cantidad, i.subtotal) for i in obj.items.select_related('producto')],
            'moneda': obj.empresa.moneda,
        }
    eventos = [(obj.fecha_recepcion, 'Recibido')]
    eventos += _historial(
        obj.intervenciones.exclude(estado_nuevo='').exclude(estado_anterior=F('estado_nuevo'))
        .values_list('fecha', 'estado_nuevo'),
        RepairOrder.Estado.choices,
    )
    return {
        'titulo': 'Orden de servicio', 'codigo': obj.numero_orden, 'estado': obj.get_estado_display(),
        'eventos': sorted(eventos), 'pago': _estado_venta(obj.venta),
        'equipo': obj.equipo, 'servicio': obj.concepto_servicio,
        'total': obj.venta.total if obj.venta else obj.costo_estimado, 'moneda': obj.empresa.moneda,
    }


def _impresion(request, empresa, config, servicio):
    verificado = request.session.get(CLAVE_SESION, {})
    if (verificado.get('empresa') != empresa.pk
            or verificado.get('vence', 0) < timezone.now().timestamp()
            or not constant_time_compare(verificado.get('comprobante', ''), request.POST.get('comprobante', ''))):
        raise Http404
    tipo, pk = verificado['tipo'], verificado['id']
    guia = None
    if tipo == 'guia':
        obj = PedidoOnline.objects.filter(empresa=empresa, pk=pk).select_related('venta', 'empresa').first()
        guia = GuiaEnvio.objects.filter(pedido=obj, pk=verificado['guia']).defer('contenido_archivo').first() if obj else None
    elif tipo == 'factura':
        obj = _venta(empresa).filter(pk=pk).first()
    elif tipo == 'servicio' and servicio:
        obj = RepairOrder.objects.filter(empresa=empresa, pk=pk).select_related('empresa', 'venta').first()
    else:
        raise Http404
    if not obj:
        raise Http404
    return render(request, 'tienda/publica/consulta_imprimir.html', {
        'resultado': _resumen(tipo, obj, guia),
        'nombre_emisor': config.nombre_visible if config else empresa.nombre_comercial,
    })


def _resguardar(respuesta):
    respuesta['Referrer-Policy'] = 'same-origin'
    respuesta['X-Robots-Tag'] = 'noindex, nofollow'
    return respuesta


def _guardar_consulta(request, tipo, obj, guia):
    comprobante = uuid4().hex
    request.session[CLAVE_SESION] = {
        'empresa': obj.empresa_id, 'tipo': tipo, 'id': obj.pk, 'guia': guia.pk if guia else None,
        'comprobante': comprobante, 'vence': timezone.now().timestamp() + VENTANA,
    }
    return comprobante


@never_cache
@require_http_methods(['GET', 'POST'])
def consulta_general(request):
    es_post = request.method == 'POST'
    if es_post and request.POST.get('accion') == 'imprimir':
        verificado = request.session.get(CLAVE_SESION, {})
        empresa = Empresa.objects.filter(pk=verificado.get('empresa')).first()
        if not empresa or verificado.get('tipo') not in ('guia', 'factura', 'servicio'):
            raise Http404
        if not _habilitado(empresa, verificado['tipo']):
            raise Http404
        return _resguardar(_impresion(request, empresa, None, verificado['tipo'] == 'servicio'))
    form = ConsultaGeneralForm(request.POST if es_post else None, servicio=True, initial={
        'tipo': request.GET.get('tipo', 'auto'),
        'codigo': request.GET.get('codigo', '')[:180],
        'empresa': request.GET.get('empresa', '')[:80],
    })
    resultado, error, comprobante, emisor = None, '', '', ''
    if es_post:
        request.session.pop(CLAVE_SESION, None)
        if form.is_valid():
            codigo = form.cleaned_data['codigo'].upper()
            tipo, slug = form.cleaned_data['tipo'], form.cleaned_data['empresa']
            empresa = Empresa.objects.filter(slug=slug).first() if slug else None
            tipos = ('guia', 'factura', 'servicio') if tipo == 'auto' else (tipo,)
            coincidencias = []
            ip = _ip(request)
            if (not slug or empresa) and _limite(f'general:{ip}', 60) and _limite(f'general:{ip}:{codigo}', 12):
                for candidato in tipos:
                    if empresa and not _habilitado(empresa, candidato):
                        continue
                    coincide = _buscar(empresa, candidato, codigo, form.cleaned_data['verificacion'], True, general=True)
                    if coincide:
                        coincidencias.append((candidato, *coincide))
            if len(coincidencias) == 1:
                tipo, obj, guia = coincidencias[0]
                comprobante = _guardar_consulta(request, tipo, obj, guia)
                resultado, emisor = _resumen(tipo, obj, guia), obj.empresa.nombre_comercial
            else:
                error = ERROR + ' Si tienes el identificador de la tienda, inclúyelo.'
    return _resguardar(render(request, 'tienda/publica/consulta_general.html', {
        'form': form, 'resultado': resultado, 'error': error, 'comprobante': comprobante, 'emisor': emisor,
    }))


@never_cache
@require_http_methods(['GET', 'POST'])
def consulta(request, slug):
    from .views_public import _base, _tienda

    empresa, config = _tienda(slug, exigir_abierta=False)
    habilitado = empresa_tiene_modulo(empresa, 'reparaciones')
    es_post = request.method == 'POST'
    if es_post and request.POST.get('accion') == 'imprimir':
        respuesta = _impresion(request, empresa, config, habilitado)
    else:
        codigo_previo = request.GET.get('codigo', '')[:180]
        form = ConsultaForm(
            request.POST if es_post else None, servicio=habilitado,
            initial={'tipo': 'guia' if codigo_previo else 'auto', 'codigo': codigo_previo},
        )
        resultado, error, comprobante = None, '', ''
        if es_post:
            request.session.pop(CLAVE_SESION, None)
            if form.is_valid():
                tipo, codigo = form.cleaned_data['tipo'], form.cleaned_data['codigo'].strip().upper()
                tipos = ('guia', 'factura', 'servicio') if tipo == 'auto' else (tipo,)
                coincidencias = []
                if _limite(f'ip:{empresa.pk}:{_ip(request)}', 80):
                    for candidato in tipos:
                        coincide = _buscar(empresa, candidato, codigo, form.cleaned_data['verificacion'], habilitado)
                        if coincide:
                            coincidencias.append((candidato, *coincide))
                if len(coincidencias) == 1:
                    tipo, obj, guia = coincidencias[0]
                    comprobante = _guardar_consulta(request, tipo, obj, guia)
                    resultado = _resumen(tipo, obj, guia)
                else:
                    error = ERROR
        respuesta = render(request, 'tienda/publica/consulta.html', _base(
            request, empresa, config, form=form, resultado=resultado, error=error, comprobante=comprobante,
        ))
    respuesta['Referrer-Policy'] = 'same-origin'
    respuesta['X-Robots-Tag'] = 'noindex, nofollow'
    return respuesta
